"""Teacher roles granted from a request end with their course.

Run by `python -m app.manage course-maintenance`, normally from the daily
course CronJob: a role whose teacher_until has passed is removed, as if an
administrator had removed it, and the teacher is mailed.

Teachers from before roles ended (no teacher_until) get the end their
latest course gives them, or courses.teacher_role_grace_days from now when
they have none, and are then treated like everyone else.
"""
from datetime import timedelta
import logging

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app import course_mail
from app.access import access_of, apply_access_change
from app.config import get_config
from app.courses import QUOTA_REJECTED
from app.models import Course, User
from app.timeutil import utcnow

logger = logging.getLogger("token_generator.audit")

BATCH_SIZE = 200


async def give_open_roles_an_end(db: AsyncSession) -> int:
    """Set teacher_until on teachers whose role has none; returns how many."""
    now = utcnow()
    grace = timedelta(days=get_config().courses.teacher_role_grace_days)
    users = (await db.execute(
        select(User.id).where(User.is_teacher.is_(True), User.teacher_until.is_(None))
    )).scalars().all()
    for user_id in users:
        last_end = await db.scalar(
            select(func.max(Course.ends_at))
            .where(Course.teacher_id == user_id, Course.quota_status != QUOTA_REJECTED)
        )
        until = last_end + grace if last_end is not None else now + grace
        await db.execute(
            update(User).where(User.id == user_id, User.teacher_until.is_(None)).values(teacher_until=until)
        )
        logger.info("action=teacher_role_end_set user_id=%s teacher_until=%s", user_id, until.isoformat())
    await db.commit()
    return len(users)


async def expire_teacher_roles(db: AsyncSession) -> int:
    """Remove ended teacher roles; returns how many were removed."""
    await give_open_roles_an_end(db)
    now = utcnow()
    expired = 0
    candidates = (await db.execute(
        select(User.id).where(User.is_teacher.is_(True), User.teacher_until.isnot(None),
                              User.teacher_until <= now)
        .order_by(User.teacher_until).limit(BATCH_SIZE)
    )).scalars().all()
    for user_id in candidates:
        user = (await db.execute(
            select(User).where(User.id == user_id).with_for_update(skip_locked=True)
            .execution_options(populate_existing=True)
        )).scalar_one_or_none()
        if user is None or not user.is_teacher or user.teacher_until is None or user.teacher_until > now:
            await db.rollback()
            continue
        before = await access_of(db, user)
        user.is_teacher = False
        after, closed = await apply_access_change(db, user, before)
        await db.commit()
        expired += 1
        logger.info("action=teacher_role_expired user_id=%s courses_closed=%d still_teaches=%s",
                    user.id, len(closed), after.teach)
        if not after.teach:
            course_mail.teacher_role_ended(user)
    return expired
