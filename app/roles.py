"""Who may administer and who may teach.

The built-in roles are the users' is_admin and is_teacher flags; roles an
administrator defines may grant the same permissions. The pure helpers here
answer for a user and the roles already loaded, so every caller (the API
responses, token validation and the access checks) applies one rule.
"""
import re
from collections.abc import Collection
from dataclasses import dataclass

from sqlalchemy import exists, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Role, User, user_roles

BUILTIN_ADMIN = "admin"
BUILTIN_TEACHER = "teacher"
BUILTIN_ROLES = (BUILTIN_ADMIN, BUILTIN_TEACHER)
ROLE_NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")


@dataclass(frozen=True)
class Access:
    admin: bool
    teach: bool


def _builtin_names(user: User) -> list[str]:
    return [name for name, held in ((BUILTIN_ADMIN, user.is_admin), (BUILTIN_TEACHER, user.is_teacher)) if held]


def access_from(user: User, roles: Collection[Role]) -> Access:
    """The permissions a user has, from their flags and the given defined roles."""
    return Access(
        admin=bool(user.is_admin) or any(role.grants_admin for role in roles),
        teach=not user.is_course_user and (
            bool(user.is_teacher) or any(role.grants_teaching for role in roles)),
    )


def roles_of(user: User, roles: Collection[Role]) -> list[str]:
    """Every role the user holds: built-in ones first, then defined ones by name."""
    return _builtin_names(user) + sorted(role.name for role in roles)


def _holds_role_granting(flag):
    return User.id.in_(
        select(user_roles.c.user_id).join(Role, Role.id == user_roles.c.role_id).where(flag.is_(True))
    )


def admin_condition():
    """SQL: the user may administer."""
    return or_(User.is_admin.is_(True), _holds_role_granting(Role.grants_admin))


async def _granted_by_role(db: AsyncSession, user_id: str, flag) -> bool:
    query = select(exists().where(
        user_roles.c.user_id == user_id, user_roles.c.role_id == Role.id, flag.is_(True),
    ))
    return bool(await db.scalar(query))


async def is_administrator(db: AsyncSession, user: User) -> bool:
    if user.is_admin:
        return True
    return await _granted_by_role(db, user.id, Role.grants_admin)


async def can_teach(db: AsyncSession, user: User) -> bool:
    if user.is_course_user:
        return False
    if user.is_teacher:
        return True
    return await _granted_by_role(db, user.id, Role.grants_teaching)


async def teaches_through_role(db: AsyncSession, user_id: str) -> bool:
    """Whether a defined role lets the user teach, whatever the built-in flag."""
    return await _granted_by_role(db, user_id, Role.grants_teaching)


async def role_names(db: AsyncSession, user: User) -> list[str]:
    """Every role the user holds: built-in ones first, then defined ones by name."""
    result = await db.execute(
        select(Role.name).join(user_roles, user_roles.c.role_id == Role.id)
        .where(user_roles.c.user_id == user.id).order_by(Role.name)
    )
    return _builtin_names(user) + list(result.scalars().all())
