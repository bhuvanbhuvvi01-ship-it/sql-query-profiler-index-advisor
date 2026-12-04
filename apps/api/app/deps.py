from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.errors import AppError, forbidden
from app.core.security import SESSION_COOKIE, decode_token
from app.models import ROLE_RANK, Role, User

DbSession = Annotated[Session, Depends(get_db)]


def current_user(request: Request, db: DbSession) -> User:
    """Authenticates via `Authorization: Bearer <jwt>` or the httpOnly session cookie."""
    token = None
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        token = auth[7:].strip()
    token = token or request.cookies.get(SESSION_COOKIE)
    payload = decode_token(token) if token else None
    if not payload:
        raise AppError(401, "UNAUTHORIZED", "Authentication required")
    user = db.get(User, payload.get("sub"))
    if user is None:
        raise AppError(401, "UNAUTHORIZED", "Authentication required")
    return user


CurrentUser = Annotated[User, Depends(current_user)]


def require_role(minimum: Role) -> Callable[[User], User]:
    """Role hierarchy: ADMIN ⊇ ANALYST ⊇ VIEWER. Roles are read from the database, so changes apply immediately."""

    def dependency(user: CurrentUser) -> User:
        if ROLE_RANK[user.role] < ROLE_RANK[minimum]:
            raise forbidden()
        return user

    return dependency


Analyst = Annotated[User, Depends(require_role(Role.ANALYST))]
Admin = Annotated[User, Depends(require_role(Role.ADMIN))]
