from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from tests.conftest import TEST_TARGET_URL, auth, promote, register, shop_indexes

ORDERS_BY_CUSTOMER = "SELECT * FROM orders WHERE customer_id = 42 ORDER BY created_at DESC LIMIT 20"


def setup_workspace(client: TestClient) -> dict[str, Any]:
    """Admin + analyst + viewer, and a connection to the test shop database."""
    admin = register(client, "admin@x.io")
    analyst = register(client, "analyst@x.io")
    viewer = register(client, "viewer@x.io")
    promote(client, admin["token"], analyst["id"], "ANALYST")
    res = client.post("/api/connections", json={"name": "Shop", "dsn": TEST_TARGET_URL}, headers=auth(admin["token"]))
    assert res.status_code == 201, res.text
    return {"admin": admin, "analyst": analyst, "viewer": viewer, "connection": res.json()["connection"]}


def analyze(client: TestClient, ws: dict[str, Any], sql: str, **extra: Any) -> Any:
    return client.post(
        "/api/analyses",
        json={"connectionId": ws["connection"]["id"], "sql": sql, **extra},
        headers=auth(ws["analyst"]["token"]),
    )


class TestAuth:
    def test_first_user_is_admin_then_viewers(self, client: TestClient) -> None:
        assert register(client, "a@x.io")["role"] == "ADMIN"
        assert register(client, "b@x.io")["role"] == "VIEWER"

    def test_validation_duplicates_and_bad_credentials(self, client: TestClient) -> None:
        register(client, "a@x.io")
        dup = client.post("/api/auth/register", json={"email": "A@x.io", "name": "A", "password": "Passw0rd!"})
        assert dup.status_code == 409
        weak = client.post("/api/auth/register", json={"email": "c@x.io", "name": "C", "password": "password"})
        assert weak.status_code == 400
        assert weak.json()["error"]["details"][0]["path"] == "password"
        bad = client.post("/api/auth/login", json={"email": "a@x.io", "password": "Wrong1234"})
        assert bad.status_code == 401
        client.cookies.clear()  # registration set a session cookie on this client
        assert client.get("/api/connections").status_code == 401
        assert client.get("/api/connections", headers=auth("forged.token.value")).status_code == 401

    def test_cookie_session(self, client: TestClient) -> None:
        register(client, "a@x.io")
        res = client.post("/api/auth/login", json={"email": "a@x.io", "password": "Passw0rd!"})
        assert "httponly" in res.headers["set-cookie"].lower()
        assert client.get("/api/auth/me").json()["user"]["email"] == "a@x.io"

    def test_login_is_rate_limited(self, client: TestClient) -> None:
        codes = [client.post("/api/auth/login", json={"email": "x@x.io", "password": "Nope12345"}).status_code for _ in range(12)]
        assert codes[:10] == [401] * 10
        assert codes[-1] == 429


class TestRbacAndConnections:
    def test_only_admins_manage_connections_and_dsns_never_leak(self, client: TestClient) -> None:
        ws = setup_workspace(client)
        res = client.post("/api/connections", json={"name": "X", "dsn": TEST_TARGET_URL}, headers=auth(ws["analyst"]["token"]))
        assert res.status_code == 403
        listed = client.get("/api/connections", headers=auth(ws["viewer"]["token"])).json()["data"]
        assert listed[0]["displayTarget"] == "localhost:5432/shop_test"
        assert "postgres:postgres" not in str(listed)

    def test_rejects_bad_and_unreachable_dsns(self, client: TestClient) -> None:
        admin = register(client, "admin@x.io")
        bad = client.post("/api/connections", json={"name": "Bad", "dsn": "mysql://u:p@host/db"}, headers=auth(admin["token"]))
        assert bad.status_code == 400
        down = client.post(
            "/api/connections", json={"name": "Down", "dsn": "postgresql://u:p@127.0.0.1:1/db"}, headers=auth(admin["token"])
        )
        assert down.status_code == 502
        assert down.json()["error"]["code"] == "TARGET_UNREACHABLE"

    def test_schema_browser_reports_tables_indexes_and_usage(self, client: TestClient) -> None:
        ws = setup_workspace(client)
        schema = client.get(f"/api/connections/{ws['connection']['id']}/schema", headers=auth(ws["viewer"]["token"])).json()
        orders = next(t for t in schema["tables"] if t["table"] == "orders")
        assert orders["estimatedRows"] >= 25_000
        assert [i["columns"] for i in orders["indexes"]] == [["id"]]
        assert orders["indexes"][0]["isPrimary"] is True

    def test_viewers_cannot_run_analyses(self, client: TestClient) -> None:
        ws = setup_workspace(client)
        res = client.post(
            "/api/analyses", json={"connectionId": ws["connection"]["id"], "sql": "SELECT 1"}, headers=auth(ws["viewer"]["token"])
        )
        assert res.status_code == 403


class TestProfiling:
    def test_finds_seq_scan_and_verifies_index_recommendation_without_changing_target(self, client: TestClient) -> None:
        ws = setup_workspace(client)
        before = shop_indexes()
        res = analyze(client, ws, ORDERS_BY_CUSTOMER)
        assert res.status_code == 201, res.text
        body = res.json()

        assert body["executionMs"] > 0
        nodes = [body["plan"]]
        while nodes[-1]["children"]:
            nodes.append(nodes[-1]["children"][0])
        assert any(n["nodeType"] == "Seq Scan" and n["relation"] == "orders" for n in nodes)
        assert body["warnings"][0]["code"] == "SEQ_SCAN_WITH_FILTER"
        assert body["warnings"][0]["severity"] == "high"

        rec = body["recommendations"][0]
        assert rec["columns"] == ["customer_id", "created_at"]
        assert rec["verified"] is True and rec["usedByPlanner"] is True
        assert rec["improvementPct"] > 50
        assert rec["costAfter"] < rec["costBefore"]
        assert rec["ddl"] == "CREATE INDEX CONCURRENTLY idx_orders_customer_id_created_at ON orders (customer_id, created_at);"
        # What-if indexes are rolled back: the target schema is untouched.
        assert shop_indexes() == before

    def test_plain_explain_mode_does_not_execute(self, client: TestClient) -> None:
        ws = setup_workspace(client)
        body = analyze(client, ws, "SELECT count(*) FROM order_items WHERE order_id = 7", analyze=False).json()
        assert body["executionMs"] is None
        assert body["plan"]["actualRows"] is None
        assert body["recommendations"][0]["columns"] == ["order_id"]
        assert body["recommendations"][0]["timeAfterMs"] is None

    def test_join_analysis_and_advice_can_be_skipped(self, client: TestClient) -> None:
        ws = setup_workspace(client)
        sql = "SELECT c.email, count(*) FROM customers c JOIN orders o ON o.customer_id = c.id WHERE c.country = 'IN' GROUP BY c.email"
        body = analyze(client, ws, sql, advise=False).json()
        assert body["recommendations"] == []
        assert body["plan"]["share"] is not None

    def test_rejects_writes_and_maps_database_errors(self, client: TestClient) -> None:
        ws = setup_workspace(client)
        assert analyze(client, ws, "DELETE FROM orders").status_code == 400
        missing = analyze(client, ws, "SELECT nope FROM orders")
        assert missing.status_code == 422
        assert missing.json()["error"]["code"] == "QUERY_ERROR"
        assert "nope" in missing.json()["error"]["message"]

    def test_statement_timeout_is_enforced(self, client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
        ws = setup_workspace(client)
        monkeypatch.setattr(get_settings(), "statement_timeout_ms", 100)
        res = analyze(client, ws, "SELECT count(*) FROM order_items a CROSS JOIN order_items b", advise=False)
        assert res.status_code == 422
        assert res.json()["error"]["code"] == "QUERY_TIMEOUT"

    def test_history_search_detail_and_delete_permissions(self, client: TestClient) -> None:
        ws = setup_workspace(client)
        a = analyze(client, ws, ORDERS_BY_CUSTOMER, analyze=False).json()
        analyze(client, ws, "SELECT * FROM products WHERE category = 'books'", analyze=False)
        viewer = auth(ws["viewer"]["token"])
        page = client.get("/api/analyses?pageSize=1", headers=viewer).json()
        assert page["total"] == 2 and page["totalPages"] == 2 and len(page["data"]) == 1
        found = client.get("/api/analyses?q=customer_id", headers=viewer).json()
        assert [x["id"] for x in found["data"]] == [a["id"]]
        assert found["data"][0]["bestImprovementPct"] > 50
        assert client.get(f"/api/analyses/{a['id']}", headers=viewer).json()["connectionName"] == "Shop"
        assert client.delete(f"/api/analyses/{a['id']}", headers=viewer).status_code == 403
        assert client.delete(f"/api/analyses/{a['id']}", headers=auth(ws["analyst"]["token"])).status_code == 204
        assert client.get(f"/api/analyses/{a['id']}", headers=viewer).status_code == 404


LOG = """\
2026-12-01 09:14:02.118 UTC [1] LOG:  duration: 120.0 ms  statement: SELECT * FROM orders WHERE customer_id = 1
2026-12-01 09:14:03.118 UTC [1] LOG:  duration: 80.0 ms  statement: SELECT * FROM orders WHERE customer_id = 99
2026-12-01 09:14:04.118 UTC [1] LOG:  duration: 500.0 ms  statement: SELECT count(*) FROM order_items
"""


class TestSlowLogsAndStats:
    def test_upload_rank_and_dashboard(self, client: TestClient) -> None:
        ws = setup_workspace(client)
        analyst = auth(ws["analyst"]["token"])
        res = client.post("/api/slow-logs", json={"name": "prod", "content": LOG}, headers=analyst)
        assert res.status_code == 201, res.text
        body = res.json()
        assert body["entryCount"] == 3 and body["queryCount"] == 2
        assert body["queries"][0]["normalizedSql"] == "SELECT count(*) FROM order_items"
        assert body["queries"][1]["calls"] == 2 and body["queries"][1]["meanMs"] == 100.0
        assert client.get(f"/api/slow-logs/{body['id']}", headers=auth(ws["viewer"]["token"])).status_code == 200
        assert client.get("/api/slow-logs", headers=analyst).json()["data"][0]["queryCount"] == 2

        analyze(client, ws, ORDERS_BY_CUSTOMER, analyze=False)
        stats = client.get("/api/stats", headers=analyst).json()
        assert stats["totals"]["analyses"] == 1 and stats["totals"]["slowLogs"] == 1
        assert stats["totals"]["recommendations"] == 1
        assert stats["topSlowQueries"][0]["totalMs"] == 500.0
        assert stats["warningsByCode"][0]["code"] == "SEQ_SCAN_WITH_FILTER"

    def test_rejects_logs_without_entries_and_viewer_uploads(self, client: TestClient) -> None:
        ws = setup_workspace(client)
        none = client.post("/api/slow-logs", json={"name": "x", "content": "hello"}, headers=auth(ws["analyst"]["token"]))
        assert none.status_code == 400
        viewer = client.post("/api/slow-logs", json={"name": "x", "content": LOG}, headers=auth(ws["viewer"]["token"]))
        assert viewer.status_code == 403


def test_health(client: TestClient) -> None:
    assert client.get("/health").json() == {"status": "ok"}
