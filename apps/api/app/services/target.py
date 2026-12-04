"""Connections to the databases being profiled.

Every session is opened with tight timeouts. Profiling runs inside a READ ONLY transaction
that is always rolled back, so even EXPLAIN ANALYZE (which executes the query) can't
change data.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any
from urllib.parse import urlsplit

import psycopg
from psycopg.rows import dict_row

from app.core.errors import AppError


def display_target(dsn: str) -> str:
    """host:port/dbname with credentials removed, for display."""
    parts = urlsplit(dsn)
    host = parts.hostname or "localhost"
    port = f":{parts.port}" if parts.port else ""
    return f"{host}{port}{parts.path or '/'}"


def validate_dsn(dsn: str) -> None:
    parts = urlsplit(dsn)
    if parts.scheme not in ("postgresql", "postgres"):
        raise AppError(400, "BAD_REQUEST", "Connection string must start with postgresql://")
    if not parts.path or parts.path == "/":
        raise AppError(400, "BAD_REQUEST", "Connection string must include a database name")


@contextmanager
def target_connection(dsn: str, statement_timeout_ms: int, read_only: bool = True) -> Iterator[psycopg.Connection[dict[str, Any]]]:
    """Opens a connection to a target database. Callers run inside one transaction that is rolled back."""
    try:
        conn = psycopg.connect(
            dsn,
            connect_timeout=5,
            row_factory=dict_row,
            autocommit=False,
            options=f"-c statement_timeout={statement_timeout_ms} -c lock_timeout=2000 -c idle_in_transaction_session_timeout=60000",
            application_name="querylens",
        )
    except psycopg.OperationalError as exc:
        raise AppError(502, "TARGET_UNREACHABLE", f"Could not connect to the target database: {str(exc).strip().splitlines()[0]}") from exc
    try:
        if read_only:
            conn.execute("SET TRANSACTION READ ONLY")
        yield conn
    finally:
        try:
            conn.rollback()
        finally:
            conn.close()


def map_db_error(exc: psycopg.Error) -> AppError:
    """Turns database errors raised by the profiled query into user-facing 4xx errors."""
    if isinstance(exc, psycopg.errors.QueryCanceled):
        return AppError(422, "QUERY_TIMEOUT", "The query exceeded the statement timeout")
    if isinstance(exc, psycopg.errors.ReadOnlySqlTransaction):
        return AppError(422, "READ_ONLY_VIOLATION", "The query tried to modify data")
    diag = getattr(exc, "diag", None)
    message = (diag.message_primary if diag and diag.message_primary else str(exc)).strip()
    return AppError(422, "QUERY_ERROR", message)


def test_connection(dsn: str) -> dict[str, Any]:
    with target_connection(dsn, 5_000) as conn:
        row = conn.execute("select current_database() as database, version() as version").fetchone()
        if row is None:
            raise AppError(502, "TARGET_UNREACHABLE", "Target database returned no version information")
        return {"database": row["database"], "version": str(row["version"]).split(" on ")[0]}


SCHEMA_SQL = """
SELECT
  c.relname                                   AS table,
  n.nspname                                   AS schema,
  GREATEST(c.reltuples, 0)::bigint            AS estimated_rows,
  pg_total_relation_size(c.oid)               AS total_bytes,
  COALESCE(s.seq_scan, 0)                     AS seq_scans,
  COALESCE(s.idx_scan, 0)                     AS index_scans,
  COALESCE(s.n_dead_tup, 0)                   AS dead_rows,
  GREATEST(s.last_analyze, s.last_autoanalyze) AS last_analyzed
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
LEFT JOIN pg_stat_user_tables s ON s.relid = c.oid
WHERE c.relkind IN ('r', 'p') AND n.nspname NOT IN ('pg_catalog', 'information_schema') AND n.nspname NOT LIKE 'pg_toast%%'
ORDER BY pg_total_relation_size(c.oid) DESC
LIMIT 200
"""

INDEXES_SQL = """
SELECT
  t.relname                          AS table,
  i.relname                          AS name,
  pg_get_indexdef(i.oid)             AS definition,
  ix.indisunique                     AS is_unique,
  ix.indisprimary                    AS is_primary,
  pg_relation_size(i.oid)            AS bytes,
  COALESCE(s.idx_scan, 0)            AS scans,
  ARRAY(
    SELECT a.attname FROM unnest(ix.indkey) WITH ORDINALITY k(attnum, ord)
    JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum = k.attnum
    ORDER BY k.ord
  )                                  AS columns
FROM pg_index ix
JOIN pg_class i ON i.oid = ix.indexrelid
JOIN pg_class t ON t.oid = ix.indrelid
JOIN pg_namespace n ON n.oid = t.relnamespace
LEFT JOIN pg_stat_user_indexes s ON s.indexrelid = i.oid
WHERE n.nspname NOT IN ('pg_catalog', 'information_schema') AND n.nspname NOT LIKE 'pg_toast%%'
ORDER BY t.relname, i.relname
"""


def describe_schema(dsn: str, timeout_ms: int) -> dict[str, Any]:
    with target_connection(dsn, timeout_ms) as conn:
        tables = conn.execute(SCHEMA_SQL).fetchall()
        indexes = conn.execute(INDEXES_SQL).fetchall()
    by_table: dict[str, list[dict[str, Any]]] = {}
    for ix in indexes:
        by_table.setdefault(ix["table"], []).append(
            {
                "name": ix["name"],
                "definition": ix["definition"],
                "columns": list(ix["columns"]),
                "isUnique": ix["is_unique"],
                "isPrimary": ix["is_primary"],
                "bytes": ix["bytes"],
                "scans": ix["scans"],
                # Never-used, non-constraint indexes cost writes and memory for nothing.
                "unused": ix["scans"] == 0 and not ix["is_unique"] and not ix["is_primary"],
            }
        )
    return {
        "tables": [
            {
                "table": t["table"],
                "schema": t["schema"],
                "estimatedRows": t["estimated_rows"],
                "totalBytes": t["total_bytes"],
                "seqScans": t["seq_scans"],
                "indexScans": t["index_scans"],
                "deadRows": t["dead_rows"],
                "lastAnalyzed": t["last_analyzed"].isoformat() if t["last_analyzed"] else None,
                "indexes": by_table.get(t["table"], []),
            }
            for t in tables
        ]
    }


def existing_index_columns(conn: psycopg.Connection[dict[str, Any]]) -> dict[str, list[list[str]]]:
    """Maps table name → list of index column lists (in key order)."""
    rows = conn.execute(INDEXES_SQL).fetchall()
    out: dict[str, list[list[str]]] = {}
    for r in rows:
        out.setdefault(r["table"], []).append(list(r["columns"]))
    return out


def table_row_estimates(conn: psycopg.Connection[dict[str, Any]]) -> dict[str, int]:
    rows = conn.execute(
        "SELECT c.relname AS table, GREATEST(c.reltuples, 0)::bigint AS n FROM pg_class c "
        "JOIN pg_namespace ns ON ns.oid = c.relnamespace WHERE c.relkind IN ('r','p') AND ns.nspname NOT IN ('pg_catalog','information_schema')"
    ).fetchall()
    return {r["table"]: int(r["n"]) for r in rows}
