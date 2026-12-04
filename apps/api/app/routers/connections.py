from typing import Any

from fastapi import APIRouter, Response
from sqlalchemy import select

from app.core.config import get_settings
from app.core.errors import conflict, not_found
from app.core.security import decrypt, encrypt
from app.deps import Admin, CurrentUser, DbSession
from app.models import Connection
from app.schemas import ConnectionIn, ConnectionOut
from app.services import target

router = APIRouter(prefix="/connections", tags=["connections"])


def get_connection(db: DbSession, connection_id: str) -> Connection:
    conn = db.get(Connection, connection_id)
    if conn is None:
        raise not_found("Connection")
    return conn


@router.get("")
def list_connections(_: CurrentUser, db: DbSession) -> dict[str, list[ConnectionOut]]:
    rows = db.scalars(select(Connection).order_by(Connection.name)).all()
    return {"data": [ConnectionOut.model_validate(c) for c in rows]}


@router.post("", status_code=201)
def create_connection(body: ConnectionIn, user: Admin, db: DbSession) -> dict[str, Any]:
    """Admins register a target database. The DSN is verified, then stored encrypted (Fernet)."""
    target.validate_dsn(body.dsn)
    if db.scalar(select(Connection).where(Connection.name == body.name)):
        raise conflict(f'A connection named "{body.name}" already exists')
    info = target.test_connection(body.dsn)
    conn = Connection(name=body.name, dsn_encrypted=encrypt(body.dsn), display_target=target.display_target(body.dsn), created_by=user.id)
    db.add(conn)
    db.commit()
    return {"connection": ConnectionOut.model_validate(conn), "server": info}


@router.post("/{connection_id}/test")
def test(connection_id: str, _: CurrentUser, db: DbSession) -> dict[str, Any]:
    conn = get_connection(db, connection_id)
    return {"ok": True, "server": target.test_connection(decrypt(conn.dsn_encrypted))}


@router.get("/{connection_id}/schema")
def schema(connection_id: str, _: CurrentUser, db: DbSession) -> dict[str, Any]:
    """Tables with size and scan statistics, and every index with its usage."""
    conn = get_connection(db, connection_id)
    return target.describe_schema(decrypt(conn.dsn_encrypted), get_settings().statement_timeout_ms)


@router.delete("/{connection_id}", status_code=204)
def delete_connection(connection_id: str, _: Admin, db: DbSession) -> Response:
    db.delete(get_connection(db, connection_id))
    db.commit()
    return Response(status_code=204)
