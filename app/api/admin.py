import logging
from typing import Annotated, Literal
from fastapi import APIRouter, Depends, HTTPException, Request, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.orm import joinedload, selectinload
from pydantic import BaseModel, Field, StrictBool, field_validator, model_validator
from app.database import get_db, lock_user_for_update
from app.models import AdminMailOptOut, Application, ApplicationMember, Course, CourseInvitation, ROLE_OWNER, Role, User, Token, user_roles
from app.rate_categories import domain_rules, rate_of
from app.roles import access_from, is_administrator, roles_of
from app.config import get_config
from app.tombstones import (
    email_reference, identity_reference, lift_deletions_for_email, lift_deletions_for_subject,
    lift_oauth_deletions_for_email, record_deletion, record_linked_deletions,
)
from app.auth import (
    get_current_admin, get_current_user, hash_password_async, invalidate_sessions, normalize_email,
    validate_password_strength,
)
from app import account_mail, admin_mail, course_mail
from app.api.applications import delete_application_and_tokens
from app.api.courses import CourseDetails, course_window
from app.courses import (
    QUOTA_PENDING, QUOTA_REJECTED, QUOTA_TEACHER_REQUEST, apply_quota,
    check_quota_limits, deny_requested_course, quota_approved, requested_course, teacher_role_end,
    SUSPENDED_BY_ADMIN, TEACHER_DELETED, close_course, close_courses_of, delete_course,
    is_active,
)
from app.access import (
    access_of, admin_from_other_roles, apply_access_change, is_last_admin, refuse_removing_last_admin,
)
from app.memberships import notify_orphaned, orphan_applications_left_by, orphaned_query
from app.paging import TOTAL_HEADER, count_rows
from app.rate_limit import limiter, RATE_LIMITS, user_or_ip
from app.cookies import SESSION_COOKIE
from app.timeutil import isoformat_utc, utcnow
from app.validation import DisplayText, ResourceId, validated_email

logger = logging.getLogger("token_generator.audit")
router = APIRouter(prefix="/api/admin", tags=["admin"])

ADMIN_RATE_LIMIT = RATE_LIMITS.admin
MAX_PAGE_SIZE = 100
MAX_PAGE = 1_000_000


async def lock_admin_actor(db: AsyncSession, admin_id: str, request: Request) -> User:
    admin = await lock_user_for_update(db, admin_id, admin_membership=True)
    if request.cookies.get(SESSION_COOKIE):
        await get_current_user(request, db)
    if admin is None or not await is_administrator(db, admin):
        raise HTTPException(status_code=403, detail="Admin privileges required")
    return admin


class AdminTokenResponse(BaseModel):
    """user_* name the owner, or an application token's creator (None
    once their account is deleted)."""
    id: str
    name: str
    description: str | None = None
    user_id: str | None = None
    user_email: str | None = None
    user_name: str | None = None
    application_id: str | None = None
    application_name: str | None = None
    created_at: str
    expires_at: str | None = None
    last_used_at: str | None = None
    revoked: bool = False


class TeacherRequestCourse(BaseModel):
    """The course a teacher-role request is for."""
    id: str
    name: str
    description: str | None = None
    url: str | None = None
    starts_at: str
    ends_at: str
    max_seats: int
    requested_student_limit: int | None = None
    requested_course_limit: int | None = None
    # When the role would end if approved now.
    role_ends_at: str

    @classmethod
    def of(cls, course: Course) -> "TeacherRequestCourse":
        return cls(
            id=course.id, name=course.name, description=course.description, url=course.url,
            starts_at=isoformat_utc(course.starts_at),
            ends_at=isoformat_utc(course.ends_at), max_seats=course.max_seats,
            requested_student_limit=course.requested_student_limit,
            requested_course_limit=course.requested_course_limit,
            role_ends_at=isoformat_utc(teacher_role_end(course)),
        )


class UserResponse(BaseModel):
    id: str
    email: str
    name: str
    is_admin: bool
    is_teacher: bool = False
    # Created by using a mailed course invitation; cannot sign in.
    is_course_user: bool = False
    teacher_requested_at: str | None = None
    teacher_request_course: TeacherRequestCourse | None = None
    # When the teacher role granted from a request ends.
    teacher_until: str | None = None
    created_at: str
    unity_id: str | None = None
    has_password: bool = False
    # Every role held, built-in ones (admin, teacher) first.
    roles: list[str] = []
    # Permissions from the built-in flags or any defined role.
    can_administer: bool = False
    can_teach: bool = False
    # The API gateway's rate category, and whether it follows from the email
    # domain (internal or external) rather than being set by hand. Filled
    # in by the user listing.
    rate_category: str | None = None
    rate_automatic: bool | None = None

    @classmethod
    def of(cls, user: User, defined: list[Role], requested: Course | None = None) -> "UserResponse":
        access = access_from(user, defined)
        return cls(
            teacher_until=isoformat_utc(user.teacher_until),
            teacher_request_course=TeacherRequestCourse.of(requested) if requested else None,
            id=user.id, email=user.email, name=user.name, is_admin=user.is_admin,
            is_teacher=bool(user.is_teacher), is_course_user=bool(user.is_course_user),
            roles=roles_of(user, defined),
            can_administer=access.admin, can_teach=access.teach,
            teacher_requested_at=isoformat_utc(user.teacher_requested_at),
            created_at=isoformat_utc(user.created_at),
            unity_id=user.unity_id, has_password=user.password_hash is not None,
        )


class CreateUserRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=255)
    name: Annotated[str, Field(min_length=1, max_length=255), DisplayText]
    password: str = Field(..., min_length=8, max_length=128)
    is_admin: StrictBool = False

    @field_validator("email")
    @classmethod
    def validate_local_email(cls, value: str) -> str:
        return validated_email(value)


class UpdateUserRequest(BaseModel):
    name: Annotated[str, Field(min_length=1, max_length=255), DisplayText] | None = None
    password: str | None = Field(None, min_length=8, max_length=128)
    is_admin: StrictBool | None = None
    is_teacher: StrictBool | None = None
    # False declines an open teacher-role request.
    teacher_requested: Literal[False] | None = None


class RestoreOAuthRequest(BaseModel):
    """Exactly one: the email the account had when deleted, or its subject."""
    email: str | None = Field(None, min_length=3, max_length=255)
    # Provider subjects are printable ASCII (see the OAuth profile check).
    subject: str | None = Field(None, min_length=1, max_length=255, pattern=r"^[\x21-\x7e]+$")

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str | None) -> str | None:
        return None if value is None else validated_email(value)

    @model_validator(mode="after")
    def one_identifier(self) -> "RestoreOAuthRequest":
        if (self.email is None) == (self.subject is None):
            raise ValueError("Give either email or subject")
        return self


@router.get("/tokens", response_model=list[AdminTokenResponse])
@limiter.limit(ADMIN_RATE_LIMIT, key_func=user_or_ip)
async def list_all_tokens(
    request: Request,
    response: Response,
    page: int = Query(1, ge=1, le=MAX_PAGE),
    page_size: int = Query(20, ge=1, le=MAX_PAGE_SIZE),
    admin: User = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    offset = (page - 1) * page_size
    result = await db.execute(
        select(Token)
        .options(joinedload(Token.user), joinedload(Token.application), joinedload(Token.created_by))
        .order_by(Token.created_at.desc(), Token.id)
        .offset(offset)
        .limit(page_size)
    )
    tokens = result.scalars().all()
    response.headers[TOTAL_HEADER] = str(await count_rows(db, select(Token)))
    logger.info("admin=%s action=list_tokens page=%d", admin.id, page)

    return [
        AdminTokenResponse(
            id=t.id,
            name=t.name,
            description=t.description,
            user_id=t.reported_user.id if t.reported_user else None,
            user_email=t.reported_user.email if t.reported_user else None,
            user_name=t.reported_user.name if t.reported_user else None,
            application_id=t.application_id,
            application_name=t.application.name if t.application else None,
            created_at=isoformat_utc(t.created_at),
            expires_at=isoformat_utc(t.expires_at),
            last_used_at=isoformat_utc(t.last_used_at),
            revoked=t.revoked_at is not None,
        )
        for t in tokens
    ]


@router.delete("/tokens/revoked")
@limiter.limit(ADMIN_RATE_LIMIT, key_func=user_or_ip)
async def delete_revoked_tokens(
    request: Request,
    admin: User = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    admin = await lock_admin_actor(db, admin.id, request)
    try:
        result = await db.execute(delete(Token).where(Token.revoked_at.isnot(None)))
        count = result.rowcount
        await db.commit()
    except Exception:
        await db.rollback()
        raise HTTPException(status_code=500, detail="Failed to delete revoked tokens")
    logger.info(
        "admin=%s action=delete_revoked_tokens count=%d",
        admin.id,
        count,
    )
    return {"message": f"Deleted {count} revoked tokens"}


@router.delete("/tokens/{token_id}")
@limiter.limit(ADMIN_RATE_LIMIT, key_func=user_or_ip)
async def revoke_token_admin(
    request: Request,
    token_id: ResourceId,
    admin: User = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    admin = await lock_admin_actor(db, admin.id, request)
    result = await db.execute(select(Token).where(Token.id == token_id))
    token = result.scalar_one_or_none()

    if not token:
        raise HTTPException(status_code=404, detail="Token not found")

    if token.revoked_at is None:
        token.revoked_at = utcnow()
    try:
        await db.commit()
    except Exception:
        await db.rollback()
        raise HTTPException(status_code=500, detail="Failed to revoke token")
    logger.info(
        "admin=%s action=revoke_token token_id=%s user_id=%s",
        admin.id,
        token.id,
        token.user_id,
    )
    return {"message": "Token revoked successfully"}


@router.delete("/tokens/{token_id}/permanent")
@limiter.limit(ADMIN_RATE_LIMIT, key_func=user_or_ip)
async def delete_token_admin(
    request: Request,
    token_id: ResourceId,
    admin: User = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    admin = await lock_admin_actor(db, admin.id, request)
    result = await db.execute(select(Token).where(Token.id == token_id))
    token = result.scalar_one_or_none()

    if not token:
        raise HTTPException(status_code=404, detail="Token not found")

    last_used_at = token.last_used_at
    await db.delete(token)
    try:
        await db.commit()
    except Exception:
        await db.rollback()
        raise HTTPException(status_code=500, detail="Failed to delete token")
    logger.info(
        "admin=%s action=delete_token token_id=%s user_id=%s last_used_at=%s",
        admin.id,
        token.id,
        token.user_id,
        isoformat_utc(last_used_at) or "never",
    )
    return {"message": "Token deleted successfully"}


@router.get("/users", response_model=list[UserResponse])
@limiter.limit(ADMIN_RATE_LIMIT, key_func=user_or_ip)
async def list_users(
    request: Request,
    response: Response,
    page: Annotated[int, Query(ge=1, le=MAX_PAGE)] = 1,
    page_size: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = 20,
    q: Annotated[str | None, Query(max_length=255)] = None,
    admin: User = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    """Accounts with a pending teacher request first, then newest first; q matches part of the email, name or OAuth
    subject, ignoring case."""
    offset = (page - 1) * page_size
    query = select(User)
    search = (q or "").strip().lower()
    if search:
        query = query.where(or_(
            func.lower(User.email).contains(search, autoescape=True),
            func.lower(User.name).contains(search, autoescape=True),
            func.lower(User.unity_id).contains(search, autoescape=True),
        ))
    result = await db.execute(
        query
        .options(selectinload(User.roles), selectinload(User.rate_category))
        .order_by(User.teacher_requested_at.is_(None), User.created_at.desc(), User.id.desc())
        .offset(offset)
        .limit(page_size + 1)
    )
    users = result.scalars().all()
    response.headers["X-Has-More"] = "true" if len(users) > page_size else "false"
    response.headers[TOTAL_HEADER] = str(await count_rows(db, query))
    users = users[:page_size]
    logger.info("admin=%s action=list_users page=%d searched=%s", admin.id, page, bool(search))

    requested = await requested_courses_of(db, [u.id for u in users if u.teacher_requested_at is not None])
    rules = await domain_rules(db)
    listed = []
    for u in users:
        entry = UserResponse.of(u, u.roles, requested.get(u.id))
        rate = rate_of(u, rules, u.rate_category.name if u.rate_category else None)
        entry.rate_category, entry.rate_automatic = rate.category, rate.automatic
        listed.append(entry)
    return listed


async def requested_courses_of(db: AsyncSession, user_ids: list[str]) -> dict[str, Course]:
    """The open teacher-request course of each user."""
    if not user_ids:
        return {}
    courses = (await db.execute(
        select(Course).where(
            Course.teacher_id.in_(user_ids), Course.quota_status == QUOTA_TEACHER_REQUEST,
            Course.suspended_at.is_(None), Course.ends_at > utcnow(),
        ).order_by(Course.created_at)
    )).scalars().all()
    return {course.teacher_id: course for course in courses}


@router.post("/users", response_model=UserResponse)
@limiter.limit(ADMIN_RATE_LIMIT, key_func=user_or_ip)
async def create_user(
    request: Request,
    body: CreateUserRequest,
    admin: User = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    if not get_config().local.enabled:
        raise HTTPException(
            status_code=400,
            detail="Local sign-in is disabled (local.enabled is false); such an account could not sign in",
        )
    email = normalize_email(body.email)
    if not email:
        raise HTTPException(status_code=400, detail="Email must not be empty")
    validate_password_strength(body.password)
    password_hash = await hash_password_async(body.password)
    admin = await lock_admin_actor(db, admin.id, request)
    # Local accounts log in by email, so it must be unique among them.
    result = await db.execute(select(User).where(User.email == email, User.unity_id.is_(None)))
    if result.scalar_one_or_none():
        raise HTTPException(status_code=400, detail="User with this email already exists")

    # Explicit admin re-creation lifts deletion records for this email.
    await lift_deletions_for_email(db, email)

    user = User(
        email=email,
        name=body.name,
        password_hash=password_hash,
        is_admin=body.is_admin,
        unity_id=None,
        # Set by an admin, so as trustworthy as a verified provider email.
        email_verified=True,
    )
    db.add(user)
    try:
        await db.commit()
        await db.refresh(user)
    except Exception:
        await db.rollback()
        raise HTTPException(status_code=500, detail="Failed to create user")
    logger.info(
        "admin=%s action=create_user user_id=%s email=%s is_admin=%s",
        admin.id,
        user.id,
        user.email,
        user.is_admin,
    )
    await account_mail.new_user_created(db, user, f"by the administrator {admin.email}")

    return UserResponse.of(user, [])


@router.patch("/users/{user_id}", response_model=UserResponse)
@limiter.limit(ADMIN_RATE_LIMIT, key_func=user_or_ip)
async def update_user(
    request: Request,
    user_id: ResourceId,
    body: UpdateUserRequest,
    admin: User = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    password_hash = None
    if body.password is not None:
        validate_password_strength(body.password)
        password_hash = await hash_password_async(body.password)
    admin = await lock_admin_actor(db, admin.id, request)
    result = await db.execute(
        select(User).where(User.id == user_id).with_for_update()
        .execution_options(populate_existing=True)
    )
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    if user.is_course_user and (body.password is not None or body.is_admin or body.is_teacher):
        raise HTTPException(
            status_code=400,
            detail="A course user cannot get a password or a role; they sign in with JSC to get a full account",
        )
    if body.name is not None:
        user.name = body.name
    if body.password is not None:
        if user.unity_id is not None:
            raise HTTPException(
                status_code=400,
                detail="OAuth accounts sign in through the identity provider and cannot have a password",
            )
        user.password_hash = password_hash
    before = await access_of(db, user)
    if before.admin and body.is_admin is False and not await admin_from_other_roles(db, user.id, ()):
        await refuse_removing_last_admin(db, [user.id])
    if body.is_admin is not None:
        user.is_admin = body.is_admin
    if body.is_teacher and not user.is_teacher:
        raise HTTPException(status_code=400, detail="A teacher role is given for a course: use Make Teacher")
    if body.is_teacher is not None:
        user.is_teacher = body.is_teacher
    request_declined = body.teacher_requested is False and user.teacher_requested_at is not None
    declined_course = None
    if request_declined:
        declined_course = await requested_course(db, user.id)
        if declined_course is not None:
            await deny_requested_course(db, declined_course, admin.id, None)
        user.teacher_requested_at = None
    after, closed_courses = await apply_access_change(db, user, before)
    if body.password is not None and after.admin == before.admin:
        await invalidate_sessions(user, db)

    try:
        await db.commit()
        await db.refresh(user)
    except Exception:
        await db.rollback()
        raise HTTPException(status_code=500, detail="Failed to update user")

    logger.info(
        "admin=%s action=update_user user_id=%s was_admin=%s is_admin=%s was_teacher=%s is_teacher=%s "
        "courses_closed=%d teacher_request_declined=%s password_changed=%s name_changed=%s",
        admin.id,
        user.id,
        before.admin,
        after.admin,
        before.teach,
        after.teach,
        len(closed_courses),
        request_declined,
        body.password is not None,
        body.name is not None,
    )
    if request_declined:
        course_mail.teacher_request_denied(user, declined_course, None)
    return UserResponse.of(user, await defined_roles_of(db, user.id))


class DenyTeacherRequest(BaseModel):
    # Mailed to the requester.
    note: Annotated[str, Field(max_length=500), DisplayText] | None = None


async def locked_requester(db: AsyncSession, user_id: str) -> User:
    user = (await db.execute(
        select(User).where(User.id == user_id).with_for_update().execution_options(populate_existing=True)
    )).scalar_one_or_none()
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    if user.teacher_requested_at is None:
        raise HTTPException(status_code=409, detail="This user has no open teacher-role request")
    return user


class ApproveQuotaRequest(BaseModel):
    """The limits to grant; a field left out takes the teacher's request
    (limits) or courses.default_rate_k (rate_k)."""
    student_limit: int | None = Field(None, ge=1)
    course_limit: int | None = Field(None, ge=1)
    rate_k: float | None = Field(None, gt=0, lt=1)


def granted_limits(course: Course, body: ApproveQuotaRequest | None) -> tuple[int | None, int | None, float | None]:
    """The limits an administrator grants: what they set, else what was asked for."""
    fields = body.model_fields_set if body is not None else set()
    student_limit = body.student_limit if "student_limit" in fields else course.requested_student_limit
    course_limit = body.course_limit if "course_limit" in fields else course.requested_course_limit
    rate_k = body.rate_k if "rate_k" in fields else None
    problem = check_quota_limits(student_limit, course_limit)
    if problem:
        raise HTTPException(status_code=400, detail=problem)
    return student_limit, course_limit, rate_k


async def make_course_teacher(db: AsyncSession, user: User, course: Course) -> None:
    """Give the user the teacher role for this course: it ends
    courses.teacher_role_grace_days after the course. The caller commits."""
    before = await access_of(db, user)
    user.is_teacher = True
    await apply_access_change(db, user, before)
    user.teacher_until = teacher_role_end(course)


async def commit_or_fail(db: AsyncSession, user: User, failure: str) -> None:
    try:
        await db.commit()
        await db.refresh(user)
    except Exception:
        await db.rollback()
        raise HTTPException(status_code=500, detail=failure)


@router.post("/users/{user_id}/teacher-request/approve", response_model=UserResponse)
@limiter.limit(ADMIN_RATE_LIMIT, key_func=user_or_ip)
async def approve_teacher_request(
    request: Request,
    user_id: ResourceId,
    body: ApproveQuotaRequest | None = None,
    admin: User = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    """Grant the teacher role for the requested course, until
    courses.teacher_role_grace_days after it ends, and approve the course
    with the requested quota or the limits given here."""
    admin = await lock_admin_actor(db, admin.id, request)
    user = await locked_requester(db, user_id)
    if user.is_course_user:
        raise HTTPException(status_code=400, detail="A course user cannot get a role")
    course = await requested_course(db, user.id)
    if course is None:
        raise HTTPException(
            status_code=409,
            detail="This request names no course; deny it, or use Make Teacher with a course",
        )
    student_limit, course_limit, rate_k = granted_limits(course, body)
    apply_quota(course, student_limit, course_limit, rate_k, admin.id)
    course.quota_review_note = None
    user.teacher_requested_at = None
    await make_course_teacher(db, user, course)
    await commit_or_fail(db, user, "Failed to approve the request")
    logger.info("admin=%s action=approve_teacher_request user_id=%s course_id=%s student_limit=%s "
                "course_limit=%s rate_k=%s teacher_until=%s",
                admin.id, user.id, course.id, course.student_limit, course.course_limit, course.rate_k,
                isoformat_utc(user.teacher_until))
    course_mail.teacher_role_given(user, course, user.teacher_until, requested=True)
    return UserResponse.of(user, await defined_roles_of(db, user.id))


class AssignTeacherRequest(CourseDetails):
    """Make Teacher: the course the role is for, created for the user and
    approved at once."""
    rate_k: float | None = Field(None, gt=0, lt=1)


@router.post("/users/{user_id}/teacher", response_model=UserResponse)
@limiter.limit(ADMIN_RATE_LIMIT, key_func=user_or_ip)
async def assign_teacher(
    request: Request,
    user_id: ResourceId,
    body: AssignTeacherRequest,
    admin: User = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    """Make the user a teacher for a new course; the role ends like one
    granted from a request."""
    if not get_config().courses.enabled:
        raise HTTPException(status_code=404, detail="Courses are not enabled")
    admin = await lock_admin_actor(db, admin.id, request)
    user = (await db.execute(
        select(User).where(User.id == user_id).with_for_update().execution_options(populate_existing=True)
    )).scalar_one_or_none()
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    if user.is_course_user:
        raise HTTPException(status_code=400, detail="A course user cannot get a role")
    if user.is_teacher:
        raise HTTPException(status_code=409, detail="This user is already a teacher")
    if user.teacher_requested_at is not None:
        raise HTTPException(status_code=409, detail="Approve or deny this user's open teacher-role request")
    starts_at, ends_at = course_window(body)
    now = utcnow()
    course = Course(
        name=body.name, description=body.description, url=body.url, teacher_id=user.id, starts_at=starts_at, ends_at=ends_at,
        max_seats=body.max_seats, seats_claimed=0, join_code_hash=None,
        terms_version=get_config().courses.terms_version, terms_accepted_at=now,
        requested_student_limit=body.student_limit, requested_course_limit=body.course_limit,
        quota_requested_at=now,
    )
    apply_quota(course, body.student_limit, body.course_limit, body.rate_k, admin.id, now)
    db.add(course)
    await make_course_teacher(db, user, course)
    await commit_or_fail(db, user, "Failed to make the user a teacher")
    logger.info("admin=%s action=assign_teacher user_id=%s course_id=%s teacher_until=%s",
                admin.id, user.id, course.id, isoformat_utc(user.teacher_until))
    course_mail.teacher_role_given(user, course, user.teacher_until, requested=False)
    course_mail.teacher_assigned(user, course, admin, user.teacher_until)
    return UserResponse.of(user, await defined_roles_of(db, user.id))


@router.post("/users/{user_id}/teacher-request/deny", response_model=UserResponse)
@limiter.limit(ADMIN_RATE_LIMIT, key_func=user_or_ip)
async def deny_teacher_request(
    request: Request,
    user_id: ResourceId,
    body: DenyTeacherRequest,
    admin: User = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    """Deny the request and close its course; the requester is mailed the note."""
    admin = await lock_admin_actor(db, admin.id, request)
    user = await locked_requester(db, user_id)
    note = (body.note or "").strip() or None
    course = await requested_course(db, user.id)
    if course is not None:
        await deny_requested_course(db, course, admin.id, note)
    user.teacher_requested_at = None
    try:
        await db.commit()
        await db.refresh(user)
    except Exception:
        await db.rollback()
        raise HTTPException(status_code=500, detail="Failed to deny the request")
    logger.info("admin=%s action=deny_teacher_request user_id=%s course_id=%s",
                admin.id, user.id, course.id if course else None)
    course_mail.teacher_request_denied(user, course, note)
    return UserResponse.of(user, await defined_roles_of(db, user.id))


async def defined_roles_of(db: AsyncSession, user_id: str) -> list[Role]:
    result = await db.execute(
        select(Role).join(user_roles, user_roles.c.role_id == Role.id).where(user_roles.c.user_id == user_id)
    )
    return list(result.scalars().all())


@router.delete("/users/{user_id}")
@limiter.limit(ADMIN_RATE_LIMIT, key_func=user_or_ip)
async def delete_user(
    request: Request,
    user_id: ResourceId,
    admin: User = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    admin = await lock_admin_actor(db, admin.id, request)
    result = await db.execute(
        select(User).where(User.id == user_id).with_for_update()
        .execution_options(populate_existing=True)
    )
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    if user.id == admin.id:
        raise HTTPException(status_code=400, detail="Cannot delete yourself")

    if await is_last_admin(db, user_id):
        raise HTTPException(
            status_code=400,
            detail="Cannot delete the last remaining admin",
        )

    # Tombstone so the account isn't resurrected by logging in again
    record_deletion(db, user)
    await record_linked_deletions(db, user)
    orphaned = await orphan_applications_left_by(db, user)
    await close_courses_of(db, user, TEACHER_DELETED)
    identity = identity_reference(user=user)
    await db.delete(user)
    try:
        await db.commit()
    except Exception:
        await db.rollback()
        raise HTTPException(status_code=500, detail="Failed to delete user")
    logger.info("admin=%s action=delete_user user_id=%s identity=%s was_admin=%s",
                admin.id, user.id, identity, user.is_admin)
    await notify_orphaned(db, orphaned)
    return {"message": "User deleted successfully"}


@router.post("/users/{user_id}/revoke-credentials")
@limiter.limit(ADMIN_RATE_LIMIT, key_func=user_or_ip)
async def revoke_user_credentials(
    request: Request,
    user_id: ResourceId,
    admin: User = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
) -> dict:
    admin = await lock_admin_actor(db, admin.id, request)
    result = await db.execute(
        select(User).where(User.id == user_id).with_for_update()
        .execution_options(populate_existing=True)
    )
    user = result.scalar_one_or_none()
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    try:
        result = await db.execute(
            update(Token)
            .where(Token.user_id == user_id, Token.revoked_at.is_(None))
            .values(revoked_at=utcnow())
        )
        await invalidate_sessions(user, db)
        await db.commit()
    except Exception:
        await db.rollback()
        raise HTTPException(status_code=500, detail="Failed to revoke credentials")
    logger.info(
        "admin=%s action=revoke_user_credentials user_id=%s count=%d",
        admin.id, user_id, result.rowcount,
    )
    return {"message": "All API tokens and sessions revoked", "tokens_revoked": result.rowcount}


@router.post("/users/restore-oauth")
@limiter.limit(ADMIN_RATE_LIMIT, key_func=user_or_ip)
async def restore_oauth_identity(
    request: Request,
    body: RestoreOAuthRequest,
    admin: User = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
) -> dict:
    admin = await lock_admin_actor(db, admin.id, request)
    try:
        if body.email is not None:
            count = await lift_oauth_deletions_for_email(db, body.email)
            reference = email_reference(body.email)
        else:
            count = await lift_deletions_for_subject(db, body.subject)
            reference = identity_reference(subject=body.subject)
        await db.commit()
    except Exception:
        await db.rollback()
        raise HTTPException(status_code=500, detail="Failed to restore OAuth identity")
    if body.email is not None and count == 0:
        logger.info("admin=%s action=restore_oauth_identity_failed identity=%s", admin.id, reference)
        raise HTTPException(status_code=404, detail="No deleted OAuth account had this email")
    logger.info("admin=%s action=restore_oauth_identity identity=%s count=%d", admin.id, reference, count)
    return {"message": "OAuth identity may sign in again", "deletions_lifted": count}


class OrphanedApplicationResponse(BaseModel):
    id: str
    name: str
    description: str | None = None
    orphaned_at: str
    members: int
    tokens: int


async def orphaned_application(db: AsyncSession, application_id: str) -> Application:
    application = (await db.execute(
        select(Application).where(Application.id == application_id, Application.orphaned_at.isnot(None))
        .with_for_update()
    )).scalar_one_or_none()
    if application is None:
        raise HTTPException(status_code=404, detail="No orphaned application with this id")
    return application


@router.get("/applications/orphaned", response_model=list[OrphanedApplicationResponse])
@limiter.limit(ADMIN_RATE_LIMIT, key_func=user_or_ip)
async def list_orphaned_applications(
    request: Request,
    admin: User = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    applications = (await db.execute(
        orphaned_query().options(selectinload(Application.members), selectinload(Application.tokens))
    )).scalars().all()
    return [
        OrphanedApplicationResponse(
            id=a.id, name=a.name, description=a.description, orphaned_at=isoformat_utc(a.orphaned_at),
            members=len(a.members), tokens=len(a.tokens),
        )
        for a in applications
    ]


@router.post("/applications/{application_id}/take-over")
@limiter.limit(ADMIN_RATE_LIMIT, key_func=user_or_ip)
async def take_over_application(
    request: Request,
    application_id: ResourceId,
    admin: User = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    """Make the admin an owner, who can then add other owners."""
    admin = await lock_admin_actor(db, admin.id, request)
    application = await orphaned_application(db, application_id)
    email = normalize_email(admin.email)
    member = (await db.execute(
        select(ApplicationMember).where(
            ApplicationMember.application_id == application.id,
            or_(ApplicationMember.user_id == admin.id,
                and_(ApplicationMember.email == email, ApplicationMember.user_id.is_(None))),
        ).order_by(ApplicationMember.user_id.is_(None))
    )).scalars().first()
    if member is None:
        db.add(ApplicationMember(application_id=application.id, user_id=admin.id, email=email, role=ROLE_OWNER))
    else:
        member.user_id = admin.id
        member.role = ROLE_OWNER
    application.orphaned_at = None
    try:
        await db.commit()
    except Exception:
        await db.rollback()
        raise HTTPException(status_code=500, detail="Failed to take over application")
    logger.info("admin=%s action=take_over_application application_id=%s", admin.id, application.id)
    return {"message": "You are now an owner of this application"}


@router.delete("/applications/{application_id}")
@limiter.limit(ADMIN_RATE_LIMIT, key_func=user_or_ip)
async def delete_orphaned_application(
    request: Request,
    application_id: ResourceId,
    admin: User = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    admin = await lock_admin_actor(db, admin.id, request)
    application = await orphaned_application(db, application_id)
    deleted = await delete_application_and_tokens(application, db)
    logger.info("admin=%s action=delete_application application_id=%s tokens_deleted=%d",
                admin.id, application_id, deleted)
    return {"message": "Application and its tokens deleted", "tokens_deleted": deleted}


class AdminCourseResponse(BaseModel):
    id: str
    name: str
    teacher_id: str | None = None
    teacher_email: str | None = None
    teacher_name: str | None = None
    starts_at: str
    ends_at: str
    max_seats: int
    seats_claimed: int
    active: bool
    suspended_at: str | None = None
    suspended_reason: str | None = None
    terms_version: str
    terms_accepted_at: str
    quota_status: str
    quota_approved: bool
    requested_student_limit: int | None = None
    requested_course_limit: int | None = None
    quota_requested_at: str | None = None
    student_limit: int | None = None
    course_limit: int | None = None
    rate_k: float | None = None
    quota_reviewed_at: str | None = None
    quota_review_note: str | None = None


def admin_course_response(c: Course) -> AdminCourseResponse:
    return AdminCourseResponse(
        id=c.id, name=c.name, teacher_id=c.teacher_id,
        teacher_email=c.teacher.email if c.teacher else None,
        teacher_name=c.teacher.name if c.teacher else None,
        starts_at=isoformat_utc(c.starts_at), ends_at=isoformat_utc(c.ends_at),
        max_seats=c.max_seats, seats_claimed=c.seats_claimed, active=is_active(c),
        suspended_at=isoformat_utc(c.suspended_at), suspended_reason=c.suspended_reason,
        terms_version=c.terms_version, terms_accepted_at=isoformat_utc(c.terms_accepted_at),
        quota_status=c.quota_status, quota_approved=quota_approved(c),
        requested_student_limit=c.requested_student_limit, requested_course_limit=c.requested_course_limit,
        quota_requested_at=isoformat_utc(c.quota_requested_at),
        student_limit=c.student_limit, course_limit=c.course_limit, rate_k=c.rate_k,
        quota_reviewed_at=isoformat_utc(c.quota_reviewed_at), quota_review_note=c.quota_review_note,
    )


class RejectQuotaRequest(BaseModel):
    note: Annotated[str, Field(min_length=1, max_length=500), DisplayText]


@router.get("/courses", response_model=list[AdminCourseResponse])
@limiter.limit(ADMIN_RATE_LIMIT, key_func=user_or_ip)
async def list_courses(
    request: Request,
    response: Response,
    page: Annotated[int, Query(ge=1, le=MAX_PAGE)] = 1,
    page_size: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = 20,
    quota_status: Annotated[Literal["pending", "approved", "rejected", "teacher_request"] | None, Query()] = None,
    admin: User = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    query = select(Course)
    if quota_status is not None:
        query = query.where(Course.quota_status == quota_status)
    courses = (await db.execute(
        query
        .options(joinedload(Course.teacher))
        .order_by(
            Course.quota_status.not_in([QUOTA_PENDING, QUOTA_TEACHER_REQUEST]),
            Course.ends_at.desc(), Course.id,
        )
        .offset((page - 1) * page_size).limit(page_size + 1)
    )).scalars().all()
    response.headers["X-Has-More"] = "true" if len(courses) > page_size else "false"
    response.headers[TOTAL_HEADER] = str(await count_rows(db, query))
    logger.info("admin=%s action=list_courses page=%d", admin.id, page)
    return [admin_course_response(c) for c in courses[:page_size]]


async def locked_course(db: AsyncSession, course_id: str) -> Course:
    course = (await db.execute(
        select(Course).options(joinedload(Course.teacher)).where(Course.id == course_id).with_for_update(of=Course)
    )).scalar_one_or_none()
    if course is None:
        raise HTTPException(status_code=404, detail="Course not found")
    return course


@router.post("/courses/{course_id}/quota/approve", response_model=AdminCourseResponse)
@limiter.limit(ADMIN_RATE_LIMIT, key_func=user_or_ip)
async def approve_course_quota(
    request: Request,
    course_id: ResourceId,
    body: ApproveQuotaRequest,
    admin: User = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
) -> AdminCourseResponse:
    """Approve a course's quota as requested or changed; also changes an
    approved one. Students can get tokens from then on."""
    admin = await lock_admin_actor(db, admin.id, request)
    course = await locked_course(db, course_id)
    if course.quota_status == QUOTA_TEACHER_REQUEST:
        raise HTTPException(status_code=409, detail="Approve or deny the teacher-role request in the Users tab")
    student_limit, course_limit, rate_k = granted_limits(course, body)
    if "rate_k" not in body.model_fields_set:
        rate_k = course.rate_k
    apply_quota(course, student_limit, course_limit, rate_k, admin.id)
    course.quota_review_note = None
    try:
        await db.commit()
    except Exception:
        await db.rollback()
        raise HTTPException(status_code=500, detail="Failed to approve the quota")
    logger.info("admin=%s action=approve_course_quota course_id=%s student_limit=%s course_limit=%s rate_k=%s",
                admin.id, course.id, course.student_limit, course.course_limit, course.rate_k)
    course_mail.course_quota_approved(course, course.teacher)
    return admin_course_response(course)


@router.post("/courses/{course_id}/quota/reject", response_model=AdminCourseResponse)
@limiter.limit(ADMIN_RATE_LIMIT, key_func=user_or_ip)
async def reject_course_quota(
    request: Request,
    course_id: ResourceId,
    body: RejectQuotaRequest,
    admin: User = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
) -> AdminCourseResponse:
    """Reject a pending request with a note for the teacher, who may ask again."""
    admin = await lock_admin_actor(db, admin.id, request)
    course = await locked_course(db, course_id)
    if course.quota_status != QUOTA_PENDING:
        raise HTTPException(status_code=409, detail="Only a pending quota request can be rejected")
    course.quota_status = QUOTA_REJECTED
    course.quota_review_note = body.note
    course.quota_reviewed_at = utcnow()
    course.quota_reviewed_by_id = admin.id
    try:
        await db.commit()
    except Exception:
        await db.rollback()
        raise HTTPException(status_code=500, detail="Failed to reject the quota")
    logger.info("admin=%s action=reject_course_quota course_id=%s", admin.id, course.id)
    course_mail.course_quota_rejected(course, course.teacher)
    return admin_course_response(course)


@router.post("/courses/{course_id}/suspend")
@limiter.limit(ADMIN_RATE_LIMIT, key_func=user_or_ip)
async def suspend_course(
    request: Request,
    course_id: ResourceId,
    admin: User = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Revoke every token of a course and disable its join link."""
    admin = await lock_admin_actor(db, admin.id, request)
    course = (await db.execute(
        select(Course).where(Course.id == course_id).with_for_update()
    )).scalar_one_or_none()
    if course is None:
        raise HTTPException(status_code=404, detail="Course not found")
    revoked = await close_course(db, course, SUSPENDED_BY_ADMIN)
    try:
        await db.commit()
    except Exception:
        await db.rollback()
        raise HTTPException(status_code=500, detail="Failed to suspend course")
    logger.info("admin=%s action=suspend_course course_id=%s tokens_revoked=%d", admin.id, course.id, revoked)
    return {"message": "Course suspended and all its tokens revoked", "tokens_revoked": revoked}


class AdminApplicationResponse(BaseModel):
    id: str
    name: str
    description: str | None = None
    created_at: str
    orphaned_at: str | None = None
    owners: list[str]
    members: int
    tokens: int
    active_tokens: int
    # Category set for the application by hand; None means its tokens follow
    # their creator.
    rate_category: str | None = None


@router.get("/applications", response_model=list[AdminApplicationResponse])
@limiter.limit(ADMIN_RATE_LIMIT, key_func=user_or_ip)
async def list_applications(
    request: Request,
    response: Response,
    page: Annotated[int, Query(ge=1, le=MAX_PAGE)] = 1,
    page_size: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = 20,
    q: Annotated[str | None, Query(max_length=255)] = None,
    admin: User = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    """Every application, orphaned first, then by name; q matches part of
    the name or of a member's email, ignoring case."""
    query = select(Application)
    search = (q or "").strip().lower()
    if search:
        member_match = select(ApplicationMember.application_id).where(
            func.lower(ApplicationMember.email).contains(search, autoescape=True)
        )
        query = query.where(or_(
            func.lower(Application.name).contains(search, autoescape=True),
            Application.id.in_(member_match),
        ))
    applications = (await db.execute(
        query.options(selectinload(Application.members), selectinload(Application.rate_category))
        .order_by(Application.orphaned_at.is_(None), Application.name, Application.id)
        .offset((page - 1) * page_size).limit(page_size + 1)
    )).scalars().all()
    response.headers["X-Has-More"] = "true" if len(applications) > page_size else "false"
    response.headers[TOTAL_HEADER] = str(await count_rows(db, query))
    applications = applications[:page_size]
    now = utcnow()
    counts = {}
    if applications:
        rows = await db.execute(
            select(
                Token.application_id,
                func.count(),
                func.count().filter(
                    Token.revoked_at.is_(None), or_(Token.expires_at.is_(None), Token.expires_at > now)
                ),
            )
            .where(Token.application_id.in_([a.id for a in applications]))
            .group_by(Token.application_id)
        )
        counts = {application_id: (total, active) for application_id, total, active in rows}
    logger.info("admin=%s action=list_applications page=%d searched=%s", admin.id, page, bool(search))
    return [
        AdminApplicationResponse(
            id=a.id, name=a.name, description=a.description, created_at=isoformat_utc(a.created_at),
            orphaned_at=isoformat_utc(a.orphaned_at),
            owners=sorted(m.email for m in a.members if m.role == ROLE_OWNER),
            members=len(a.members),
            tokens=counts.get(a.id, (0, 0))[0], active_tokens=counts.get(a.id, (0, 0))[1],
            rate_category=a.rate_category.name if a.rate_category else None,
        )
        for a in applications
    ]


@router.delete("/courses/{course_id}")
@limiter.limit(ADMIN_RATE_LIMIT, key_func=user_or_ip)
async def delete_course_admin(
    request: Request,
    course_id: ResourceId,
    admin: User = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Delete any course with its tokens, students and invitations."""
    admin = await lock_admin_actor(db, admin.id, request)
    course = (await db.execute(
        select(Course).where(Course.id == course_id).with_for_update()
    )).scalar_one_or_none()
    if course is None:
        raise HTTPException(status_code=404, detail="Course not found")
    was_active = is_active(course)
    teacher_id = course.teacher_id
    deleted = await delete_course(db, course)
    try:
        await db.commit()
    except Exception:
        await db.rollback()
        raise HTTPException(status_code=500, detail="Failed to delete course")
    logger.info("admin=%s action=delete_course course_id=%s teacher=%s was_active=%s tokens_deleted=%d",
                admin.id, course_id, teacher_id or "none", was_active, deleted)
    return {"message": "Course deleted", "tokens_deleted": deleted}


class AdminInvitationResponse(BaseModel):
    id: str
    email: str
    status: str
    sent_at: str
    send_count: int
    delivery_failed: bool
    claimed_by_name: str | None = None
    token_status: str | None = None
    last_used_at: str | None = None
    use_count: int = 0
    # Only while unused and with courses.admin_can_view_invitation_links.
    link: str | None = None


@router.get("/courses/{course_id}/invitations", response_model=list[AdminInvitationResponse])
@limiter.limit(ADMIN_RATE_LIMIT, key_func=user_or_ip)
async def list_course_invitations(
    request: Request,
    course_id: ResourceId,
    admin: User = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    """A course's invitations; for testing, the unused links when kept."""
    from app.api.courses import invitation_listing

    course = (await db.execute(select(Course).where(Course.id == course_id))).scalar_one_or_none()
    if course is None:
        raise HTTPException(status_code=404, detail="Course not found")
    listing = await invitation_listing(db, course)
    links = {}
    if get_config().courses.admin_can_view_invitation_links:
        links = dict((await db.execute(
            select(CourseInvitation.id, CourseInvitation.link).where(
                CourseInvitation.course_id == course.id, CourseInvitation.link.isnot(None)
            )
        )).all())
    logger.info("admin=%s action=list_course_invitations course_id=%s links_shown=%d",
                admin.id, course.id, len(links))
    return [AdminInvitationResponse(**entry.model_dump(exclude={"claimed_at"}), link=links.get(entry.id))
            for entry in listing]



@router.get("/courses/{course_id}/seats")
@limiter.limit(ADMIN_RATE_LIMIT, key_func=user_or_ip)
async def list_course_seats(
    request: Request,
    course_id: ResourceId,
    admin: User = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    """Everyone with a seat in a course, however they joined."""
    from app.api.courses import course_seats

    course = (await db.execute(select(Course).where(Course.id == course_id))).scalar_one_or_none()
    if course is None:
        raise HTTPException(status_code=404, detail="Course not found")
    logger.info("admin=%s action=list_course_seats course_id=%s", admin.id, course.id)
    return await course_seats(db, course)


class MailPreference(BaseModel):
    category: str
    label: str
    enabled: bool


class MailPreferencesUpdate(BaseModel):
    enabled: list[str] = Field(max_length=len(admin_mail.CATEGORIES))

    @field_validator("enabled")
    @classmethod
    def _known(cls, value: list[str]) -> list[str]:
        unknown = set(value) - set(admin_mail.CATEGORIES)
        if unknown:
            raise ValueError(f"Unknown mail categories: {', '.join(sorted(unknown))}")
        return value


async def _mail_preferences(db: AsyncSession, user_id: str) -> list[MailPreference]:
    opted_out = set((await db.execute(
        select(AdminMailOptOut.category).where(AdminMailOptOut.user_id == user_id)
    )).scalars().all())
    return [MailPreference(category=key, label=label, enabled=key not in opted_out)
            for key, label in admin_mail.CATEGORIES.items()]


@router.get("/mail-preferences", response_model=list[MailPreference])
@limiter.limit(ADMIN_RATE_LIMIT, key_func=user_or_ip)
async def get_mail_preferences(
    request: Request,
    admin: User = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    """The kinds of administrator mail, and whether the signed-in admin receives each."""
    return await _mail_preferences(db, admin.id)


@router.put("/mail-preferences", response_model=list[MailPreference])
@limiter.limit(ADMIN_RATE_LIMIT, key_func=user_or_ip)
async def set_mail_preferences(
    request: Request,
    body: MailPreferencesUpdate,
    admin: User = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    """Receive only the listed kinds of administrator mail."""
    admin = await lock_admin_actor(db, admin.id, request)
    await db.execute(delete(AdminMailOptOut).where(AdminMailOptOut.user_id == admin.id))
    db.add_all(AdminMailOptOut(user_id=admin.id, category=key)
               for key in admin_mail.CATEGORIES if key not in body.enabled)
    await db.commit()
    logger.info("user=%s action=admin_mail_preferences enabled=%s", admin.id, ",".join(sorted(body.enabled)))
    return await _mail_preferences(db, admin.id)
