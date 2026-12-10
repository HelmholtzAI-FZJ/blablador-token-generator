"""What follows when a user's permissions change, from a built-in flag or a
defined role: sessions end when administration is granted or removed,
courses close when teaching is removed, and the service never loses its
last administrator."""
from collections.abc import Collection

from fastapi import HTTPException
from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import invalidate_sessions
from app.config import get_config
from app.courses import TEACHER_ROLE_REMOVED, approve_requested_course, close_courses_of, requested_course
from app.models import Role, User, user_roles
from app.roles import Access, access_from, admin_condition, is_administrator
from app.tombstones import is_user_deleted

MAX_ADMIN_CANDIDATES = 100


def can_sign_in(user: User) -> bool:
    """Whether the account has a sign-in method this deployment offers."""
    config = get_config()
    if user.unity_id is not None:
        return bool(config.oauth.client_id)
    return config.local.enabled and user.password_hash is not None


def _can_sign_in_condition():
    config = get_config()
    methods = []
    if config.oauth.client_id:
        methods.append(User.unity_id.isnot(None))
    if config.local.enabled:
        methods.append(and_(User.unity_id.is_(None), User.password_hash.isnot(None)))
    return or_(*methods) if methods else False


async def admin_remains(db: AsyncSession, excluding: Collection[str] = ()) -> bool:
    """Whether someone (other than excluding) can sign in and administer.
    Call under the admin membership lock."""
    query = select(User).where(admin_condition(), _can_sign_in_condition())
    if excluding:
        query = query.where(User.id.not_in(list(excluding)))
    result = await db.execute(query.order_by(User.id).limit(MAX_ADMIN_CANDIDATES + 1))
    candidates = result.scalars().all()
    for candidate in candidates[:MAX_ADMIN_CANDIDATES]:
        if not await is_user_deleted(db, candidate):
            return True
    if len(candidates) > MAX_ADMIN_CANDIDATES:
        raise HTTPException(
            status_code=503,
            detail="Review disabled administrator accounts before changing administrator access",
        )
    return False


async def is_last_admin(db: AsyncSession, user_id: str) -> bool:
    """Whether removing this administrator would leave nobody able to sign
    in and administer. Call under the admin membership lock."""
    target = (await db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
    if (target is None or not await is_administrator(db, target) or not can_sign_in(target)
            or await is_user_deleted(db, target)):
        return False
    return not await admin_remains(db, excluding=[user_id])


async def access_of(db: AsyncSession, user: User) -> Access:
    result = await db.execute(
        select(Role).join(user_roles, user_roles.c.role_id == Role.id).where(user_roles.c.user_id == user.id)
    )
    return access_from(user, result.scalars().all())


async def apply_access_change(db: AsyncSession, user: User, before: Access) -> tuple[Access, list[str]]:
    """Act on a change made to the user's flags or roles (not yet
    committed). Returns the new access and the ids of closed courses."""
    await db.flush()
    after = await access_of(db, user)
    if after.admin != before.admin:
        await invalidate_sessions(user, db)
    closed = []
    if before.teach and not after.teach:
        closed = await close_courses_of(db, user, TEACHER_ROLE_REMOVED)
    if after.teach and user.teacher_requested_at is not None:
        # Granted some other way than approving the request: its course
        # is approved too, and the role does not end with it.
        course = await requested_course(db, user.id)
        if course is not None:
            approve_requested_course(course, None)
        user.teacher_requested_at = None
    if not user.is_teacher:
        user.teacher_until = None
    return after, closed


async def admin_from_other_roles(db: AsyncSession, user_id: str, role_ids: Collection[str]) -> bool:
    """Whether a defined role other than role_ids lets the user administer."""
    query = select(user_roles.c.role_id).join(Role, Role.id == user_roles.c.role_id).where(
        user_roles.c.user_id == user_id, Role.grants_admin.is_(True),
    )
    if role_ids:
        query = query.where(Role.id.not_in(list(role_ids)))
    return (await db.execute(query.limit(1))).first() is not None


async def refuse_removing_last_admin(db: AsyncSession, losing: Collection[str]) -> None:
    """Refuse, before changing anything, to take administration from these
    users when nobody else could sign in and administer."""
    if losing and await admin_remains(db) and not await admin_remains(db, excluding=losing):
        raise HTTPException(status_code=400, detail="This change would leave no administrator")
