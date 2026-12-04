"""Index advisor.

1. Extract the columns each table is filtered, joined and sorted on from the SQL (sqlglot).
2. Keep only tables the plan actually reads with sequential scans (or sorts on).
3. Build B-tree candidates: equality columns first, then one range column, then ORDER BY.
4. Drop candidates already covered by an existing index's leading columns.
5. Verify each candidate "what-if": inside a transaction, CREATE INDEX, re-plan the query,
   measure, then ROLLBACK. The savings reported are PostgreSQL's own numbers, not guesses.
"""

import re
from dataclasses import dataclass, field
from typing import Any

import psycopg
from sqlglot import exp

from app.services.plan import explain, walk
from app.services.target import existing_index_columns

MAX_CANDIDATES = 5
MAX_INDEX_COLUMNS = 3
MIN_IMPROVEMENT = 0.10


@dataclass
class TableUsage:
    equality: list[str] = field(default_factory=list)
    range: list[str] = field(default_factory=list)
    join: list[str] = field(default_factory=list)
    order: list[str] = field(default_factory=list)

    def add(self, bucket: str, column: str) -> None:
        target: list[str] = getattr(self, bucket)
        if column not in target:
            target.append(column)


def _alias_map(tree: exp.Query) -> dict[str, str]:
    """alias (or bare name) → real table name, for every table in the query."""
    out: dict[str, str] = {}
    for t in tree.find_all(exp.Table):
        name = t.name
        if not name:
            continue
        out[t.alias_or_name] = name
        out.setdefault(name, name)
    return out


def _resolve(col: exp.Column, aliases: dict[str, str]) -> tuple[str, str] | None:
    if not isinstance(col, exp.Column) or not col.name:
        return None
    if col.table:
        table = aliases.get(col.table)
        return (table, col.name) if table else None
    tables = set(aliases.values())
    # Unqualified column: only attributable when the query touches a single table.
    return (next(iter(tables)), col.name) if len(tables) == 1 else None


def extract_usage(tree: exp.Query) -> dict[str, TableUsage]:
    aliases = _alias_map(tree)
    usage: dict[str, TableUsage] = {}

    def record(node: Any, bucket: str) -> None:
        if isinstance(node, exp.Column):
            resolved = _resolve(node, aliases)
            if resolved:
                usage.setdefault(resolved[0], TableUsage()).add(bucket, resolved[1])

    for where in tree.find_all(exp.Where):
        for cmp in where.find_all(exp.EQ, exp.In, exp.GT, exp.GTE, exp.LT, exp.LTE, exp.Between, exp.Like, exp.ILike, exp.Is):
            left = cmp.this if not isinstance(cmp, exp.EQ | exp.GT | exp.GTE | exp.LT | exp.LTE) else cmp.left
            right = cmp.expression if isinstance(cmp, exp.EQ | exp.GT | exp.GTE | exp.LT | exp.LTE) else None
            if isinstance(cmp, exp.EQ) and isinstance(left, exp.Column) and isinstance(right, exp.Column):
                record(left, "join")
                record(right, "join")
            elif isinstance(cmp, exp.EQ | exp.In | exp.Is):
                record(left if isinstance(left, exp.Column) else right or left, "equality")
            elif isinstance(cmp, exp.Like):
                # Only prefix patterns ('abc%') can use a B-tree.
                pattern = cmp.expression
                if isinstance(pattern, exp.Literal) and not str(pattern.this).startswith("%"):
                    record(cmp.this, "range")
            elif not isinstance(cmp, exp.ILike):
                record(left if isinstance(left, exp.Column) else right or left, "range")

    for join in tree.find_all(exp.Join):
        on = join.args.get("on")
        if on is not None:
            for eq in on.find_all(exp.EQ):
                if isinstance(eq.left, exp.Column) and isinstance(eq.right, exp.Column):
                    record(eq.left, "join")
                    record(eq.right, "join")
                elif isinstance(eq.left, exp.Column):
                    record(eq.left, "equality")

    order = tree.args.get("order")
    if order is not None:
        for ordered in order.expressions:
            if isinstance(ordered.this, exp.Column):
                record(ordered.this, "order")
    return usage


def _covered(columns: list[str], existing: list[list[str]]) -> bool:
    """True if an existing index already starts with these columns."""
    return any(ix[: len(columns)] == columns for ix in existing)


def _identifier(name: str) -> str:
    return name if re.fullmatch(r"[a-z_][a-z0-9_]*", name) else '"' + name.replace('"', '""') + '"'


def build_candidates(usage: dict[str, TableUsage], plan_tree: dict[str, Any], existing: dict[str, list[list[str]]]) -> list[dict[str, Any]]:
    seq_scanned = {n["relation"] for n in walk(plan_tree) if n["nodeType"] in ("Seq Scan", "Parallel Seq Scan") and n["relation"]}
    sorted_rel = any(n["nodeType"] in ("Sort", "Incremental Sort") for n in walk(plan_tree))
    candidates: list[dict[str, Any]] = []
    seen: set[tuple[str, tuple[str, ...]]] = set()

    def add(table: str, cols: list[str], reason: str) -> None:
        cols = cols[:MAX_INDEX_COLUMNS]
        key = (table, tuple(cols))
        if not cols or key in seen or _covered(cols, existing.get(table, [])):
            return
        seen.add(key)
        candidates.append({"table": table, "columns": cols, "reason": reason})

    for table, u in usage.items():
        if table not in seq_scanned:
            continue
        filter_cols = u.equality + [c for c in u.range[:1] if c not in u.equality]
        if filter_cols:
            parts = []
            if u.equality:
                parts.append(f"equality filter on {', '.join(u.equality)}")
            if u.range:
                parts.append(f"range filter on {u.range[0]}")
            tail = [c for c in u.order if c not in filter_cols] if not u.range else []
            add(table, filter_cols + tail, " and ".join(parts) + (f", then sorted by {tail[0]}" if tail else ""))
        for col in u.join:
            add(table, [col], f"join key {col} is scanned sequentially")
        if sorted_rel and u.order and not filter_cols:
            add(table, u.order, f"ORDER BY {', '.join(u.order)} could be served in index order")
    return candidates[:MAX_CANDIDATES]


def _index_name(table: str, columns: list[str]) -> str:
    raw = f"idx_{table}_{'_'.join(columns)}"
    return re.sub(r"[^a-z0-9_]", "_", raw.lower())[:60]


def evaluate(
    conn: psycopg.Connection[dict[str, Any]],
    sql: str,
    tree_sql: exp.Query,
    plan_tree: dict[str, Any],
    base_cost: float,
    base_ms: float | None,
    analyze: bool,
) -> list[dict[str, Any]]:
    """What-if analysis. Must run in a read-write transaction that the caller rolls back."""
    existing = existing_index_columns(conn)
    candidates = build_candidates(extract_usage(tree_sql), plan_tree, existing)
    results: list[dict[str, Any]] = []
    for cand in candidates:
        name = _index_name(cand["table"], cand["columns"])
        cols = ", ".join(_identifier(c) for c in cand["columns"])
        ddl = f"CREATE INDEX CONCURRENTLY {name} ON {_identifier(cand['table'])} ({cols});"
        rec: dict[str, Any] = {**cand, "indexName": name, "ddl": ddl, "verified": False}
        try:
            conn.execute("SAVEPOINT whatif")
            conn.execute(f"CREATE INDEX {name} ON {_identifier(cand['table'])} ({cols})")
            size = conn.execute("SELECT pg_relation_size(%s::regclass) AS b", (name,)).fetchone()
            after = explain(conn, sql, analyze)
            nodes = _flatten_raw(after["Plan"])
            used = any(n.get("Index Name") == name for n in nodes)
            cost_after = float(after["Plan"]["Total Cost"])
            improvement = (base_cost - cost_after) / base_cost if base_cost > 0 else 0.0
            rec.update(
                verified=True,
                usedByPlanner=used,
                costBefore=round(base_cost, 2),
                costAfter=round(cost_after, 2),
                improvementPct=round(improvement * 100, 1),
                timeBeforeMs=round(base_ms, 3) if base_ms is not None else None,
                timeAfterMs=round(after["Execution Time"], 3) if analyze and "Execution Time" in after else None,
                indexBytes=size["b"] if size else None,
            )
        except psycopg.Error as exc:
            rec["error"] = (getattr(exc, "diag", None) and exc.diag.message_primary) or str(exc).splitlines()[0]
        finally:
            conn.execute("ROLLBACK TO SAVEPOINT whatif")
        if rec["verified"] and (not rec["usedByPlanner"] or rec["improvementPct"] < MIN_IMPROVEMENT * 100):
            continue
        results.append(rec)
    results.sort(key=lambda r: -(r.get("improvementPct") or 0))
    return results


def _flatten_raw(node: dict[str, Any]) -> list[dict[str, Any]]:
    out = [node]
    for c in node.get("Plans", []):
        out.extend(_flatten_raw(c))
    return out
