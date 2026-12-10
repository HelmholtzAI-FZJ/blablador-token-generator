"""Roles administrators define (operator, maintainer, ...) and who holds them.

The built-in admin and teacher roles are listed too; they are the users'
flags and cannot be renamed, changed or deleted.
"""
import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, StrictBool, field_validator
from sqlalchemy import delete, func, insert, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app import course_mail
from app.access import access_of, admin_from_other_roles, apply_access_change, refuse_removing_last_admin
from app.api.admin import ADMIN_RATE_LIMIT, UserResponse, defined_roles_of, lock_admin_actor
from app.auth import get_current_admin
from app.config import get_config
from app.database import get_db
from app.models import Role, User, user_roles
from app.rate_limit import limiter, user_or_ip
from app.roles import BUILTIN_ADMIN, BUILTIN_ROLES, BUILTIN_TEACHER, ROLE_NAME_PATTERN
from app.timeutil import isoformat_utc
from app.validation import DisplayText, ResourceId

logger = logging.getLogger("token_generator.audit")
router = APIRouter(prefix="/api/admin", tags=["admin"])


def _role_name(value: str) -> str:
    if not ROLE_NAME_PATTERN.fullmatch(value):
        raise ValueError("Role names are 1-32 lowercase letters, digits, '-' or '_', starting with a letter")
    return value


class RoleResponse(BaseModel):
    """id is the name for a built-in role."""
    id: str
    name: str
    description: str | None = None
    grants_admin: bool
    grants_teaching: bool
    builtin: bool
    user_count: int
    created_at: str | None = None


class CreateRoleRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=32)
    description: Annotated[str, Field(max_length=255), DisplayText] | None = None
    grants_admin: StrictBool = False
    grants_teaching: StrictBool = False

    @field_validator("name")
    @classmethod
    def check_name(cls, value: str | None) -> str | None:
        return None if value is None else _role_name(value)


class UpdateRoleRequest(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=32)
    description: Annotated[str, Field(max_length=255), DisplayText] | None = None
    grants_admin: StrictBool | None = None
    grants_teaching: StrictBool | None = None

    @field_validator("name")
    @classmethod
    def check_name(cls, value: str | None) -> str | None:
        return None if value is None else _role_name(value)


class SetUserRolesRequest(BaseModel):
    # Role names, built-in (admin, teacher) or defined.
    roles: list[Annotated[str, Field(min_length=1, max_length=32)]] = Field(..., max_length=1000)


BUILTIN_DESCRIPTIONS = {
    BUILTIN_ADMIN: "Administers the service: the admin panel and API",
    BUILTIN_TEACHER: "Runs courses",
}


def _response(role: Role, user_count: int) -> RoleResponse:
    return RoleResponse(
        id=role.id, name=role.name, description=role.description, grants_admin=role.grants_admin,
        grants_teaching=role.grants_teaching, builtin=False, user_count=user_count,
        created_at=isoformat_utc(role.created_at),
    )


async def _locked_role(db: AsyncSession, role_id: str) -> Role:
    if role_id in BUILTIN_ROLES:
        raise HTTPException(status_code=400, detail="Built-in roles cannot be changed or deleted")
    role = (await db.execute(
        select(Role).where(Role.id == role_id).with_for_update().execution_options(populate_existing=True)
    )).scalar_one_or_none()
    if role is None:
        raise HTTPException(status_code=404, detail="Role not found")
    return role


async def _locked_holders(db: AsyncSession, role_id: str) -> list[User]:
    result = await db.execute(
        select(User).join(user_roles, user_roles.c.user_id == User.id)
        .where(user_roles.c.role_id == role_id).order_by(User.id).with_for_update()
    )
    return list(result.scalars().all())


async def _commit(db: AsyncSession, failure: str) -> None:
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=409, detail="A role with this name already exists")
    except Exception:
        await db.rollback()
        raise HTTPException(status_code=500, detail=failure)


def _reserved(name: str) -> None:
    if name in BUILTIN_ROLES:
        raise HTTPException(status_code=400, detail=f"'{name}' is a built-in role")


@router.get("/roles", response_model=list[RoleResponse])
@limiter.limit(ADMIN_RATE_LIMIT, key_func=user_or_ip)
async def list_roles(
    request: Request,
    admin: User = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    """The built-in roles, then the defined ones by name."""
    admins = await db.scalar(select(func.count()).select_from(User).where(User.is_admin.is_(True)))
    teachers = await db.scalar(select(func.count()).select_from(User).where(User.is_teacher.is_(True)))
    counts = dict((await db.execute(
        select(user_roles.c.role_id, func.count()).group_by(user_roles.c.role_id)
    )).all())
    roles = (await db.execute(select(Role).order_by(Role.name))).scalars().all()
    return [
        RoleResponse(id=BUILTIN_ADMIN, name=BUILTIN_ADMIN, description=BUILTIN_DESCRIPTIONS[BUILTIN_ADMIN],
                     grants_admin=True, grants_teaching=False, builtin=True, user_count=admins),
        RoleResponse(id=BUILTIN_TEACHER, name=BUILTIN_TEACHER, description=BUILTIN_DESCRIPTIONS[BUILTIN_TEACHER],
                     grants_admin=False, grants_teaching=True, builtin=True, user_count=teachers),
        *(_response(role, counts.get(role.id, 0)) for role in roles),
    ]


@router.post("/roles", response_model=RoleResponse)
@limiter.limit(ADMIN_RATE_LIMIT, key_func=user_or_ip)
async def create_role(
    request: Request,
    body: CreateRoleRequest,
    admin: User = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    _reserved(body.name)
    admin = await lock_admin_actor(db, admin.id, request)
    limit = get_config().roles.max_roles
    if await db.scalar(select(func.count()).select_from(Role)) >= limit:
        raise HTTPException(status_code=400, detail=f"At most {limit} roles can be defined (roles.max_roles)")
    if await db.scalar(select(func.count()).select_from(Role).where(Role.name == body.name)):
        raise HTTPException(status_code=409, detail="A role with this name already exists")
    role = Role(name=body.name, description=body.description or None,
                grants_admin=body.grants_admin, grants_teaching=body.grants_teaching)
    db.add(role)
    await _commit(db, "Failed to create role")
    logger.info("admin=%s action=create_role role_id=%s name=%s grants_admin=%s grants_teaching=%s",
                admin.id, role.id, role.name, role.grants_admin, role.grants_teaching)
    return _response(role, 0)


@router.patch("/roles/{role_id}", response_model=RoleResponse)
@limiter.limit(ADMIN_RATE_LIMIT, key_func=user_or_ip)
async def update_role(
    request: Request,
    role_id: ResourceId,
    body: UpdateRoleRequest,
    admin: User = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    """Changing what a role grants applies to everyone holding it: their
    sessions end when administration changes, and their courses close
    when teaching is removed."""
    if body.name is not None:
        _reserved(body.name)
    admin = await lock_admin_actor(db, admin.id, request)
    role = await _locked_role(db, role_id)
    if body.name is not None and body.name != role.name and await db.scalar(
        select(func.count()).select_from(Role).where(Role.name == body.name)
    ):
        raise HTTPException(status_code=409, detail="A role with this name already exists")
    holders = await _locked_holders(db, role.id)
    before = {holder.id: await access_of(db, holder) for holder in holders}
    if role.grants_admin and body.grants_admin is False:
        await refuse_removing_last_admin(db, await _losing_admin(db, holders, role.id))
    if body.name is not None:
        role.name = body.name
    if body.description is not None:
        role.description = body.description or None
    if body.grants_admin is not None:
        role.grants_admin = body.grants_admin
    if body.grants_teaching is not None:
        role.grants_teaching = body.grants_teaching
    granted, closed = await _apply_to_holders(db, holders, before)
    await _commit(db, "Failed to update role")
    logger.info("admin=%s action=update_role role_id=%s name=%s grants_admin=%s grants_teaching=%s "
                "holders=%d courses_closed=%d",
                admin.id, role.id, role.name, role.grants_admin, role.grants_teaching, len(holders), closed)
    for user in granted:
        course_mail.teacher_role_granted(user)
    return _response(role, len(holders))


@router.delete("/roles/{role_id}")
@limiter.limit(ADMIN_RATE_LIMIT, key_func=user_or_ip)
async def delete_role(
    request: Request,
    role_id: ResourceId,
    admin: User = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Takes the role from everyone holding it, with the same effects as
    removing what it grants."""
    admin = await lock_admin_actor(db, admin.id, request)
    role = await _locked_role(db, role_id)
    holders = await _locked_holders(db, role.id)
    before = {holder.id: await access_of(db, holder) for holder in holders}
    if role.grants_admin:
        await refuse_removing_last_admin(db, await _losing_admin(db, holders, role.id))
    await db.execute(delete(user_roles).where(user_roles.c.role_id == role.id))
    await db.delete(role)
    _, closed = await _apply_to_holders(db, holders, before)
    await _commit(db, "Failed to delete role")
    logger.info("admin=%s action=delete_role role_id=%s name=%s holders=%d courses_closed=%d",
                admin.id, role.id, role.name, len(holders), closed)
    return {"message": "Role deleted"}


async def _losing_admin(db: AsyncSession, holders: list[User], role_id: str) -> list[str]:
    """Holders who administer through this role alone."""
    return [holder.id for holder in holders
            if not holder.is_admin and not await admin_from_other_roles(db, holder.id, [role_id])]


async def _apply_to_holders(db: AsyncSession, holders: list[User], before: dict) -> tuple[list[User], int]:
    granted, closed = [], 0
    for holder in holders:
        after, closed_courses = await apply_access_change(db, holder, before[holder.id])
        closed += len(closed_courses)
        if after.teach and not before[holder.id].teach:
            granted.append(holder)
    return granted, closed


@router.put("/users/{user_id}/roles", response_model=UserResponse)
@limiter.limit(ADMIN_RATE_LIMIT, key_func=user_or_ip)
async def set_user_roles(
    request: Request,
    user_id: ResourceId,
    body: SetUserRolesRequest,
    admin: User = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    """Replace every role the user holds, built-in ones included."""
    wanted = set(body.roles)
    limit = get_config().roles.max_roles
    if len(wanted - set(BUILTIN_ROLES)) > limit:
        raise HTTPException(
            status_code=400,
            detail=f"At most {limit} defined roles can be assigned to one user (roles.max_roles)",
        )
    admin = await lock_admin_actor(db, admin.id, request)
    user = (await db.execute(
        select(User).where(User.id == user_id).with_for_update().execution_options(populate_existing=True)
    )).scalar_one_or_none()
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    if user.is_course_user and wanted:
        raise HTTPException(
            status_code=400,
            detail="A course user cannot get a role; they sign in with JSC to get a full account",
        )
    defined_names = wanted - set(BUILTIN_ROLES)
    defined = list((await db.execute(select(Role).where(Role.name.in_(defined_names)))).scalars().all())
    unknown = defined_names - {role.name for role in defined}
    if unknown:
        raise HTTPException(status_code=400, detail=f"Unknown role: {', '.join(sorted(unknown))}")

    previous = {role.name for role in await defined_roles_of(db, user.id)}
    previous |= {name for name, held in ((BUILTIN_ADMIN, user.is_admin), (BUILTIN_TEACHER, user.is_teacher)) if held}
    before = await access_of(db, user)
    if before.admin and BUILTIN_ADMIN not in wanted and not any(role.grants_admin for role in defined):
        await refuse_removing_last_admin(db, [user.id])
    if BUILTIN_TEACHER in wanted and not user.is_teacher:
        raise HTTPException(status_code=400, detail="A teacher role is given for a course: use Make Teacher")
    user.is_admin = BUILTIN_ADMIN in wanted
    user.is_teacher = BUILTIN_TEACHER in wanted
    await db.execute(delete(user_roles).where(user_roles.c.user_id == user.id))
    if defined:
        await db.execute(insert(user_roles), [{"user_id": user.id, "role_id": role.id} for role in defined])
    after, closed_courses = await apply_access_change(db, user, before)
    await _commit(db, "Failed to change roles")
    logger.info("admin=%s action=set_user_roles user_id=%s added=%s removed=%s was_admin=%s is_admin=%s "
                "was_teacher=%s is_teacher=%s courses_closed=%d",
                admin.id, user.id, ",".join(sorted(wanted - previous)), ",".join(sorted(previous - wanted)),
                before.admin, after.admin, before.teach, after.teach, len(closed_courses))
    if after.teach and not before.teach:
        course_mail.teacher_role_granted(user)
    return UserResponse.of(user, defined)
