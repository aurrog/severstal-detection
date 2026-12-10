from collections import defaultdict
from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert

from .audit import record_event
from .auth import PUBLIC_ACCOUNT_FIELDS, admin, enforce_origin, lock_active_user, passwords
from .contracts import Account, Role
from .db import ACTIVE_RUN, audit_events, lines, model_slots, model_versions, runs, sessions, user_line_access, users
from .errors import ApiError
from .registry import stored_model

router = APIRouter(prefix="/api/admin", tags=["Управление пользователями"], dependencies=[Depends(admin)])

LineId = Annotated[str, Field(min_length=1, max_length=32)]


class UserAccess(BaseModel):
    role: Role
    can_force_segmentation: bool = False
    line_ids: list[LineId] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def validate_force_permission(self):
        if self.can_force_segmentation and self.role != "operator":
            raise ValueError("Manual segmentation can only be granted to an operator")
        return self


class NewAccount(UserAccess):
    username: str = Field(min_length=1, max_length=80, pattern=r"^\S+$")
    password: str = Field(min_length=8, max_length=256)


class ManagedAccount(Account):
    line_ids: list[str]


class AdminDirectory(BaseModel):
    users: list[ManagedAccount]
    lines: dict[str, str]


ModelKind = Literal["classifier", "segmenter"]


class ModelVersion(BaseModel):
    id: str
    kind: ModelKind
    sha256: str
    threshold: float
    registry_version: str
    created_at: datetime


class ModelCatalog(BaseModel):
    active: dict[ModelKind, str | None]
    versions: list[ModelVersion]


class ActivateModel(BaseModel):
    version_id: str = Field(min_length=1, max_length=100)


class AuditView(BaseModel):
    id: UUID
    actor_id: UUID | None
    action: str
    subject: str
    details: dict
    occurred_at: datetime
    mlflow_run_id: str | None


def validate_lines(conn, line_ids: list[str]) -> list[str]:
    requested = sorted(set(line_ids))
    if requested:
        known = set(conn.scalars(select(lines.c.id).where(lines.c.id.in_(requested))))
        if known != set(requested):
            raise ApiError(422, "unknown_line")
    return requested


def add_line_access(conn, user_id, line_ids):
    if line_ids:
        conn.execute(user_line_access.insert(), [{"user_id": user_id, "line_id": line_id} for line_id in line_ids])


def lock_managed_account(conn, actor_id, user_id):
    accounts = {row["id"]: row for row in conn.execute(select(*PUBLIC_ACCOUNT_FIELDS, users.c.deleted_at).where(
        users.c.id.in_((actor_id, user_id)),
    ).order_by(users.c.id).with_for_update()).mappings()}
    actor = accounts.get(actor_id)
    if actor is None or actor["deleted_at"] is not None or actor["role"] != "admin":
        raise ApiError(403, "admin_required")
    target = accounts.get(user_id)
    if target is None:
        raise ApiError(404, "user_not_found")
    return target


@router.get("/users", response_model=AdminDirectory)
def list_users(request: Request):
    with request.app.state.engine.connect() as conn:
        accounts = conn.execute(select(*PUBLIC_ACCOUNT_FIELDS).where(users.c.deleted_at.is_(None))
                                .order_by(users.c.username)).mappings().all()
        assignments = defaultdict(list)
        for user_id, line_id in conn.execute(
            select(user_line_access).order_by(user_line_access.c.line_id)
        ):
            assignments[user_id].append(line_id)
        available = dict(conn.execute(select(lines.c.id, lines.c.name).order_by(lines.c.id)).tuples().all())
    return {
        "users": [{**account, "line_ids": assignments[account["id"]]} for account in accounts],
        "lines": available,
    }


@router.post("/users", status_code=201, response_model=ManagedAccount, dependencies=[Depends(enforce_origin)])
def create_user(body: NewAccount, request: Request, actor=Depends(admin)):
    password_hash = passwords.hash(body.password)
    with request.app.state.engine.begin() as conn:
        if lock_active_user(conn, actor["id"])["role"] != "admin":
            raise ApiError(403, "admin_required")
        line_ids = validate_lines(conn, body.line_ids)
        account = conn.execute(insert(users).values(
            id=uuid4(), username=body.username, password_hash=password_hash,
            role=body.role, can_force_segmentation=body.can_force_segmentation,
        ).on_conflict_do_nothing(index_elements=[users.c.username]).returning(*PUBLIC_ACCOUNT_FIELDS)).mappings().one_or_none()
        if account is None:
            raise ApiError(409, "username_taken")
        add_line_access(conn, account["id"], line_ids)
        record_event(conn, actor["id"], "user_created", account["id"], role=body.role, lines=line_ids,
                     can_force_segmentation=body.can_force_segmentation)
    return {**account, "line_ids": line_ids}


@router.put("/users/{user_id}/access", response_model=ManagedAccount, dependencies=[Depends(enforce_origin)])
def update_access(user_id: UUID, body: UserAccess, request: Request, actor=Depends(admin)):
    if user_id == actor["id"] and body.role != "admin":
        raise ApiError(409, "cannot_change_own_admin_role")
    with request.app.state.engine.begin() as conn:
        prior = lock_managed_account(conn, actor["id"], user_id)
        if prior["deleted_at"] is not None:
            raise ApiError(404, "user_not_found")
        line_ids = validate_lines(conn, body.line_ids)
        old_lines = sorted(conn.scalars(select(user_line_access.c.line_id).where(user_line_access.c.user_id == user_id)))
        if (prior["role"], prior["can_force_segmentation"], old_lines) == (body.role, body.can_force_segmentation, line_ids):
            return {**prior, "line_ids": old_lines}
        account = conn.execute(update(users).where(users.c.id == user_id).values(
            role=body.role, can_force_segmentation=body.can_force_segmentation,
        ).returning(*PUBLIC_ACCOUNT_FIELDS)).mappings().one()
        conn.execute(delete(user_line_access).where(user_line_access.c.user_id == user_id))
        add_line_access(conn, user_id, line_ids)
        record_event(conn, actor["id"], "access_updated", user_id, previous_role=prior["role"], role=body.role,
                     previous_lines=old_lines, lines=line_ids, previous_can_force=prior["can_force_segmentation"],
                     can_force_segmentation=body.can_force_segmentation)
    return {**account, "line_ids": line_ids}


@router.delete("/users/{user_id}", status_code=204, dependencies=[Depends(enforce_origin)])
def delete_user(user_id: UUID, request: Request, actor=Depends(admin)):
    if user_id == actor["id"]:
        raise ApiError(409, "cannot_delete_own_account")
    with request.app.state.engine.begin() as conn:
        account = lock_managed_account(conn, actor["id"], user_id)
        if account["deleted_at"] is not None:
            return
        active_run = conn.scalar(select(runs.c.id).where(
            runs.c.initiator_id == user_id, runs.c.status.in_(ACTIVE_RUN),
        ).limit(1))
        if active_run is not None:
            raise ApiError(409, "user_has_active_run")

        deleted_at = datetime.now(UTC)
        conn.execute(update(users).where(users.c.id == user_id).values(
            deleted_at=deleted_at, password_hash="", can_force_segmentation=False,
        ))
        conn.execute(update(sessions).where(sessions.c.user_id == user_id, sessions.c.revoked_at.is_(None))
                     .values(revoked_at=deleted_at))
        conn.execute(delete(user_line_access).where(user_line_access.c.user_id == user_id))
        record_event(conn, actor["id"], "user_deleted", user_id, role=account["role"])


@router.get("/models", response_model=ModelCatalog)
def list_models(request: Request):
    with request.app.state.engine.connect() as conn:
        active = dict(conn.execute(select(model_slots)).tuples().all())
        versions = conn.execute(select(model_versions).order_by(model_versions.c.created_at.desc())).mappings().all()
    return {"active": active, "versions": versions}


@router.put("/models/{kind}/active", response_model=ModelVersion, dependencies=[Depends(enforce_origin)])
def activate_model(kind: ModelKind, body: ActivateModel, request: Request, actor=Depends(admin)):
    settings = request.app.state.settings
    with request.app.state.engine.begin() as conn:
        if lock_active_user(conn, actor["id"])["role"] != "admin":
            raise ApiError(403, "admin_required")
        previous = conn.scalar(select(model_slots.c.active_version).where(model_slots.c.kind == kind).with_for_update())
        version = conn.execute(select(model_versions).where(
            model_versions.c.id == body.version_id, model_versions.c.kind == kind,
        )).mappings().one_or_none()
        if version is None:
            raise ApiError(404, "model_version_not_found")
        if not stored_model(settings, kind, version["sha256"]).is_file():
            raise ApiError(503, "model_artifact_unavailable")
        if previous != body.version_id:
            conn.execute(update(model_slots).where(model_slots.c.kind == kind).values(active_version=body.version_id))
            record_event(conn, actor["id"], "model_activated", kind, previous=previous, version=body.version_id,
                         registry_version=version["registry_version"])
    return version


@router.get("/audit", response_model=list[AuditView])
def list_audit(
    request: Request, limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    with request.app.state.engine.connect() as conn:
        return conn.execute(select(audit_events).order_by(audit_events.c.occurred_at.desc(), audit_events.c.id.desc())
                            .limit(limit).offset(offset)).mappings().all()
