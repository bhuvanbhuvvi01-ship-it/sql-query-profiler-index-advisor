from typing import Any

from fastapi import APIRouter
from sqlalchemy import func, select

from app.deps import CurrentUser, DbSession
from app.models import Analysis, Connection, SlowLog, SlowQuery

router = APIRouter(prefix="/stats", tags=["stats"])


@router.get("")
def stats(_: CurrentUser, db: DbSession) -> dict[str, Any]:
    analyses = db.scalar(select(func.count()).select_from(Analysis)) or 0
    recent = db.scalars(select(Analysis).order_by(Analysis.created_at.desc()).limit(200)).all()
    recs = [r for a in recent for r in a.recommendations if r.get("verified")]
    top_slow = db.execute(select(SlowQuery, SlowLog.name).join(SlowLog).order_by(SlowQuery.total_ms.desc()).limit(5)).all()
    warnings: dict[str, int] = {}
    for a in recent:
        for w in a.warnings:
            warnings[w["code"]] = warnings.get(w["code"], 0) + 1
    return {
        "totals": {
            "analyses": analyses,
            "connections": db.scalar(select(func.count()).select_from(Connection)) or 0,
            "slowLogs": db.scalar(select(func.count()).select_from(SlowLog)) or 0,
            "recommendations": len(recs),
            "avgImprovementPct": round(sum(r["improvementPct"] for r in recs) / len(recs), 1) if recs else None,
        },
        "warningsByCode": [{"code": k, "count": v} for k, v in sorted(warnings.items(), key=lambda kv: -kv[1])],
        "topSlowQueries": [
            {
                "id": q.id,
                "logName": name,
                "normalizedSql": q.normalized_sql,
                "exampleSql": q.example_sql,
                "calls": q.calls,
                "totalMs": q.total_ms,
                "meanMs": q.mean_ms,
            }
            for q, name in top_slow
        ],
    }
