import pytest

from app.core.errors import AppError
from app.services import advisor, slowlog, sql_guard


class TestSqlGuard:
    @pytest.mark.parametrize(
        "sql",
        [
            "SELECT 1",
            "select * from orders where id = 1;",
            "WITH recent AS (SELECT * FROM orders) SELECT count(*) FROM recent",
            "SELECT id FROM orders UNION SELECT id FROM customers",
            "SELECT o.id FROM orders o JOIN customers c ON c.id = o.customer_id WHERE c.country = 'IN'",
        ],
    )
    def test_accepts_read_only_selects(self, sql: str) -> None:
        sql_guard.parse_select(sql)

    @pytest.mark.parametrize(
        ("sql", "message"),
        [
            ("INSERT INTO orders VALUES (1)", "SELECT"),
            ("UPDATE orders SET status = 'x'", "SELECT"),
            ("DELETE FROM orders", "SELECT"),
            ("DROP TABLE orders", "SELECT"),
            ("SELECT 1; SELECT 2", "exactly one"),
            ("SELECT * INTO copy FROM orders", "read-only"),
            ("SELECT * FROM orders FOR UPDATE", "locks"),
            ("SELECT pg_sleep(10)", "not allowed"),
            ("SELECT pg_terminate_backend(123)", "not allowed"),
            ("WITH gone AS (DELETE FROM orders RETURNING *) SELECT * FROM gone", "read-only"),
            ("", "empty"),
            ("SELEC oops", "SELECT"),
            ("SELECT (1", "parse"),
        ],
    )
    def test_rejects_anything_that_could_write_or_misbehave(self, sql: str, message: str) -> None:
        with pytest.raises(AppError) as err:
            sql_guard.parse_select(sql)
        assert err.value.status_code == 400
        assert message.lower() in err.value.message.lower()

    def test_normalize_groups_queries_that_differ_only_by_literals(self) -> None:
        a = "SELECT * FROM orders WHERE customer_id = 42 AND status = 'paid' -- hot path"
        b = "select *   from orders where customer_id = 7 and status = 'pending'"
        assert sql_guard.normalize(a) == "SELECT * FROM orders WHERE customer_id = ? AND status = ?"
        assert sql_guard.fingerprint(a) == sql_guard.fingerprint(b)
        assert sql_guard.normalize("SELECT 1 FROM t WHERE id IN (1, 2, 3)") == sql_guard.normalize("SELECT 1 FROM t WHERE id IN (9)")
        assert sql_guard.fingerprint("SELECT * FROM orders") != sql_guard.fingerprint("SELECT * FROM customers")


LOG = """\
2026-12-01 09:14:02.118 UTC [1] app@shop LOG:  duration: 100.5 ms  statement: SELECT * FROM orders WHERE customer_id = 1
2026-12-01 09:14:03.000 UTC [1] app@shop LOG:  duration: 300.0 ms  statement: SELECT * FROM orders WHERE customer_id = 2
2026-12-01 09:14:04.000 UTC [2] app@shop LOG:  duration: 50 ms  statement: SELECT p.name
	FROM products p
	WHERE p.category = 'books'
2026-12-01 09:14:05.000 UTC [3] app@shop LOG:  duration: 0.5 ms  parse <unnamed>: SELECT * FROM t WHERE id = $1
2026-12-01 09:14:05.001 UTC [3] app@shop LOG:  duration: 0.1 ms  bind <unnamed>: SELECT * FROM t WHERE id = $1
2026-12-01 09:14:05.100 UTC [3] app@shop LOG:  duration: 20.0 ms  execute <unnamed>: SELECT * FROM t WHERE id = $1
2026-12-01 09:14:05.101 UTC [3] app@shop DETAIL:  parameters: $1 = '5'
2026-12-01 09:14:06.000 UTC [4] app@shop LOG:  checkpoint starting: time
"""


class TestSlowLog:
    def test_parses_entries_including_multiline_and_extended_protocol(self) -> None:
        entries = slowlog.parse_entries(LOG)
        assert [e.ms for e in entries] == [100.5, 300.0, 50.0, 20.0]
        assert entries[2].sql == "SELECT p.name\nFROM products p\nWHERE p.category = 'books'"
        assert entries[3].sql == "SELECT * FROM t WHERE id = $1"

    def test_aggregates_by_fingerprint_and_ranks_by_total_time(self) -> None:
        groups = slowlog.aggregate(slowlog.parse_entries(LOG))
        top = groups[0]
        assert top.calls == 2
        assert top.total_ms == 400.5
        assert top.mean_ms == 200.25
        assert top.max_ms == 300.0
        assert top.p95_ms == 300.0
        assert top.example.endswith("customer_id = 2")  # slowest concrete example kept
        assert len(groups) == 3

    def test_ignores_text_without_duration_entries(self) -> None:
        assert slowlog.parse_entries("random text\nLOG: database system is ready") == []


class TestAdvisorExtraction:
    def test_resolves_aliases_and_classifies_predicates(self) -> None:
        tree = sql_guard.parse_select(
            "SELECT o.id FROM orders o JOIN customers c ON c.id = o.customer_id "
            "WHERE c.country = 'IN' AND o.created_at > now() - interval '1 day' ORDER BY o.created_at"
        )
        usage = advisor.extract_usage(tree)
        assert usage["customers"].equality == ["country"]
        assert usage["customers"].join == ["id"]
        assert usage["orders"].join == ["customer_id"]
        assert usage["orders"].range == ["created_at"]
        assert usage["orders"].order == ["created_at"]

    def test_unqualified_columns_on_single_table_queries(self) -> None:
        usage = advisor.extract_usage(sql_guard.parse_select("SELECT * FROM orders WHERE status IN ('a','b') AND total_cents >= 100"))
        assert usage["orders"].equality == ["status"]
        assert usage["orders"].range == ["total_cents"]

    def test_only_prefix_like_patterns_count(self) -> None:
        usage = advisor.extract_usage(sql_guard.parse_select("SELECT * FROM products WHERE sku LIKE 'SKU-1%' AND name LIKE '%lamp'"))
        assert usage["products"].range == ["sku"]

    def test_candidates_target_seq_scanned_tables_and_skip_covered_indexes(self) -> None:
        tree = sql_guard.parse_select("SELECT * FROM orders WHERE customer_id = 1 ORDER BY created_at DESC LIMIT 5")
        usage = advisor.extract_usage(tree)
        plan = {"nodeType": "Limit", "relation": None, "children": [{"nodeType": "Seq Scan", "relation": "orders", "children": []}]}
        cands = advisor.build_candidates(usage, plan, existing={})
        assert cands[0]["columns"] == ["customer_id", "created_at"]
        assert advisor.build_candidates(usage, plan, existing={"orders": [["customer_id", "created_at", "status"]]}) == []
        index_scan_plan = {"nodeType": "Index Scan", "relation": "orders", "children": []}
        assert advisor.build_candidates(usage, index_scan_plan, existing={}) == []
