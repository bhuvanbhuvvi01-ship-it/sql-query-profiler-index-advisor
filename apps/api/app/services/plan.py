"""Runs EXPLAIN and turns PostgreSQL's JSON plan into a normalised tree plus findings."""

from dataclasses import dataclass, field
from itertools import count
from typing import Any

import psycopg

from app.core.errors import AppError
from app.services.target import map_db_error, table_row_estimates


@dataclass
class PlanResult:
    tree: dict[str, Any]
    total_cost: float
    execution_ms: float | None
    planning_ms: float | None
    warnings: list[dict[str, Any]] = field(default_factory=list)


def explain(conn: psycopg.Connection[dict[str, Any]], sql: str, analyze: bool) -> dict[str, Any]:
    """Returns PostgreSQL's raw JSON plan document (the first element of the EXPLAIN output)."""
    options = "ANALYZE, BUFFERS, TIMING, FORMAT JSON" if analyze else "FORMAT JSON"
    try:
        # The SQL has been validated as a single read-only SELECT by sql_guard before reaching here.
        row = conn.execute(f"EXPLAIN ({options}) {sql}").fetchone()
    except psycopg.Error as exc:
        raise map_db_error(exc) from exc
    if row is None:
        raise AppError(500, "EXPLAIN_FAILED", "EXPLAIN returned no plan")
    doc = row["QUERY PLAN"]
    plan_doc: dict[str, Any] = doc[0] if isinstance(doc, list) else doc
    return plan_doc


def _node(raw: dict[str, Any], ids: "count[int]", analyzed: bool) -> dict[str, Any]:
    loops = raw.get("Actual Loops", 1) or 1
    children = [_node(c, ids, analyzed) for c in raw.get("Plans", [])]
    total_time = raw["Actual Total Time"] * loops if analyzed and "Actual Total Time" in raw else None
    # Exclusive ("self") time: this node's time minus its children's.
    child_time = sum(c["totalTimeMs"] or 0 for c in children)
    self_time = max(0.0, total_time - child_time) if total_time is not None else None
    actual_rows = raw["Actual Rows"] * loops if analyzed and "Actual Rows" in raw else None
    planned_rows = raw.get("Plan Rows", 0) * loops
    return {
        "id": next(ids),
        "nodeType": raw.get("Node Type"),
        "relation": raw.get("Relation Name"),
        "alias": raw.get("Alias"),
        "indexName": raw.get("Index Name"),
        "joinType": raw.get("Join Type"),
        "strategy": raw.get("Strategy"),
        "startupCost": raw.get("Startup Cost"),
        "totalCost": raw.get("Total Cost"),
        "planRows": planned_rows,
        "actualRows": actual_rows,
        "loops": loops if analyzed else None,
        "totalTimeMs": round(total_time, 3) if total_time is not None else None,
        "selfTimeMs": round(self_time, 3) if self_time is not None else None,
        "filter": raw.get("Filter"),
        "indexCond": raw.get("Index Cond"),
        "joinCond": raw.get("Hash Cond") or raw.get("Merge Cond") or raw.get("Join Filter"),
        "rowsRemovedByFilter": (raw.get("Rows Removed by Filter", 0) * loops) if analyzed else None,
        "sortKey": raw.get("Sort Key"),
        "sortMethod": raw.get("Sort Method"),
        "sortSpaceType": raw.get("Sort Space Type"),
        "sortSpaceKb": raw.get("Sort Space Used"),
        "hashBatches": raw.get("Hash Batches"),
        "sharedHitBlocks": raw.get("Shared Hit Blocks"),
        "sharedReadBlocks": raw.get("Shared Read Blocks"),
        "tempWrittenBlocks": raw.get("Temp Written Blocks"),
        "children": children,
    }


def walk(node: dict[str, Any]) -> list[dict[str, Any]]:
    out = [node]
    for c in node["children"]:
        out.extend(walk(c))
    return out


def _annotate_share(tree: dict[str, Any]) -> None:
    """Adds each node's share of total runtime (or cost when not analysed) for heat-mapping."""
    nodes = walk(tree)
    if tree["totalTimeMs"]:
        total = sum(n["selfTimeMs"] or 0 for n in nodes) or 1.0
        for n in nodes:
            n["share"] = round((n["selfTimeMs"] or 0) / total, 4)
    else:
        # Exclusive cost approximation: node cost minus children's cost.
        for n in nodes:
            n["selfCost"] = max(0.0, (n["totalCost"] or 0) - sum(c["totalCost"] or 0 for c in n["children"]))
        total = sum(n["selfCost"] for n in nodes) or 1.0
        for n in nodes:
            n["share"] = round(n.pop("selfCost") / total, 4)


LARGE_SCAN_ROWS = 10_000


def find_warnings(tree: dict[str, Any], analyzed: bool, table_rows: dict[str, int] | None = None) -> list[dict[str, Any]]:
    """table_rows (from pg_class) gives scan sizes when the query was not executed."""
    warnings: list[dict[str, Any]] = []
    table_rows = table_rows or {}
    for n in walk(tree):
        nid = n["id"]
        if n["nodeType"] == "Seq Scan":
            # Without ANALYZE, a seq scan reads the whole table: use the table's row estimate.
            scanned = (
                (n["actualRows"] or 0) + (n["rowsRemovedByFilter"] or 0) if analyzed else table_rows.get(n["relation"] or "", n["planRows"])
            )
            removed = n["rowsRemovedByFilter"] or 0
            if n["filter"] and scanned >= LARGE_SCAN_ROWS:
                selectivity = (n["actualRows"] or 0) / scanned if analyzed and scanned else None
                if selectivity is None and scanned:
                    selectivity = n["planRows"] / scanned
                severity = "high" if selectivity is not None and selectivity < 0.05 else "medium"
                detail = (
                    f"Read {scanned:,} rows of {n['relation']} to keep {n['actualRows']:,} ({removed:,} discarded by the filter)."
                    if analyzed
                    else f"Sequential scan of all ~{scanned:,} rows of {n['relation']} to find ~{n['planRows']:,} matching {n['filter']}."
                )
                warnings.append(
                    {
                        "code": "SEQ_SCAN_WITH_FILTER",
                        "severity": severity,
                        "nodeId": nid,
                        "title": f"Full table scan on {n['relation']}",
                        "detail": detail + " An index on the filtered columns would let PostgreSQL read only matching rows.",
                    }
                )
        if analyzed and n["actualRows"] is not None and n["planRows"]:
            est, act = max(n["planRows"], 1), max(n["actualRows"], 1)
            ratio = max(est / act, act / est)
            if ratio >= 10 and max(est, act) >= 1_000:
                warnings.append(
                    {
                        "code": "ROW_MISESTIMATE",
                        "severity": "medium",
                        "nodeId": nid,
                        "title": f"Row estimate off by {ratio:,.0f}× on {n['nodeType']}",
                        "detail": f"Planner expected {n['planRows']:,} rows but got {n['actualRows']:,}. Run ANALYZE on the table, or raise its statistics target, so the planner chooses better joins.",
                    }
                )
        if n["sortSpaceType"] == "Disk":
            warnings.append(
                {
                    "code": "SORT_SPILLED_TO_DISK",
                    "severity": "medium",
                    "nodeId": nid,
                    "title": "Sort spilled to disk",
                    "detail": f"The sort used {n['sortSpaceKb'] or 0:,} kB of temporary files. Increase work_mem for this query, or add an index that returns rows already sorted.",
                }
            )
        if (n["hashBatches"] or 1) > 1:
            warnings.append(
                {
                    "code": "HASH_MULTIPLE_BATCHES",
                    "severity": "low",
                    "nodeId": nid,
                    "title": f"Hash table split into {n['hashBatches']} batches",
                    "detail": "The hash didn't fit in work_mem and spilled to disk. Consider a higher work_mem or a more selective join input.",
                }
            )
        if analyzed and n["nodeType"] == "Nested Loop" and len(n["children"]) == 2:
            inner = n["children"][1]
            if (inner["loops"] or 0) >= 1_000 and inner["nodeType"] == "Seq Scan":
                warnings.append(
                    {
                        "code": "NESTED_LOOP_SEQ_SCAN",
                        "severity": "high",
                        "nodeId": inner["id"],
                        "title": f"Sequential scan repeated {inner['loops']:,} times",
                        "detail": f"The inner side of a nested loop scans {inner['relation']} once per outer row. Index the join column.",
                    }
                )
    order = {"high": 0, "medium": 1, "low": 2}
    return sorted(warnings, key=lambda w: order[w["severity"]])


def profile(conn: psycopg.Connection[dict[str, Any]], sql: str, analyze: bool) -> PlanResult:
    doc = explain(conn, sql, analyze)
    tree = _node(doc["Plan"], count(1), analyze)
    _annotate_share(tree)
    return PlanResult(
        tree=tree,
        total_cost=float(doc["Plan"]["Total Cost"]),
        execution_ms=doc.get("Execution Time"),
        planning_ms=doc.get("Planning Time"),
        warnings=find_warnings(tree, analyze, table_row_estimates(conn)),
    )
