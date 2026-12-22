from datetime import UTC, datetime, timedelta
from hashlib import sha256
from secrets import compare_digest, token_urlsafe
from typing import Annotated

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import APIRouter, Depends, Header, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select, update

from .contracts import Account
from .db import sessions, user_line_access, users
from .errors import ApiError

COOKIE_NAME = "steelvision_session"
AUTH_TAG = "Аутентификация"
passwords = PasswordHasher()
router = APIRouter(prefix="/api", tags=[AUTH_TAG])
PUBLIC_ACCOUNT_FIELDS = (users.c.id, users.c.username, users.c.role, users.c.can_force_segmentation)


class SignIn(BaseModel):
    username: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=1, max_length=256)


def bearer_matches(authorization: str | None, token: str) -> bool:
    return compare_digest((authorization or "").encode(), f"Bearer {token}".encode())


def token_hash(token: str) -> str:
    return sha256(token.encode()).hexdigest()


def enforce_origin(request: Request) -> None:
    origin = request.headers.get("origin")
    if origin is not None and origin != request.app.state.settings.public_origin:
        raise ApiError(403, "origin_forbidden")


def current_user(request: Request):
    token = request.cookies.get(COOKIE_NAME)
    if not token or len(token) > 128:
        raise ApiError(401, "authentication_required")
    with request.app.state.engine.connect() as conn:
        user = conn.execute(
            select(*PUBLIC_ACCOUNT_FIELDS).join(sessions).where(
                sessions.c.token_hash == token_hash(token),
                sessions.c.revoked_at.is_(None),
                sessions.c.expires_at > datetime.now(UTC),
                users.c.deleted_at.is_(None),
            )
        ).mappings().one_or_none()
    if user is None:
        raise ApiError(401, "authentication_required")
    return user


def require_operator(user):
    if user["role"] != "operator":
        raise ApiError(403, "operator_required")
    return user


def operator(user=Depends(current_user)):
    return require_operator(user)


def admin(user=Depends(current_user)):
    if user["role"] != "admin":
        raise ApiError(403, "admin_required")
    return user


def lock_active_user(conn, user_id, *, error_code="authentication_required"):
    user = conn.execute(select(*PUBLIC_ACCOUNT_FIELDS).where(
        users.c.id == user_id, users.c.deleted_at.is_(None),
    ).with_for_update(read=True)).mappings().one_or_none()
    if user is None:
        raise ApiError(401, error_code)
    return user


def assigned_lines(user_id):
    return select(user_line_access.c.line_id).where(user_line_access.c.user_id == user_id)


def authenticate_line(
    request: Request,
    line_id: str,
    authorization: Annotated[str | None, Header()] = None,
) -> None:
    line = request.app.state.settings.lines.get(line_id)
    if line is None or not bearer_matches(authorization, line.callback_token):
        raise ApiError(401, "invalid_service_credentials")


def authenticate_probe(
    request: Request,
    authorization: Annotated[str | None, Header()] = None,
) -> None:
    if not bearer_matches(authorization, request.app.state.settings.probe_token):
        raise ApiError(401, "invalid_service_credentials")


@router.post("/session", summary="Войти", response_model=Account, dependencies=[Depends(enforce_origin)])
def login(credentials: SignIn, request: Request, response: Response):
    engine = request.app.state.engine
    settings = request.app.state.settings
    with engine.connect() as conn:
        user = conn.execute(
            select(users).where(users.c.username == credentials.username, users.c.deleted_at.is_(None))
        ).mappings().one_or_none()
    try:
        passwords.verify(user["password_hash"] if user else request.app.state.dummy_hash, credentials.password)
    except (VerificationError, InvalidHashError):
        raise ApiError(401, "invalid_credentials") from None
    if user is None:
        raise ApiError(401, "invalid_credentials")

    token = token_urlsafe(32)
    lifetime = timedelta(hours=settings.session_hours)
    with engine.begin() as conn:
        user = lock_active_user(conn, user["id"], error_code="invalid_credentials")
        old_token = request.cookies.get(COOKIE_NAME)
        if old_token and len(old_token) <= 128:
            conn.execute(
                update(sessions).where(sessions.c.token_hash == token_hash(old_token))
                .values(revoked_at=datetime.now(UTC))
            )
        conn.execute(sessions.insert().values(
            token_hash=token_hash(token), user_id=user["id"], expires_at=datetime.now(UTC) + lifetime,
        ))
    response.set_cookie(
        COOKIE_NAME, token, max_age=int(lifetime.total_seconds()), httponly=True,
        secure=settings.cookie_secure, samesite="lax",
    )
    return {field.key: user[field.key] for field in PUBLIC_ACCOUNT_FIELDS}


@router.get("/me", summary="Текущий пользователь", response_model=Account)
def me(user=Depends(current_user)):
    return dict(user)


@router.delete(
    "/session", summary="Выйти", status_code=204, dependencies=[Depends(current_user), Depends(enforce_origin)],
)
def logout(request: Request, response: Response):
    token = request.cookies[COOKIE_NAME]
    with request.app.state.engine.begin() as conn:
        conn.execute(
            update(sessions).where(sessions.c.token_hash == token_hash(token)).values(revoked_at=datetime.now(UTC))
        )
    response.delete_cookie(
        COOKIE_NAME, httponly=True, secure=request.app.state.settings.cookie_secure, samesite="lax",
    )
