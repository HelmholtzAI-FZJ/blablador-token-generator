"""Which rate category the API gateway applies to a user.

An administrator may set one per user; otherwise the user is internal when
their email's domain is an internal domain, and external everywhere else.
The two automatic categories always exist: they cannot be renamed or deleted.
"""
import re
from collections.abc import Iterable
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import InternalDomain, RateCategory, User

INTERNAL = "internal"
EXTERNAL = "external"
AUTOMATIC = (EXTERNAL, INTERNAL)
CATEGORY_NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
DOMAIN_PATTERN = re.compile(r"^(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")


@dataclass(frozen=True)
class RateInfo:
    category: str
    # True when it follows from the email domain, False when set by hand.
    automatic: bool


def email_domain(email: str | None) -> str:
    return (email or "").strip().lower().rpartition("@")[2]


def normalize_domain(value: str) -> str:
    domain = value.strip().lower().removeprefix("@").rstrip(".")
    if not DOMAIN_PATTERN.fullmatch(domain):
        raise ValueError(f"Not a domain name: {value!r}")
    return domain


async def internal_domains(db: AsyncSession) -> set[str]:
    return set((await db.execute(select(InternalDomain.domain))).scalars().all())


def rate_of(user: User, domains: Iterable[str], set_name: str | None) -> RateInfo:
    """set_name is the name of the category set for the user, if any."""
    if set_name:
        return RateInfo(set_name, False)
    return RateInfo(INTERNAL if email_domain(user.email) in set(domains) else EXTERNAL, True)


async def rate_for(db: AsyncSession, user: User | None) -> RateInfo | None:
    """One user's category, with two small lookups."""
    if user is None:
        return None
    if user.rate_category_id:
        name = await db.scalar(select(RateCategory.name).where(RateCategory.id == user.rate_category_id))
        if name:
            return RateInfo(name, False)
    domain = email_domain(user.email)
    internal = bool(domain) and await db.scalar(
        select(InternalDomain.domain).where(InternalDomain.domain == domain)) is not None
    return RateInfo(INTERNAL if internal else EXTERNAL, True)
