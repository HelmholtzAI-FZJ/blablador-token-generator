"""Which rate category the API gateway applies to a user.

An administrator may set one per user; otherwise the user is banned when
their email's domain is a banned domain or below one, or matches a banned
domain's regular expression, internal when it is an internal domain, and
external everywhere else. The automatic categories always exist: they
cannot be renamed or deleted.
"""
import re
from dataclasses import dataclass
from functools import lru_cache

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Application, BannedDomain, InternalDomain, RateCategory, Token, User

INTERNAL = "internal"
EXTERNAL = "external"
BANNED = "banned"
AUTOMATIC = (EXTERNAL, INTERNAL, BANNED)
CATEGORY_NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
DOMAIN_PATTERN = re.compile(r"^(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
MAX_BANNED_ENTRY_LENGTH = 253
REGEX_METACHARACTERS = frozenset("^$*+?()[]{}|\\")


@dataclass(frozen=True)
class RateInfo:
    category: str
    # True when it follows from the email domain, False when set by hand.
    automatic: bool


@dataclass(frozen=True)
class TokenRate:
    """The category a token is throttled at, and the reported user's own."""
    effective: RateInfo | None
    user: RateInfo | None


def email_domain(email: str | None) -> str:
    return (email or "").strip().lower().rpartition("@")[2]


def normalize_domain(value: str) -> str:
    domain = value.strip().lower().removeprefix("@").rstrip(".")
    if not DOMAIN_PATTERN.fullmatch(domain):
        raise ValueError(f"Not a domain name: {value!r}")
    return domain


@lru_cache(maxsize=1024)
def _compile_pattern(pattern: str) -> re.Pattern:
    return re.compile(pattern, re.IGNORECASE)


def normalize_banned_entry(value: str) -> tuple[str, bool]:
    """The stored form of a banned-domain entry, and whether it is a regex."""
    entry = value.strip()
    try:
        return normalize_domain(entry), False
    except ValueError:
        pass
    if len(entry) > MAX_BANNED_ENTRY_LENGTH or not any(
        character in REGEX_METACHARACTERS for character in entry
    ):
        raise ValueError(f"Not a domain name or regular expression: {value!r}")
    try:
        _compile_pattern(entry)
    except re.error as exc:
        raise ValueError(f"Invalid regular expression {value!r}: {exc}") from exc
    return entry, True


def with_parents(domain: str) -> list[str]:
    """a.b.c -> a.b.c, b.c, c"""
    labels = domain.split(".")
    return [".".join(labels[index:]) for index in range(len(labels))]


async def internal_domains(db: AsyncSession) -> set[str]:
    return set((await db.execute(select(InternalDomain.domain))).scalars().all())


async def banned_domains(db: AsyncSession) -> set[str]:
    return set((await db.execute(select(BannedDomain.domain))).scalars().all())


async def banned_domain_entries(db: AsyncSession) -> tuple[set[str], set[str]]:
    """The banned literal domains and regex patterns, kept apart."""
    rows = (await db.execute(select(BannedDomain.domain, BannedDomain.is_pattern))).all()
    domains = {domain for domain, is_pattern in rows if not is_pattern}
    patterns = {domain for domain, is_pattern in rows if is_pattern}
    return domains, patterns


@dataclass(frozen=True)
class DomainRules:
    internal: set[str]
    banned: set[str]
    banned_patterns: tuple[re.Pattern, ...] = ()

    def category_of(self, email: str | None) -> str:
        domain = email_domain(email)
        if not self.banned.isdisjoint(with_parents(domain)) or any(
            pattern.fullmatch(domain) for pattern in self.banned_patterns
        ):
            return BANNED
        return INTERNAL if domain in self.internal else EXTERNAL


def _rules(internal: set[str], banned: set[str], patterns: set[str]) -> DomainRules:
    return DomainRules(internal, banned, tuple(_compile_pattern(pattern) for pattern in sorted(patterns)))


async def domain_rules(db: AsyncSession) -> DomainRules:
    banned, patterns = await banned_domain_entries(db)
    return _rules(await internal_domains(db), banned, patterns)


def rate_of(user: User, rules: DomainRules, set_name: str | None) -> RateInfo:
    """set_name is the name of the category set for the user, if any."""
    if set_name:
        return RateInfo(set_name, False)
    return RateInfo(rules.category_of(user.email), True)


async def rate_for(db: AsyncSession, user: User | None) -> RateInfo | None:
    """One user's category, looking up only the domains that concern them."""
    if user is None:
        return None
    if user.rate_category_id:
        name = await db.scalar(select(RateCategory.name).where(RateCategory.id == user.rate_category_id))
        if name:
            return RateInfo(name, False)
    domain = email_domain(user.email)
    internal = await db.execute(select(InternalDomain.domain).where(InternalDomain.domain == domain))
    banned = await db.execute(select(BannedDomain.domain).where(
        BannedDomain.is_pattern.is_(False), BannedDomain.domain.in_(with_parents(domain))))
    patterns = await db.execute(select(BannedDomain.domain).where(BannedDomain.is_pattern.is_(True)))
    rules = _rules(set(internal.scalars()), set(banned.scalars()), set(patterns.scalars()))
    return rate_of(user, rules, None)


async def application_rate_for(db: AsyncSession, application_id: str) -> RateInfo | None:
    """The category set by hand for an application, if any."""
    name = await db.scalar(
        select(RateCategory.name)
        .join(Application, Application.rate_category_id == RateCategory.id)
        .where(Application.id == application_id)
    )
    return RateInfo(name, False) if name else None


async def rate_for_token(db: AsyncSession, token: Token) -> TokenRate:
    """An application's own category wins over its reported user's."""
    user_rate = await rate_for(db, token.reported_user)
    if token.application_id is None:
        return TokenRate(user_rate, user_rate)
    application_rate = await application_rate_for(db, token.application_id)
    return TokenRate(application_rate or user_rate, user_rate)
