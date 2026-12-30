"""Rate categories for the API gateway (Rates tab): the categories, the
internal and banned email domains, and the category set for a user."""
import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.admin import ADMIN_RATE_LIMIT, lock_admin_actor
from app.auth import get_current_admin
from app.config import get_config
from app.database import get_db
from app.models import Application, BannedDomain, InternalDomain, RateCategory, User
from app.paging import TOTAL_HEADER, count_rows
from app.rate_categories import (
    AUTOMATIC, CATEGORY_NAME_PATTERN, banned_domains, domain_rules, internal_domains, normalize_banned_entry,
    normalize_domain, rate_of,
)
from app.rate_limit import limiter, user_or_ip
from app.timeutil import isoformat_utc
from app.validation import DisplayText, ResourceId

logger = logging.getLogger("token_generator.audit")
router = APIRouter(prefix="/api/admin", tags=["admin"])


def _category_name(value: str) -> str:
    if not CATEGORY_NAME_PATTERN.fullmatch(value):
        raise ValueError("Category names are 1-32 lowercase letters, digits, '-' or '_', starting with a letter")
    return value


class CategoryResponse(BaseModel):
    id: str
    name: str
    description: str | None = None
    # internal, external and banned: given by email domain, cannot be renamed or deleted.
    automatic: bool
    # Users and applications it was set for by hand.
    user_count: int
    application_count: int = 0
    created_at: str | None = None


class CategoryRequest(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=32)
    description: Annotated[str, Field(max_length=255), DisplayText] | None = None

    @field_validator("name")
    @classmethod
    def check_name(cls, value: str | None) -> str | None:
        return None if value is None else _category_name(value)


class DomainsRequest(BaseModel):
    domains: list[Annotated[str, Field(max_length=260)]] = Field(..., max_length=10000)


class DomainsResponse(BaseModel):
    domains: list[str]


class SetRateRequest(BaseModel):
    # A category name, or None for automatic (by email domain).
    category: Annotated[str, Field(min_length=1, max_length=32)] | None = None


class UserRateResponse(BaseModel):
    id: str
    email: str
    name: str
    rate_category: str
    rate_automatic: bool


class ApplicationRateResponse(BaseModel):
    id: str
    name: str
    # None means its tokens follow their creator's category.
    rate_category: str | None = None


async def _commit(db: AsyncSession, failure: str) -> None:
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=409, detail="A category with this name already exists")
    except Exception:
        await db.rollback()
        raise HTTPException(status_code=500, detail=failure)


async def _counts(db: AsyncSession) -> dict[str, int]:
    rows = await db.execute(select(User.rate_category_id, func.count()).where(
        User.rate_category_id.isnot(None)).group_by(User.rate_category_id))
    return dict(rows.all())


async def _application_counts(db: AsyncSession) -> dict[str, int]:
    rows = await db.execute(select(Application.rate_category_id, func.count()).where(
        Application.rate_category_id.isnot(None)).group_by(Application.rate_category_id))
    return dict(rows.all())


def _response(category: RateCategory, count: int, application_count: int = 0) -> CategoryResponse:
    return CategoryResponse(id=category.id, name=category.name, description=category.description,
                            automatic=category.name in AUTOMATIC, user_count=count,
                            application_count=application_count,
                            created_at=isoformat_utc(category.created_at))


async def _locked_category(db: AsyncSession, category_id: str) -> RateCategory:
    category = (await db.execute(
        select(RateCategory).where(RateCategory.id == category_id).with_for_update()
        .execution_options(populate_existing=True)
    )).scalar_one_or_none()
    if category is None:
        raise HTTPException(status_code=404, detail="Category not found")
    return category


@router.get("/rate-categories", response_model=list[CategoryResponse])
@limiter.limit(ADMIN_RATE_LIMIT, key_func=user_or_ip)
async def list_categories(request: Request, admin: User = Depends(get_current_admin),
                          db: AsyncSession = Depends(get_db)):
    counts = await _counts(db)
    application_counts = await _application_counts(db)
    categories = (await db.execute(select(RateCategory).order_by(RateCategory.name))).scalars().all()
    return [_response(category, counts.get(category.id, 0), application_counts.get(category.id, 0))
            for category in categories]


@router.post("/rate-categories", response_model=CategoryResponse)
@limiter.limit(ADMIN_RATE_LIMIT, key_func=user_or_ip)
async def create_category(request: Request, body: CategoryRequest, admin: User = Depends(get_current_admin),
                          db: AsyncSession = Depends(get_db)):
    if body.name is None:
        raise HTTPException(status_code=422, detail="A category needs a name")
    admin = await lock_admin_actor(db, admin.id, request)
    limit = get_config().rate_categories.max_categories
    if await db.scalar(select(func.count()).select_from(RateCategory)) >= limit:
        raise HTTPException(status_code=400, detail=f"At most {limit} categories (rate_categories.max_categories)")
    category = RateCategory(name=body.name, description=body.description or None)
    db.add(category)
    await _commit(db, "Failed to create the category")
    logger.info("admin=%s action=create_rate_category category_id=%s name=%s", admin.id, category.id, category.name)
    return _response(category, 0)


@router.patch("/rate-categories/{category_id}", response_model=CategoryResponse)
@limiter.limit(ADMIN_RATE_LIMIT, key_func=user_or_ip)
async def update_category(request: Request, category_id: ResourceId, body: CategoryRequest,
                          admin: User = Depends(get_current_admin), db: AsyncSession = Depends(get_db)):
    admin = await lock_admin_actor(db, admin.id, request)
    category = await _locked_category(db, category_id)
    old_name = category.name
    if body.name is not None and body.name != category.name:
        if category.name in AUTOMATIC or body.name in AUTOMATIC:
            raise HTTPException(status_code=400, detail="internal, external and banned cannot be renamed")
        category.name = body.name
    if body.description is not None:
        category.description = body.description or None
    await _commit(db, "Failed to change the category")
    logger.info("admin=%s action=update_rate_category category_id=%s old_name=%s name=%s",
                admin.id, category.id, old_name, category.name)
    return _response(category, (await _counts(db)).get(category.id, 0),
                     (await _application_counts(db)).get(category.id, 0))


@router.delete("/rate-categories/{category_id}")
@limiter.limit(ADMIN_RATE_LIMIT, key_func=user_or_ip)
async def delete_category(request: Request, category_id: ResourceId, admin: User = Depends(get_current_admin),
                          db: AsyncSession = Depends(get_db)):
    admin = await lock_admin_actor(db, admin.id, request)
    category = await _locked_category(db, category_id)
    if category.name in AUTOMATIC:
        raise HTTPException(status_code=400, detail="internal, external and banned cannot be deleted")
    # Its users go back to automatic (by email domain), and its applications
    # follow their creators again.
    reset = await db.execute(update(User).where(User.rate_category_id == category.id).values(rate_category_id=None))
    reset_applications = await db.execute(
        update(Application).where(Application.rate_category_id == category.id).values(rate_category_id=None)
    )
    await db.delete(category)
    await _commit(db, "Failed to delete the category")
    logger.info("admin=%s action=delete_rate_category category_id=%s name=%s users_reset=%d applications_reset=%d",
                admin.id, category_id, category.name, reset.rowcount or 0,
                reset_applications.rowcount or 0)
    return {"deleted": True, "users_reset": reset.rowcount or 0,
            "applications_reset": reset_applications.rowcount or 0}


@router.get("/internal-domains", response_model=DomainsResponse)
@limiter.limit(ADMIN_RATE_LIMIT, key_func=user_or_ip)
async def list_domains(request: Request, admin: User = Depends(get_current_admin),
                       db: AsyncSession = Depends(get_db)):
    return DomainsResponse(domains=sorted(await internal_domains(db)))


@router.put("/internal-domains", response_model=DomainsResponse)
@limiter.limit(ADMIN_RATE_LIMIT, key_func=user_or_ip)
async def replace_domains(request: Request, body: DomainsRequest, admin: User = Depends(get_current_admin),
                          db: AsyncSession = Depends(get_db)):
    return await _replace_domains(request, body, admin, db, InternalDomain, "internal")


@router.get("/banned-domains", response_model=DomainsResponse)
@limiter.limit(ADMIN_RATE_LIMIT, key_func=user_or_ip)
async def list_banned_domains(request: Request, admin: User = Depends(get_current_admin),
                              db: AsyncSession = Depends(get_db)):
    return DomainsResponse(domains=sorted(await banned_domains(db)))


@router.put("/banned-domains", response_model=DomainsResponse)
@limiter.limit(ADMIN_RATE_LIMIT, key_func=user_or_ip)
async def replace_banned_domains(request: Request, body: DomainsRequest, admin: User = Depends(get_current_admin),
                                 db: AsyncSession = Depends(get_db)):
    return await _replace_domains(request, body, admin, db, BannedDomain, "banned")


async def _replace_domains(request: Request, body: DomainsRequest, admin: User, db: AsyncSession,
                           model: type[InternalDomain] | type[BannedDomain], kind: str) -> DomainsResponse:
    wanted: dict[str, bool] = {}
    try:
        for value in body.domains:
            if not value.strip():
                continue
            if kind == "banned":
                entry, is_pattern = normalize_banned_entry(value)
                wanted[entry] = is_pattern
            else:
                wanted[normalize_domain(value)] = False
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    setting = f"max_{kind}_domains"
    limit = getattr(get_config().rate_categories, setting)
    if len(wanted) > limit:
        raise HTTPException(status_code=400, detail=f"At most {limit} domains (rate_categories.{setting})")
    admin = await lock_admin_actor(db, admin.id, request)
    if kind == "banned":
        current = {domain: is_pattern for domain, is_pattern in
                   (await db.execute(select(model.domain, model.is_pattern))).all()}
    else:
        current = {domain: False for domain in (await db.execute(select(model.domain))).scalars().all()}
    changed = {domain for domain in set(current) & set(wanted) if current[domain] != wanted[domain]}
    removed = (set(current) - set(wanted)) | changed
    added = (set(wanted) - set(current)) | changed
    if removed:
        await db.execute(delete(model).where(model.domain.in_(removed)))
    if kind == "banned":
        db.add_all(model(domain=domain, is_pattern=wanted[domain]) for domain in sorted(added))
    else:
        db.add_all(model(domain=domain) for domain in sorted(added))
    await _commit(db, f"Failed to save the {kind} domains")
    logger.info("admin=%s action=set_%s_domains added=%s removed=%s",
                admin.id, kind, ",".join(sorted(added)), ",".join(sorted(removed)))
    return DomainsResponse(domains=sorted(wanted))


@router.get("/rate-overrides", response_model=list[UserRateResponse])
@limiter.limit(ADMIN_RATE_LIMIT, key_func=user_or_ip)
async def list_overrides(request: Request, response: Response, admin: User = Depends(get_current_admin),
                         db: AsyncSession = Depends(get_db)):
    """Users whose category was set by hand."""
    query = select(User, RateCategory.name).join(RateCategory, RateCategory.id == User.rate_category_id)
    rows = await db.execute(query.order_by(RateCategory.name, User.email).limit(1000))
    response.headers[TOTAL_HEADER] = str(await count_rows(db, query))
    return [UserRateResponse(id=user.id, email=user.email, name=user.name, rate_category=name,
                             rate_automatic=False) for user, name in rows.all()]


@router.put("/users/{user_id}/rate-category", response_model=UserRateResponse)
@limiter.limit(ADMIN_RATE_LIMIT, key_func=user_or_ip)
async def set_user_category(request: Request, user_id: ResourceId, body: SetRateRequest,
                            admin: User = Depends(get_current_admin), db: AsyncSession = Depends(get_db)):
    admin = await lock_admin_actor(db, admin.id, request)
    user = (await db.execute(
        select(User).where(User.id == user_id).with_for_update().execution_options(populate_existing=True)
    )).scalar_one_or_none()
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    category = None
    if body.category is not None:
        category = (await db.execute(select(RateCategory).where(RateCategory.name == body.category))).scalar_one_or_none()
        if category is None:
            raise HTTPException(status_code=400, detail=f"Unknown category: {body.category}")
    user.rate_category_id = category.id if category else None
    await _commit(db, "Failed to set the category")
    rate = rate_of(user, await domain_rules(db), category.name if category else None)
    logger.info("admin=%s action=set_rate_category user_id=%s category=%s",
                admin.id, user.id, category.name if category else "automatic")
    return UserRateResponse(id=user.id, email=user.email, name=user.name,
                            rate_category=rate.category, rate_automatic=rate.automatic)


@router.put("/applications/{application_id}/rate-category", response_model=ApplicationRateResponse)
@limiter.limit(ADMIN_RATE_LIMIT, key_func=user_or_ip)
async def set_application_category(request: Request, application_id: ResourceId, body: SetRateRequest,
                                   admin: User = Depends(get_current_admin), db: AsyncSession = Depends(get_db)):
    """Set the category for an application's tokens, or null to make them
    follow their creator's category again."""
    admin = await lock_admin_actor(db, admin.id, request)
    application = (await db.execute(
        select(Application).where(Application.id == application_id).with_for_update()
        .execution_options(populate_existing=True)
    )).scalar_one_or_none()
    if application is None:
        raise HTTPException(status_code=404, detail="Application not found")
    category = None
    if body.category is not None:
        category = (await db.execute(
            select(RateCategory).where(RateCategory.name == body.category)
        )).scalar_one_or_none()
        if category is None:
            raise HTTPException(status_code=400, detail=f"Unknown category: {body.category}")
    application.rate_category_id = category.id if category else None
    await _commit(db, "Failed to set the application's category")
    logger.info("admin=%s action=set_application_rate_category application_id=%s category=%s",
                admin.id, application.id, category.name if category else "automatic")
    return ApplicationRateResponse(id=application.id, name=application.name,
                                   rate_category=category.name if category else None)
