import asyncio
import base64
import binascii
import json
from collections import Counter
from collections.abc import Mapping
from contextlib import asynccontextmanager
from http import HTTPStatus
import logging as _logging
from datetime import timedelta
from pathlib import Path
import re
from urllib.parse import urlencode
import secrets as _secrets
from secrets import compare_digest
from fastapi import FastAPI, Request, Depends, HTTPException, Form, Query
from fastapi import Path as FastAPIPath
from fastapi.exceptions import RequestValidationError
from fastapi.responses import RedirectResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from limits import parse as parse_limit
from limits.strategies import FixedWindowRateLimiter
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from starlette.exceptions import HTTPException as StarletteHTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import func, or_, select, text
from sqlalchemy.orm import aliased, joinedload
from app import __version__
from app.config import get_config
from app.database import init_db, close_db, get_db, lock_user_for_update
from app import database as database_module
from app.admission import AdmissionMiddleware, enforce_account_login_limit
from app.security_headers import SecurityHeadersMiddleware, headers_for_path
from app.error_safety import ErrorSafetyMiddleware
from app.access import is_last_admin
from app.access_log import AccessLogMiddleware
from app.clients import loggable_address
from app.models import Application, User, Token
from app.roles import can_teach, is_administrator, role_names
from app.linked_logins import link_login, linked_logins_of, unlink_login
from app.tombstones import identity_reference, record_deletion, record_linked_deletions
from app.memberships import (
    application_query_for, claim_invitations, notify_orphaned, orphan_applications_left_by, orphaned_query,
)
from app.auth import (
    AccountDisabled, get_current_user, get_current_admin, session_lifetime_seconds,
    get_or_create_user, get_unity_userinfo, create_session_token,
    hash_token, authenticate_local_user, new_pkce_verifier, pkce_challenge,
    decode_access_token, revoke_jwt,
)
from app.api import applications, courses, key_requests, tokens, validate, admin, gateway, rates, roles
from app.courses import (
    TEACHER_DELETED, claim_course_tokens, close_courses_of, is_join_code, open_invitation_count,
    requested_course,
)
from app.api.tokens import TOKEN_DESCRIPTION_MAX_LENGTH, TOKEN_NAME_MAX_LENGTH, manageable_by
from app.validation import ResourceId, without_unsafe_characters
from app.paging import count_rows
from app.rate_limit import limiter, RATE_LIMITS, run_storage, user_or_ip
from app.logging_config import configure_logging
from app.mailer import drain_mail
from app.body_limit import BodySizeLimitMiddleware
from app.timeutil import isoformat_utc
from app.cookies import (
    COURSE_JOIN_COOKIE, CSRF_COOKIE, OAUTH_LINK_COOKIE, OAUTH_STATE_COOKIE, OAUTH_VERIFIER_COOKIE, SESSION_COOKIE,
    KEY_REQUEST_COOKIE, TOKEN_PREFILL_COOKIE, delete_cookie, set_cookie,
)

config = get_config()
configure_logging(config.app.log_level)
_audit = _logging.getLogger("token_generator.audit")


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    _audit.info("action=startup version=%s environment=%s", __version__, config.app.environment)
    yield
    # Mail still being sent needs the database to look up its recipients,
    # and would otherwise be lost when the process exits.
    await drain_mail(config.smtp.timeout_seconds)
    await close_db()


app = FastAPI(
    title=config.app.name,
    description=f"Token authentication infrastructure on top of {config.login.name}",
    version=__version__,
    lifespan=lifespan,
    # Starlette builds trailing-slash redirects from the request's Host
    # header; no page needs them.
    redirect_slashes=False,
    docs_url=None if not config.app.debug else "/docs",
    redoc_url=None if not config.app.debug else "/redoc",
    openapi_url=None if not config.app.debug else "/openapi.json",
    # FastAPI's own OpenTelemetry spans and logs would record query strings
    # (OAuth codes) and exception messages as soon as an SDK is present, for
    # example through cluster auto-instrumentation. Metrics carry only the
    # route template and status.
    telemetry={"tracing": False, "logs": False},
)

app.state.limiter = limiter


APP_DIR = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=APP_DIR / "templates")
templates.env.filters["utc_iso"] = lambda value: isoformat_utc(value) or ""
templates.env.globals["docs_url"] = config.app.docs_url


def wants_html(request: Request) -> bool:
    """Page navigations get HTML errors; API and script calls keep JSON."""
    return (
        request.method == "GET"
        and not request.url.path.startswith(("/api/", "/tokens", "/static/"))
        and "text/html" in request.headers.get("accept", "")
    )


def error_page(request: Request, status_code: int, message: str,
               headers: Mapping[str, str] | None = None) -> HTMLResponse:
    try:
        title = HTTPStatus(status_code).phrase
    except ValueError:
        title = "Error"
    return templates.TemplateResponse(request, "error.html", {
        "app_name": config.app.name,
        "title": title,
        "message": "" if message == title else message,
    }, status_code=status_code, headers=headers)


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request: Request, exc: StarletteHTTPException):
    if isinstance(exc, validate.TokenRejected):
        return JSONResponse(status_code=exc.status_code, content=exc.body(), headers=exc.headers)
    if exc.status_code == 302:
        if request.url.path.startswith(("/api/", "/tokens")) or request.method != "GET":
            return JSONResponse(status_code=401, content={"detail": "Authentication required"}, headers=exc.headers)
        return RedirectResponse(url="/", status_code=303)
    if wants_html(request) and isinstance(exc.detail, str):
        response = error_page(request, exc.status_code, exc.detail, exc.headers)
    else:
        response = JSONResponse(
            status_code=exc.status_code,
            content={"detail": exc.detail},
            headers=exc.headers,
        )
    if isinstance(exc, AccountDisabled):
        delete_cookie(response, SESSION_COOKIE)
    return response


# CSRF protection: double-submit cookie pattern.
# Safe methods (GET, HEAD, OPTIONS, TRACE) receive an HttpOnly CSRF cookie;
# pages expose the same value in <meta name="csrf-token"> for scripts.
# State-changing requests must send it in the X-CSRF-Token header (fetch
# API) or as a "csrf_token" form field (plain HTML forms).
SAFE_METHODS = {"GET", "HEAD", "OPTIONS", "TRACE"}


def secure_equals(a: str, b: str) -> bool:
    """Constant-time comparison; compare_digest raises on non-ASCII str."""
    return compare_digest(a.encode(), b.encode())

FORM_CSRF_PATHS = {"/login/local", "/admin/tokens/search"}
# Routes authenticated only by an explicit bearer token, never by cookies:
# a forged cross-site request gains nothing there. Any route added here
# must not read the session cookie.
BEARER_PATHS = {"/api/v1/auth/validate", "/api/v1/user"}
# The apps' key hand-off: no session, no cookies; the secret request id in
# the body is the only credential.
COOKIELESS_PATHS = {"/api/v1/key-requests", "/api/v1/key-requests/poll"}


def checks_form_csrf(path: str) -> bool:
    return path in FORM_CSRF_PATHS or key_requests.FORM_PATH.fullmatch(path) is not None


@app.middleware("http")
async def csrf_middleware(request: Request, call_next):
    if request.url.path in BEARER_PATHS or request.url.path in COOKIELESS_PATHS:
        return await call_next(request)

    cookie_token = request.cookies.get(CSRF_COOKIE)
    # Pages render this value into forms, so on a first visit the form
    # token matches the cookie set on the same response.
    request.state.csrf_token = cookie_token or _secrets.token_hex(32)

    if request.method in SAFE_METHODS:
        response = await call_next(request)
        if not cookie_token:
            set_cookie(response, CSRF_COOKIE, request.state.csrf_token)
        return response

    # State-changing request: validate CSRF token
    header_token = request.headers.get("x-csrf-token")

    if header_token:
        # Fetch API: header must match cookie
        if not cookie_token or not secure_equals(cookie_token, header_token):
            return JSONResponse(
                status_code=403,
                content={"detail": "CSRF token missing or invalid"}
            )
    else:
        # No header token: only endpoints that validate a csrf_token form
        # field themselves may accept plain form submissions.
        if not checks_form_csrf(request.url.path):
            return JSONResponse(
                status_code=403,
                content={"detail": "CSRF token missing or invalid"}
            )

    return await call_next(request)


@app.exception_handler(RateLimitExceeded)
async def rate_limit_exceeded_handler(request: Request, exc: RateLimitExceeded):
    if request.url.path == "/login/local" and request.method == "POST":
        return login_page(request, "Too many sign-in attempts from your network. Wait a minute and try again.",
                          429, headers={"Retry-After": "60"})
    return _rate_limit_exceeded_handler(request, exc)


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    errors = [{key: item[key] for key in ("loc", "msg", "type") if key in item}
              for item in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": errors})


@app.exception_handler(Exception)
async def unexpected_exception_handler(request: Request, exc: Exception):
    route = getattr(request.scope.get("route"), "path", "unmatched")
    _audit.error("action=request_failed method=%s path=%s error_type=%s",
                 request.method, route, type(exc).__name__)
    return JSONResponse(status_code=500, content={"detail": "Request could not be completed"},
                        headers=headers_for_path(request.url.path))


app.add_middleware(BodySizeLimitMiddleware, max_bytes=config.app.max_body_bytes,
                   timeout_seconds=config.app.body_timeout_seconds)
app.add_middleware(AdmissionMiddleware)
app.add_middleware(ErrorSafetyMiddleware)
app.add_middleware(SecurityHeadersMiddleware)
if config.app.access_log:
    app.add_middleware(AccessLogMiddleware)


def get_oauth_login_url(state: str, code_challenge: str, prompt: str | None = None) -> str:
    params = {
        "response_type": "code",
        "client_id": config.oauth.client_id,
        "redirect_uri": config.oauth.redirect_uri,
        "scope": " ".join(config.oauth.scopes),
        "state": state,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
    }
    if prompt:
        params["prompt"] = prompt
    return f"{config.oauth.authorize_url}?{urlencode(params)}"


@app.get("/healthz")
async def healthz():
    return {"status": "ok"}


READINESS_PROBE = parse_limit("1000000/minute")


@app.get("/readyz")
async def readyz():
    # Only the database is required. Without the shared rate-limit storage,
    # limits are enforced per process; failing readiness for a dependency
    # every replica shares would take the whole service out of rotation.
    try:
        async with asyncio.timeout(config.app.readiness_timeout_seconds):
            async with database_module.async_session_maker() as db:
                await db.execute(text("SELECT 1"))
    except Exception as exc:
        _audit.error("action=readiness_failed dependency=database error_type=%s", type(exc).__name__)
        return JSONResponse(status_code=503, content={"status": "unavailable"})
    # A write, not a ping: a Redis that is full answers pings but refuses the
    # counter updates every limit needs.
    try:
        async with asyncio.timeout(config.app.readiness_timeout_seconds):
            await run_storage(FixedWindowRateLimiter(limiter._storage).hit, READINESS_PROBE, "readiness")
        storage_ok = True
    except Exception:
        storage_ok = False
    if not storage_ok:
        _audit.warning("action=readiness_degraded dependency=rate_limit_storage")
    return {"status": "ready", "rate_limit_storage": "ok" if storage_ok else "degraded"}


@app.get("/", response_class=HTMLResponse)
@limiter.limit(RATE_LIMITS.pages)
async def home(request: Request):
    return templates.TemplateResponse(request, "index.html", {
        "app_name": config.app.name,
        "login_name": config.login.name,
        "login_description": config.login.description,
        "config": config
    })


def after_sign_in(request: Request) -> str:
    """The join page of a course link opened before signing in, else the
    dashboard, with the token form prefilled when /tokens/new was opened."""
    kind, _, code = (request.cookies.get(COURSE_JOIN_COOKIE) or "").rpartition("-")
    if config.courses.enabled and kind == "join" and is_join_code(code):
        return f"/courses/{kind}/{code}"
    key_request = key_requests.normalize_user_code(request.cookies.get(KEY_REQUEST_COOKIE))
    if key_request:
        return f"/key-requests/{key_requests.display_code(key_request)}"
    prefill = read_prefill_cookie(request.cookies.get(TOKEN_PREFILL_COOKIE))
    return prefilled_dashboard(prefill) if prefill else "/dashboard"


def clean_prefill_text(value: str | None, max_length: int) -> str:
    if not isinstance(value, str):
        return ""
    return without_unsafe_characters(value[:max_length * 2]).strip()[:max_length]


def token_prefill(name: str | None, description: str | None, days: str | int | None) -> dict | None:
    """Values for the dashboard's Create New Token form, from a link. Text is
    cut to the API's limits with invisible and control characters removed;
    days outside 1..max_expiration_days, or not a number, mean the default.
    Nothing is created: the user still presses Create Token."""
    if name is None and description is None and days is None:
        return None
    max_days = config.tokens.max_expiration_days
    try:
        number = int(str(days).strip()) if days is not None else None
    except ValueError:
        number = None
    if number is None:
        number = config.tokens.default_expiration_days
    return {
        "name": clean_prefill_text(name, TOKEN_NAME_MAX_LENGTH),
        "description": clean_prefill_text(description, TOKEN_DESCRIPTION_MAX_LENGTH),
        "days": min(max(number, 1), max_days),
    }


def prefilled_dashboard(prefill: dict) -> str:
    # Always this path on this host, so the link cannot redirect elsewhere.
    return "/dashboard?" + urlencode({"prefill": "1", **prefill})


# Browsers keep cookies up to about 4 KB.
TOKEN_PREFILL_COOKIE_BYTES = 3000
TOKEN_PREFILL_COOKIE_SECONDS = 900


def prefill_cookie_value(prefill: dict) -> str:
    def encode(values: dict) -> str:
        data = json.dumps(values, ensure_ascii=False, separators=(",", ":")).encode()
        return base64.urlsafe_b64encode(data).decode().rstrip("=")

    values = dict(prefill)
    value = encode(values)
    while len(value) > TOKEN_PREFILL_COOKIE_BYTES and values["description"]:
        values["description"] = values["description"][:len(values["description"]) // 2].strip()
        value = encode(values)
    return value


def read_prefill_cookie(value: str | None) -> dict | None:
    if not value or len(value) > TOKEN_PREFILL_COOKIE_BYTES:
        return None
    try:
        data = json.loads(base64.urlsafe_b64decode(value + "=" * (-len(value) % 4)))
    except (binascii.Error, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    return token_prefill(data.get("name"), data.get("description"), data.get("days"))


def oauth_enabled() -> bool:
    return bool(config.oauth.client_id)


# OAuth error codes are short lowercase identifiers (RFC 6749 4.1.2.1);
# anything else is attacker-chosen text that must not reach the logs.
OAUTH_ERROR_CODE = re.compile(r"[a-z_]{1,64}")


def oauth_failure(request: Request, status_code: int, message: str) -> HTMLResponse:
    response = error_page(request, status_code, message)
    delete_cookie(response, OAUTH_STATE_COOKIE)
    delete_cookie(response, OAUTH_VERIFIER_COOKIE)
    delete_cookie(response, OAUTH_LINK_COOKIE)
    return response


@app.get("/login")
@limiter.limit(RATE_LIMITS.pages)
async def login(request: Request):
    if not oauth_enabled():
        raise HTTPException(status_code=404, detail="Sign-in through an identity provider is not configured")
    # Random state (login CSRF) and PKCE verifier (code interception), both
    # kept in short-lived cookies until the callback.
    state = _secrets.token_hex(16)
    verifier = new_pkce_verifier()
    response = RedirectResponse(get_oauth_login_url(state, pkce_challenge(verifier)))
    set_cookie(response, OAUTH_STATE_COOKIE, state, max_age=300)
    set_cookie(response, OAUTH_VERIFIER_COOKIE, verifier, max_age=300)
    delete_cookie(response, OAUTH_LINK_COOKIE)
    return response


@app.post("/account/logins/link")
@limiter.limit(RATE_LIMITS.session, key_func=user_or_ip)
async def start_linking_login(request: Request, user: User = Depends(get_current_user)):
    """Start a sign-in with another identity, to link it to this account.
    Returns the provider URL; the page navigates there."""
    if not oauth_enabled() or config.oauth.max_linked_logins == 0:
        raise HTTPException(status_code=404, detail="Linking logins is not enabled")
    state = _secrets.token_hex(16)
    verifier = new_pkce_verifier()
    # prompt=login: the provider should ask again rather than reuse the
    # identity it is signed in with.
    response = JSONResponse({"url": get_oauth_login_url(state, pkce_challenge(verifier), prompt="login")})
    set_cookie(response, OAUTH_STATE_COOKIE, state, max_age=300)
    set_cookie(response, OAUTH_VERIFIER_COOKIE, verifier, max_age=300)
    set_cookie(response, OAUTH_LINK_COOKIE, user.id, max_age=300)
    return response


@app.delete("/account/logins/{login_id}")
@limiter.limit(RATE_LIMITS.session, key_func=user_or_ip)
async def remove_linked_login(
    request: Request,
    login_id: ResourceId,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    user = await unlink_login(db, user, login_id)
    # Every session ended; this one continues with a fresh cookie.
    administrator = await is_administrator(db, user)
    response = JSONResponse({"detail": "Login unlinked"})
    set_cookie(response, SESSION_COOKIE, create_session_token(user, administrator),
               max_age=session_lifetime_seconds(user, administrator))
    return response


async def finish_linking_login(request: Request, code: str, verifier: str, db: AsyncSession):
    try:
        user = await get_current_user(request, db)
    except HTTPException:
        return oauth_failure(request, 401, "Your session ended before the login was linked. Sign in and try again.")
    if not secure_equals(user.id, request.cookies.get(OAUTH_LINK_COOKIE, "")):
        return oauth_failure(request, 400, "This link attempt was started in another session. Please try again.")
    try:
        userinfo = await get_unity_userinfo(code, verifier)
        await link_login(db, user, userinfo)
    except HTTPException as exc:
        message = exc.detail if exc.status_code in (403, 409, 503) else "The login could not be linked. Please try again."
        return oauth_failure(request, exc.status_code, message)
    response = RedirectResponse(url="/dashboard#logins", status_code=303)
    delete_cookie(response, OAUTH_STATE_COOKIE)
    delete_cookie(response, OAUTH_VERIFIER_COOKIE)
    delete_cookie(response, OAUTH_LINK_COOKIE)
    return response


@app.get("/oauth/openid/callback")
@limiter.limit(RATE_LIMITS.oauth_callback)
async def openid_callback(request: Request, code: str | None = None, state: str | None = None, error: str | None = None, db: AsyncSession = Depends(get_db)):
    if not oauth_enabled():
        raise HTTPException(status_code=404, detail="Not Found")
    if error:
        _audit.warning("action=oauth_authorization_failed error=%s",
                       error if OAUTH_ERROR_CODE.fullmatch(error) else "unrecognized")
        return oauth_failure(request, 400, "Sign-in was cancelled or refused by the identity provider.")

    # Verify OAuth state to prevent login CSRF
    cookie_state = request.cookies.get(OAUTH_STATE_COOKIE)
    verifier = request.cookies.get(OAUTH_VERIFIER_COOKIE)
    if not state or not cookie_state or not verifier or not secure_equals(state, cookie_state):
        return oauth_failure(request, 400, "This sign-in attempt expired or was started in another window. Please sign in again.")

    if not code:
        return oauth_failure(request, 400, "The identity provider did not return an authorization code. Please sign in again.")

    if request.cookies.get(OAUTH_LINK_COOKIE):
        return await finish_linking_login(request, code, verifier, db)

    try:
        userinfo = await get_unity_userinfo(code, verifier)
        user = await get_or_create_user(userinfo, db)
    except HTTPException as exc:
        message = exc.detail if exc.status_code in (403, 503) else "Sign-in could not be completed. Please try again."
        return oauth_failure(request, exc.status_code, message)
    _audit.info("user=%s action=login method=oauth", user.id)
    await claim_invitations(db, user)
    await claim_course_tokens(db, user)

    response = RedirectResponse(url=after_sign_in(request), status_code=303)
    delete_cookie(response, COURSE_JOIN_COOKIE)
    delete_cookie(response, TOKEN_PREFILL_COOKIE)
    delete_cookie(response, KEY_REQUEST_COOKIE)
    administrator = await is_administrator(db, user)
    set_cookie(response, SESSION_COOKIE, create_session_token(user, administrator),
               max_age=session_lifetime_seconds(user, administrator))
    delete_cookie(response, OAUTH_STATE_COOKIE)
    delete_cookie(response, OAUTH_VERIFIER_COOKIE)
    return response


@app.get("/dashboard", response_class=HTMLResponse)
@limiter.limit(RATE_LIMITS.pages, key_func=user_or_ip)
async def dashboard(
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    prefill: str | None = None,
    name: str | None = None,
    description: str | None = None,
    days: str | None = None,
):
    result = await db.execute(
        select(Token)
        .options(joinedload(Token.application), joinedload(Token.course))
        .where(manageable_by(user))
        .order_by(Token.created_at.desc())
    )
    user_tokens = result.scalars().all()
    memberships = (await db.execute(application_query_for(user).order_by(Application.name))).all()
    applications = [application for application, _ in memberships]
    application_roles = {application.id: membership.role for application, membership in memberships}
    application_tokens = Counter(t.application_id for t in user_tokens if t.application_id)
    prefilled = token_prefill(name, description, days) if prefill else None
    same_name = await key_requests.same_name_tokens(db, user, prefilled["name"]) if prefilled and prefilled["name"] else []

    requested = await requested_course(db, user.id, lock=False) if user.teacher_requested_at else None
    return templates.TemplateResponse(request, "dashboard.html", {
        "app_name": config.app.name,
            "api_url": config.app.api_url,
            "user": user,
            "is_administrator": await is_administrator(db, user),
            "can_teach": await can_teach(db, user),
            "roles": await role_names(db, user),
            "tokens": user_tokens,
            "applications": applications,
            "application_roles": application_roles,
            "application_tokens": application_tokens,
            "token_default_expiration_days": config.tokens.default_expiration_days,
            "token_max_expiration_days": config.tokens.max_expiration_days,
            "courses": config.courses,
            "blablador_test_url": config.token_test_url,
            "course_mail": config.courses.enabled and config.smtp.enabled,
            "login_name": config.login.name,
            "token_prefill": prefilled,
            "same_name_tokens": same_name,
            "teacher_request_course": requested,
            "linked_logins": await linked_logins_of(db, user),
            "can_link_logins": oauth_enabled() and config.oauth.max_linked_logins > 0,
            "max_linked_logins": config.oauth.max_linked_logins,
            "teacher_request_last_day": (requested.ends_at - timedelta(days=1)).date() if requested else None,
        }
    )


@app.get("/tokens/new")
@limiter.limit(RATE_LIMITS.pages, key_func=user_or_ip)
async def new_token_link(
    request: Request,
    name: str | None = None,
    description: str | None = None,
    days: str | None = None,
    db: AsyncSession = Depends(get_db),
):
    """A link that opens the Create New Token form filled in (apps send
    people here). Signed-out visitors sign in first and come back to it."""
    prefill = token_prefill(name, description, days) or token_prefill("", "", None)
    try:
        await get_current_user(request, db)
    except HTTPException as exc:
        if exc.status_code != 302:
            raise
        response = RedirectResponse(url="/", status_code=303)
        set_cookie(response, TOKEN_PREFILL_COOKIE, prefill_cookie_value(prefill),
                   max_age=TOKEN_PREFILL_COOKIE_SECONDS)
        return response
    response = RedirectResponse(url=prefilled_dashboard(prefill), status_code=303)
    delete_cookie(response, TOKEN_PREFILL_COOKIE)
    return response


def form_csrf_valid(request: Request, submitted: str) -> bool:
    """Check a csrf_token form field against the cookie (for FORM_CSRF_PATHS)."""
    cookie_token = request.cookies.get(CSRF_COOKIE)
    return bool(cookie_token) and secure_equals(submitted, cookie_token)


async def render_admin_tokens(request: Request, admin: User, db: AsyncSession, tokens: list[Token],
                              searched: bool, total: int, page: int = 1, has_next: bool = False,
                              search_query: str = ""):
    orphaned = (await db.execute(orphaned_query())).scalars().all()
    return templates.TemplateResponse(request, "admin.html", {
        "app_name": config.app.name,
        "version": __version__,
        "user": admin,
        "orphaned_applications": orphaned,
        "tokens_with_users": [{"token": t, "user": t.reported_user} for t in tokens],
        "searched": searched,
        "total": total,
        "page": page,
        "has_next": has_next,
        "search_query": search_query,
        "csrf_token": request.state.csrf_token,
        "login_name": config.login.name,
        "local_enabled": config.local.enabled,
        "teacher_role_grace_days": config.courses.teacher_role_grace_days,
        "smtp_enabled": config.smtp.enabled,
        "courses_enabled": config.courses.enabled,
    })


@app.get("/admin/tokens", response_class=HTMLResponse)
@limiter.limit(RATE_LIMITS.admin, key_func=user_or_ip)
async def admin_tokens(
    request: Request,
    page: int = Query(1, ge=1, le=1000000),
    admin: User = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db)
):
    page_size = config.admin_panel.token_page_size
    result = await db.execute(
        select(Token)
        .options(joinedload(Token.user), joinedload(Token.application), joinedload(Token.created_by))
        .order_by(Token.created_at.desc(), Token.id)
        .offset((page - 1) * page_size)
        .limit(page_size + 1)
    )
    found = list(result.scalars().all())
    _audit.info("admin=%s action=list_tokens page=%d", admin.id, page)
    return await render_admin_tokens(request, admin, db, found[:page_size], searched=False,
                               total=await count_rows(db, select(Token)),
                               page=page, has_next=len(found) > page_size)


@app.post("/admin/tokens/search", response_class=HTMLResponse)
@limiter.limit(RATE_LIMITS.admin, key_func=user_or_ip)
async def admin_token_search(
    request: Request,
    token: str = Form(..., max_length=256),
    csrf_token: str = Form(..., max_length=256),
    page: int = Form(1, ge=1, le=1000000),
    admin: User = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db)
):
    # A POST body keeps the plaintext token out of URLs, access logs,
    # proxy logs and browser history.
    if not form_csrf_valid(request, csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")
    query = token.strip()
    page_size = config.admin_panel.token_search_page_size
    term = query.lower()
    owner, creator = aliased(User), aliased(User)
    matching = (
        select(Token)
        .outerjoin(owner, Token.user_id == owner.id)
        .outerjoin(creator, Token.created_by_id == creator.id)
        .outerjoin(Application, Token.application_id == Application.id)
        .where(or_(
            Token.token_hash == hash_token(query),
            func.lower(Token.name).contains(term, autoescape=True),
            func.lower(Application.name).contains(term, autoescape=True),
            func.lower(owner.name).contains(term, autoescape=True),
            func.lower(owner.email).contains(term, autoescape=True),
            func.lower(creator.name).contains(term, autoescape=True),
            func.lower(creator.email).contains(term, autoescape=True),
        ))
    )
    result = await db.execute(
        matching
        .options(joinedload(Token.user), joinedload(Token.application), joinedload(Token.created_by))
        .order_by(Token.created_at.desc(), Token.id)
        .offset((page - 1) * page_size)
        .limit(page_size + 1)
    )
    found = list(result.unique().scalars().all())
    has_next = len(found) > page_size
    found = found[:page_size]
    _audit.info("admin=%s action=search_token page=%d matches=%d", admin.id, page, len(found))
    # The query is echoed only to page through many matches, never for a
    # single exact token-value hit.
    paged = page > 1 or has_next
    return await render_admin_tokens(request, admin, db, found, searched=True, page=page,
                                     total=await count_rows(db, matching),
                                     has_next=has_next, search_query=query if paged else "")


@app.post("/logout")
@limiter.limit(RATE_LIMITS.session, key_func=user_or_ip)
async def logout(request: Request, db: AsyncSession = Depends(get_db)):
    # Revoke the JWT so it can't be replayed after logout
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        try:
            payload = decode_access_token(token)
            await revoke_jwt(payload, db)
        except HTTPException as exc:
            if exc.status_code != 401:
                raise

    response = JSONResponse(status_code=200, content={"detail": "Logged out"})
    delete_cookie(response, SESSION_COOKIE)
    _audit.info("action=logout")
    return response


_account_logger = _logging.getLogger("token_generator.account")


@app.post("/account/delete")
@limiter.limit(RATE_LIMITS.account_delete, key_func=user_or_ip)
async def delete_my_account(
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Self-service account deletion: revokes all tokens, then removes the account.

    The user is logged out immediately.  A tombstone is written so the account
    cannot be recreated via OAuth until an admin explicitly re-creates it.
    """
    user = await lock_user_for_update(db, user.id, admin_membership=True)
    if user is None:
        raise HTTPException(status_code=401, detail="Account unavailable")
    if request.cookies.get(SESSION_COOKIE):
        user = await get_current_user(request, db)
    if await is_last_admin(db, user.id):
        raise HTTPException(status_code=400, detail="Cannot delete the last remaining admin")

    user_id = user.id
    identity = identity_reference(user=user)
    result = await db.execute(select(Token).where(Token.user_id == user.id))
    tokens = result.scalars().all()
    # 2. Write tombstone (blocks OAuth resurrection)
    record_deletion(db, user)
    await record_linked_deletions(db, user)
    orphaned = await orphan_applications_left_by(db, user)
    await close_courses_of(db, user, TEACHER_DELETED)

    # 3. Delete the user row (tokens via ORM cascade, revoked_jwts via FK)
    await db.delete(user)

    try:
        await db.commit()
    except Exception as exc:
        await db.rollback()
        _account_logger.error("user=%s action=account_deletion_failed error_type=%s", user_id, type(exc).__name__)
        raise HTTPException(status_code=500, detail="Failed to delete account")

    # 4. Log deletion (safe — only internal IDs, no secrets)
    _account_logger.info(
        "user=%s action=account_deleted identity=%s token_count=%d",
        user_id,
        identity,
        len(tokens),
    )
    await notify_orphaned(db, orphaned)

    # 5. Sessions of a deleted user are rejected because the user lookup
    # fails; just clear the cookie.
    response = JSONResponse(
        status_code=200,
        content={"detail": "Account deleted. All tokens have been revoked."},
    )
    delete_cookie(response, SESSION_COOKIE)
    return response


def login_page(request: Request, error: str | None, status_code: int = 200,
               headers: Mapping[str, str] | None = None) -> HTMLResponse:
    response = templates.TemplateResponse(request, "login_local.html", {
        "app_name": config.app.name,
        "csrf_token": request.state.csrf_token,
        "error": error,
    }, status_code=status_code, headers=headers)
    # Safe-method responses set the CSRF cookie; a form re-rendered after a
    # POST must as well, or a visitor whose cookie expired could never retry.
    if not request.cookies.get(CSRF_COOKIE):
        set_cookie(response, CSRF_COOKIE, request.state.csrf_token)
    return response


@app.get("/login/local", response_class=HTMLResponse)
@limiter.limit(RATE_LIMITS.pages)
async def login_local_form(request: Request):
    if not config.local.enabled:
        raise HTTPException(status_code=404, detail="Local login disabled")
    return login_page(request, None)


@app.post("/login/local")
@limiter.limit(RATE_LIMITS.local_login)
async def login_local(
    request: Request,
    email: str = Form(..., max_length=255),
    password: str = Form(..., max_length=128),
    csrf_token: str = Form(..., max_length=256),
    db: AsyncSession = Depends(get_db)
):
    if not config.local.enabled:
        raise HTTPException(status_code=404, detail="Local login disabled")

    if not form_csrf_valid(request, csrf_token):
        return login_page(request, "Your sign-in form expired. Please try again.", 403)

    try:
        await enforce_account_login_limit(email)
    except HTTPException as exc:
        if exc.status_code == 429:
            return login_page(request, "Too many sign-in attempts for this account. Wait a minute and try again.",
                              429, headers=exc.headers)
        return login_page(request, "Sign-in is temporarily unavailable. Please try again later.", exc.status_code)
    user = await authenticate_local_user(email, password, db)
    if not user:
        _audit.warning("action=login_failed method=local client=%s",
                       loggable_address(request.client.host if request.client else None))
        return login_page(request, "Invalid email or password", 401)

    _audit.info("user=%s action=login method=local", user.id)
    if not user.email_verified:
        # Local accounts' emails are set by an admin.
        user.email_verified = True
        await db.commit()
    await claim_invitations(db, user)
    await claim_course_tokens(db, user)
    response = RedirectResponse(url=after_sign_in(request), status_code=303)
    delete_cookie(response, COURSE_JOIN_COOKIE)
    delete_cookie(response, TOKEN_PREFILL_COOKIE)
    delete_cookie(response, KEY_REQUEST_COOKIE)
    administrator = await is_administrator(db, user)
    set_cookie(response, SESSION_COOKIE, create_session_token(user, administrator),
               max_age=session_lifetime_seconds(user, administrator))
    return response


COURSE_JOIN_COOKIE_SECONDS = 900


@app.get("/courses/join/{code}", response_class=HTMLResponse)
@limiter.limit(RATE_LIMITS.pages, key_func=user_or_ip)
async def course_join_page(
    request: Request,
    code: str = FastAPIPath(..., max_length=128),
    db: AsyncSession = Depends(get_db),
):
    """The course's shared link."""
    return await course_page(request, "join", code, db)


@app.get("/courses/invite/{code}", response_class=HTMLResponse)
@limiter.limit(RATE_LIMITS.pages, key_func=user_or_ip)
async def course_invitation_page(
    request: Request,
    code: str = FastAPIPath(..., max_length=128),
    db: AsyncSession = Depends(get_db),
):
    """A student's personal, single-use invitation link."""
    return await course_page(request, "invite", code, db)


async def course_page(request: Request, kind: str, code: str, db: AsyncSession):
    """Shows the course; the token is issued by a separate POST, so link
    previews and prefetching never use up a link. The shared link needs a
    signed-in account (signed-out visitors sign in first and come back);
    a mailed invitation needs none."""
    if not config.courses.enabled:
        raise HTTPException(status_code=404, detail="Courses are not enabled")
    user = None
    if kind == "join":
        try:
            user = await get_current_user(request, db)
        except HTTPException as exc:
            if exc.status_code != 302:
                raise
            response = RedirectResponse(url="/", status_code=303)
            if is_join_code(code):
                set_cookie(response, COURSE_JOIN_COOKIE, f"{kind}-{code}", max_age=COURSE_JOIN_COOKIE_SECONDS)
            return response
    if kind == "invite":
        _, course = await courses.invitation_for_code(db, code)
        problem = courses.join_problem(course, -1 if course else 0)
    else:
        course = await courses.course_for_code(db, code)
        reserved = await open_invitation_count(db, course.id) if course else 0
        problem = courses.join_problem(course, reserved)
    response = templates.TemplateResponse(request, "course_join.html", {
        "app_name": config.app.name,
        "user": user,
        "course": course,
        "problem": problem,
        "join_path": f"/courses/{kind}/{code}" if problem is None else "",
        "invited": kind == "invite",
        "blablador_test_url": config.token_test_url,
    }, status_code=200 if problem is None else (404 if course is None else 410))
    delete_cookie(response, COURSE_JOIN_COOKIE)
    return response


app.mount("/static", StaticFiles(directory=APP_DIR / "static"), name="static")

# Register API routers
app.include_router(tokens.router)
app.include_router(validate.router)
app.include_router(validate.user_router)
app.include_router(applications.router)
app.include_router(courses.router)
app.include_router(admin.router)
app.include_router(roles.router)
app.include_router(rates.router)
app.include_router(gateway.router)
app.include_router(key_requests.api_router)
app.include_router(key_requests.page_router)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host=config.app.host, port=config.app.port, access_log=False, ws="none", server_header=False)
