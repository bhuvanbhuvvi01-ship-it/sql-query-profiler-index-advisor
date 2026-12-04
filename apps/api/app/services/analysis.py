"""Orchestrates one profiling run; shared by the API endpoint and the seed script."""

from typing import Any

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import decrypt
from app.models import Analysis, Connection, User
from app.services import advisor, plan, sql_guard, target


def run_analysis(db: Session, user: User, connection: Connection, sql: str, analyze: bool = True, advise: bool = True) -> Analysis:
    """EXPLAIN (ANALYZE, BUFFERS) in a read-only, rolled-back transaction, then what-if index
    analysis in a separate rolled-back transaction. Persists and returns the Analysis."""
    settings = get_settings()
    tree_sql = sql_guard.parse_select(sql)
    sql = sql.strip().rstrip(";").strip()
    dsn = decrypt(connection.dsn_encrypted)

    with target.target_connection(dsn, settings.statement_timeout_ms, read_only=True) as conn:
        result = plan.profile(conn, sql, analyze)

    recommendations: list[dict[str, Any]] = []
    if advise:
        # Index builds need a writable transaction; it is always rolled back.
        with target.target_connection(dsn, settings.whatif_timeout_ms, read_only=False) as conn:
            recommendations = advisor.evaluate(conn, sql, tree_sql, result.tree, result.total_cost, result.execution_ms, analyze)

    analysis = Analysis(
        connection_id=connection.id,
        user_id=user.id,
        sql=sql,
        fingerprint=sql_guard.fingerprint(sql),
        plan=result.tree,
        total_cost=result.total_cost,
        execution_ms=result.execution_ms,
        planning_ms=result.planning_ms,
        warnings=result.warnings,
        recommendations=recommendations,
    )
    db.add(analysis)
    db.commit()
    db.refresh(analysis)
    return analysis
