from fastapi import APIRouter, Response
from sqlalchemy import func, select

from app.core.config import get_settings
from app.core.errors import AppError, bad_request, not_found
from app.deps import Analyst, CurrentUser, DbSession
from app.models import SlowLog, SlowQuery
from app.schemas import SlowLogIn, SlowLogOut, SlowLogSummary, SlowQueryOut
from app.services import slowlog

router = APIRouter(prefix="/slow-logs", tags=["slow logs"])


def _summary(log: SlowLog, query_count: int) -> SlowLogSummary:
    return SlowLogSummary(
        id=log.id, name=log.name, entry_count=log.entry_count, total_ms=log.total_ms, query_count=query_count, created_at=log.created_at
    )


@router.post("", status_code=201, response_model=SlowLogOut)
def upload(body: SlowLogIn, user: Analyst, db: DbSession) -> SlowLogOut:
    """Parses a PostgreSQL log (log_min_duration_statement output) into ranked query fingerprints."""
    if len(body.content.encode()) > get_settings().max_log_upload_bytes:
        raise AppError(413, "PAYLOAD_TOO_LARGE", "Log is larger than the upload limit")
    entries = slowlog.parse_entries(body.content)
    if not entries:
        raise bad_request("No 'duration: … ms statement:' entries found. Enable log_min_duration_statement and paste the log output.")
    groups = slowlog.aggregate(entries)
    log = SlowLog(name=body.name.strip(), user_id=user.id, entry_count=len(entries), total_ms=round(sum(e.ms for e in entries), 3))
    log.queries = [
        SlowQuery(
            fingerprint=g.fingerprint,
            normalized_sql=g.normalized,
            example_sql=g.example,
            calls=g.calls,
            total_ms=round(g.total_ms, 3),
            mean_ms=round(g.mean_ms, 3),
            p95_ms=round(g.p95_ms, 3),
            max_ms=round(g.max_ms, 3),
        )
        for g in groups
    ]
    db.add(log)
    db.commit()
    db.refresh(log)
    return SlowLogOut(**_summary(log, len(log.queries)).model_dump(), queries=[SlowQueryOut.model_validate(q) for q in log.queries])


@router.get("")
def list_logs(_: CurrentUser, db: DbSession) -> dict[str, list[SlowLogSummary]]:
    counts = dict(db.execute(select(SlowQuery.log_id, func.count()).group_by(SlowQuery.log_id)).tuples().all())
    logs = db.scalars(select(SlowLog).order_by(SlowLog.created_at.desc())).all()
    return {"data": [_summary(lg, counts.get(lg.id, 0)) for lg in logs]}


@router.get("/{log_id}", response_model=SlowLogOut)
def get_log(log_id: str, _: CurrentUser, db: DbSession) -> SlowLogOut:
    log = db.get(SlowLog, log_id)
    if log is None:
        raise not_found("Slow log")
    return SlowLogOut(**_summary(log, len(log.queries)).model_dump(), queries=[SlowQueryOut.model_validate(q) for q in log.queries])


@router.delete("/{log_id}", status_code=204)
def delete_log(log_id: str, _: Analyst, db: DbSession) -> Response:
    log = db.get(SlowLog, log_id)
    if log is None:
        raise not_found("Slow log")
    db.delete(log)
    db.commit()
    return Response(status_code=204)
