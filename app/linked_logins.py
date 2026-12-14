"""Further identity-provider logins of one account (see LinkedLogin).

A login is linked only from inside the account: the signed-in holder starts
the link, then completes a fresh sign-in with the other identity, which
proves they control both. An email address never links logins.
"""
import logging

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import _OAuthUserInfo
from app.config import get_config
from app.database import lock_user_for_update
from app.models import LinkedLogin, User
from app.tombstones import is_subject_deleted

_audit = logging.getLogger("token_generator.account")


async def linked_logins_of(db: AsyncSession, user: User) -> list[LinkedLogin]:
    result = await db.execute(
        select(LinkedLogin).where(LinkedLogin.user_id == user.id).order_by(LinkedLogin.created_at)
    )
    return list(result.scalars())


async def link_login(db: AsyncSession, user: User, userinfo: dict) -> bool:
    """Link the identity of a completed sign-in to the account.

    Returns False when it already signs in to this account.
    """
    try:
        profile = _OAuthUserInfo.model_validate(userinfo)
    except ValidationError:
        raise HTTPException(status_code=503, detail="Authentication provider temporarily unavailable") from None
    subject = profile.sub
    user_id, own_subject = user.id, user.unity_id
    if subject == own_subject:
        return False
    locked = await lock_user_for_update(db, user_id)
    if locked is None:
        raise HTTPException(status_code=401, detail="Account unavailable")
    owner = await db.scalar(select(LinkedLogin.user_id).where(LinkedLogin.subject == subject))
    if owner == user_id:
        return False
    if owner is not None or await db.scalar(select(User.id).where(User.unity_id == subject)):
        raise HTTPException(
            status_code=409,
            detail="That login already belongs to another account. To link it here, "
                   "ask an administrator to delete that account and lift its deletion first.",
        )
    if await is_subject_deleted(db, subject):
        raise HTTPException(status_code=403, detail="That login belongs to a deleted account and cannot be linked.")
    count = await db.scalar(select(func.count()).select_from(LinkedLogin).where(LinkedLogin.user_id == user_id))
    if count >= get_config().oauth.max_linked_logins:
        raise HTTPException(status_code=409, detail="This account has as many linked logins as allowed.")
    db.add(LinkedLogin(user_id=user_id, subject=subject, email=profile.email[:255]))
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=409, detail="That login was linked at the same time; please retry.") from None
    _audit.info("user=%s action=login_linked", user_id)
    return True


async def unlink_login(db: AsyncSession, user: User, login_id: str) -> User:
    """Remove a linked login and end the account's sessions, including any
    opened with it. Returns the locked account."""
    locked = await lock_user_for_update(db, user.id)
    if locked is None:
        raise HTTPException(status_code=401, detail="Account unavailable")
    login = await db.scalar(
        select(LinkedLogin).where(LinkedLogin.id == login_id, LinkedLogin.user_id == locked.id)
    )
    if login is None:
        raise HTTPException(status_code=404, detail="Linked login not found")
    await db.delete(login)
    locked.session_epoch += 1
    await db.commit()
    await db.refresh(locked)
    _audit.info("user=%s action=login_unlinked", locked.id)
    return locked
