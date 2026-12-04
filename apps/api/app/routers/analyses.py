import math

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import func, select

from app.core.config import get_settings
from app.core.errors import forbidden, not_found
from app.core.ratelimit import rate_limit
from app.deps import Analyst, CurrentUser, DbSession
from app.models import ROLE_RANK, Analysis, Role
from app.routers.connections import get_connection
from app.schemas import AnalysisOut, AnalysisSummary, AnalyzeIn, Page
from app.services.analysis import run_analysis

router = APIRouter(prefix="/analyses", tags=["analyses"])


def _summary(a: Analysis) -> AnalysisSummary:
    best = max((r.get("improvementPct") or 0 for r in a.recommendations if r.get("verified")), default=None)
    return AnalysisSummary(
        id=a.id,
        connection_id=a.connection_id,
        sql=a.sql,
        fingerprint=a.fingerprint,
        total_cost=a.total_cost,
        execution_ms=a.execution_ms,
        warning_count=len(a.warnings),
        best_improvement_pct=best,
        created_at=a.created_at,
    )


def _out(a: Analysis) -> AnalysisOut:
    return AnalysisOut(
        id=a.id,
        connection_id=a.connection_id,
        connection_name=a.connection.name,
        sql=a.sql,
        fingerprint=a.fingerprint,
        plan=a.plan,
        total_cost=a.total_cost,
        execution_ms=a.execution_ms,
        planning_ms=a.planning_ms,
        warnings=a.warnings,
        recommendations=a.recommendations,
        created_at=a.created_at,
    )


@router.post(
    "",
    status_code=201,
    response_model=AnalysisOut,
    dependencies=[Depends(rate_limit("analyze", lambda: get_settings().analyze_rate_limit_per_minute))],
)
def create_analysis(body: AnalyzeIn, user: Analyst, db: DbSession) -> AnalysisOut:
    """Profiles a SELECT and returns its plan, findings and verified index recommendations."""
    analysis = run_analysis(db, user, get_connection(db, body.connection_id), body.sql, body.analyze, body.advise)
    return _out(analysis)


@router.get("", response_model=Page[AnalysisSummary])
def list_analyses(
    _: CurrentUser,
    db: DbSession,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100, alias="pageSize"),
    connection_id: str | None = Query(None, alias="connectionId", max_length=40),
    q: str | None = Query(None, max_length=200),
) -> Page[AnalysisSummary]:
    stmt = select(Analysis)
    if connection_id:
        stmt = stmt.where(Analysis.connection_id == connection_id)
    if q:
        stmt = stmt.where(Analysis.sql.ilike(f"%{q.replace('%', r'\%').replace('_', r'\_')}%"))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.order_by(Analysis.created_at.desc()).limit(page_size).offset((page - 1) * page_size)).all()
    return Page(
        data=[_summary(a) for a in rows], page=page, page_size=page_size, total=total, total_pages=max(1, math.ceil(total / page_size))
    )


@router.get("/{analysis_id}", response_model=AnalysisOut)
def get_analysis(analysis_id: str, _: CurrentUser, db: DbSession) -> AnalysisOut:
    a = db.get(Analysis, analysis_id)
    if a is None:
        raise not_found("Analysis")
    return _out(a)


@router.delete("/{analysis_id}", status_code=204)
def delete_analysis(analysis_id: str, user: Analyst, db: DbSession) -> Response:
    a = db.get(Analysis, analysis_id)
    if a is None:
        raise not_found("Analysis")
    if a.user_id != user.id and ROLE_RANK[user.role] < ROLE_RANK[Role.ADMIN]:
        raise forbidden("Only the author or an admin can delete an analysis")
    db.delete(a)
    db.commit()
    return Response(status_code=204)
