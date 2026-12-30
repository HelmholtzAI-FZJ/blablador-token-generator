"""Which models the API gateway shows a user.

A defined role may restrict the models its holders see: only those
matching its patterns ("allow") or all but those ("deny"). A user holds a
role when it was given to them or when their email's domain, or a parent
of it, is one of the role's domains. A model is shown when every
restricting role the user holds permits it, so adding a role never widens
access. The gateway fetches the policy from GET /api/v1/gateway/model-access
and applies it to requests and to the model list.
"""
import re
from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Application, RateCategory, Role, RoleDomain, User, user_roles
from app.rate_categories import banned_domain_entries, internal_domains

ALL = "all"
ALLOW = "allow"
DENY = "deny"
MODES = (ALL, ALLOW, DENY)
POLICY_VERSION = 1
# Model names, which may hold spaces, plus the glob characters * and ?;
# no [] classes, so the gateway's matcher stays trivial.
PATTERN = re.compile(r"^[^\x00-\x1f\x7f\[\]]{1,128}$")


def normalize_pattern(value: str) -> str:
    pattern = value.strip().lower()
    if not PATTERN.fullmatch(pattern):
        raise ValueError(
            f"Not a model pattern: {value!r}. Use model names with * (any characters) and ? (one character)"
        )
    return pattern


def split_patterns(stored: str | None) -> list[str]:
    return [line for line in (stored or "").split("\n") if line]


def join_patterns(patterns: list[str]) -> str:
    return "\n".join(dict.fromkeys(patterns))


def _glob(pattern: str) -> re.Pattern:
    # fnmatch would read [...] as a class; patterns never hold one.
    return re.compile(".*".join(".".join(map(re.escape, part.split("?"))) for part in pattern.split("*")), re.S)


def permits(mode: str, patterns: list[str], model: str) -> bool:
    model = model.lower()
    matched = any(_glob(pattern).fullmatch(model) for pattern in patterns)
    if mode == ALLOW:
        return matched
    if mode == DENY:
        return not matched
    return True


async def gateway_rates(db: AsyncSession) -> dict:
    """Who the gateway throttles how: categories set by hand, by email and
    by application, and the domains (or regular expressions) that make users
    banned or internal. Everyone else is external. A category set by hand
    wins over the domains; an application's own category wins over its
    creators'."""
    users = (await db.execute(
        select(User.email, RateCategory.name).join(RateCategory, RateCategory.id == User.rate_category_id)
        .order_by(User.email)
    )).all()
    applications = (await db.execute(
        select(Application.id, RateCategory.name)
        .join(RateCategory, RateCategory.id == Application.rate_category_id)
        .order_by(Application.id)
    )).all()
    banned, patterns = await banned_domain_entries(db)
    return {
        "users": {email.strip().lower(): name for email, name in users if email and email.strip()},
        "applications": {application_id: name for application_id, name in applications},
        "banned_domains": sorted(banned),
        "banned_domain_patterns": sorted(patterns),
        "internal_domains": sorted(await internal_domains(db)),
    }


async def gateway_policy(db: AsyncSession) -> dict:
    """The restricting roles, the domains and the users holding them, and
    the rate categories (see gateway_rates).

    Roles that restrict nothing are left out: holding them changes nothing."""
    roles = (await db.execute(
        select(Role).where(Role.model_access != ALL).order_by(Role.name)
    )).scalars().all()
    by_id = {role.id: role.name for role in roles}
    policy = {
        "version": POLICY_VERSION,
        "roles": {role.name: {"mode": role.model_access, "models": split_patterns(role.model_patterns)}
                  for role in roles},
        "domains": {},
        "users": {},
        "rates": await gateway_rates(db),
    }
    if not by_id:
        return policy
    domains: dict[str, list[str]] = defaultdict(list)
    for role_id, domain in (await db.execute(
        select(RoleDomain.role_id, RoleDomain.domain).where(RoleDomain.role_id.in_(by_id))
        .order_by(RoleDomain.domain)
    )).all():
        domains[domain].append(by_id[role_id])
    users: dict[str, list[str]] = defaultdict(list)
    for role_id, email in (await db.execute(
        select(user_roles.c.role_id, User.email).join(User, User.id == user_roles.c.user_id)
        .where(user_roles.c.role_id.in_(by_id)).order_by(User.email)
    )).all():
        if email:
            users[email.strip().lower()].append(by_id[role_id])
    policy["domains"] = {domain: sorted(names) for domain, names in domains.items()}
    policy["users"] = {email: sorted(set(names)) for email, names in users.items()}
    return policy
