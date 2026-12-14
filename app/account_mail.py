"""Mail the administrators when an account is created (notifications.new_user_admin_mail).
A lookup or send failure is logged and never fails the sign-in or request."""
import logging

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin_mail import NEW_USER
from app.config import get_config
from app.mailer import send_mail_later
from app.memberships import admin_recipients
from app.models import User

logger = logging.getLogger("token_generator.audit")


def _enabled() -> bool:
    config = get_config()
    return config.smtp.enabled and config.notifications.new_user_admin_mail


async def new_user_created(db: AsyncSession, user: User, how: str) -> None:
    """Tell the administrators about a new account, after it is committed."""
    if not _enabled():
        return
    config = get_config()
    try:
        recipients = [r for r in await admin_recipients(db, NEW_USER) if r != (user.email or "").lower()]
        others = await db.scalar(select(func.count()).select_from(User).where(
            func.lower(User.email) == (user.email or "").lower(), User.id != user.id))
    except Exception:
        logger.error("action=new_user_mail_recipients_failed", exc_info=True)
        return
    if not recipients:
        return
    lines = [
        f"A new account was created ({how}).",
        "",
        f"Name:           {user.name}",
        f"Email:          {user.email} ({'verified' if user.email_verified else 'not verified'})",
        f"Administrator:  {'yes' if user.is_admin else 'no'}",
        f"Account ID:     {user.id}",
        "",
    ]
    if others:
        lines += [f"Note: {others} other account(s) already use this email address. "
                  "The same person may have signed in with a different identity.", ""]
    lines += [f"Review it in the admin panel, Users tab:\n{config.app.api_url.rstrip('/')}/admin/tokens", "",
              f"Kind regards,\n{config.app.name}", ""]
    send_mail_later(recipients, f"{config.app.name}: new user {user.email}", "\n".join(lines))
