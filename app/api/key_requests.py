"""The key hand-off: an app gets a new API key without copy and paste.

Modelled on the OAuth device flow (RFC 8628). The app starts a request and
gets a secret request id and a short user code; the user approves the code
in the browser; the app polls with the request id and collects the key
once. Only the request id's SHA-256 is stored, and the new key's value is
kept encrypted (AES-GCM, key derived from the app's secret_key) only until
the app collects it.
"""
import base64
import hashlib
import logging
import re
import secrets
from datetime import datetime, timedelta
from pathlib import Path
from typing import Annotated

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi import Path as FastAPIPath
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field
from sqlalchemy import delete, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.tokens import (
    TOKEN_DESCRIPTION_MAX_LENGTH, TOKEN_NAME_MAX_LENGTH, TOKEN_WRITE_LIMIT, CreateTokenRequest, issue_token,
    lock_token_owner,
)
from app.auth import get_current_user
from app.clients import loggable_address
from app.config import get_config
from app.cookies import CSRF_COOKIE, KEY_REQUEST_COOKIE, delete_cookie, set_cookie
from app.database import get_db
from app.models import KeyRequest, Token, User
from app.rate_limit import RATE_LIMITS, limiter, user_or_ip
from app.timeutil import isoformat_utc, utcnow
from app.validation import without_unsafe_characters

api_router = APIRouter(prefix="/api/v1/key-requests", tags=["key-requests"])
page_router = APIRouter(prefix="/key-requests", tags=["key-requests"])
logger = logging.getLogger("token_generator.audit")
templates = Jinja2Templates(directory=Path(__file__).resolve().parent.parent / "templates")

REQUEST_SECONDS = 600
POLL_INTERVAL_SECONDS = 2
# Network jitter can bring two polls a little closer than the interval.
POLL_SLACK_SECONDS = 0.5
# Rows are deleted this long after they expire.
KEEP_EXPIRED = timedelta(days=1)
KEY_REQUEST_COOKIE_SECONDS = 900
# No 0/O, 1/I/L: the code is read off one screen and compared with another.
USER_CODE_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"
USER_CODE_LENGTH = 8
_USER_CODE = re.compile(f"[{USER_CODE_ALPHABET}]{{{USER_CODE_LENGTH}}}")
# Only the apps' own scheme, so the "Back to the app" button can never lead
# to a web page; nothing is ever added to it.
_RETURN_URL = re.compile(r"blablador:[A-Za-z0-9/._~-]{0,180}")
RETURN_URL_MAX_LENGTH = 200
# The approve and deny forms check their csrf_token field themselves.
FORM_PATH = re.compile(r"/key-requests/[A-Za-z0-9-]{1,16}/(approve|deny)")

STATUS_PENDING = "pending"
STATUS_APPROVED = "approved"
STATUS_DENIED = "denied"
STATUS_COLLECTED = "collected"


# Codes, ids and the sealed value


def new_user_code() -> str:
    return "".join(secrets.choice(USER_CODE_ALPHABET) for _ in range(USER_CODE_LENGTH))


def normalize_user_code(value: str | None) -> str | None:
    """WDJB-MJHT, wdjbmjht and WDJB MJHT all mean WDJBMJHT."""
    if not isinstance(value, str) or len(value) > 16:
        return None
    code = value.replace("-", "").replace(" ", "").upper()
    return code if _USER_CODE.fullmatch(code) else None


def display_code(code: str) -> str:
    return f"{code[:4]}-{code[4:]}"


def request_hash(request_id: str) -> str:
    return hashlib.sha256(request_id.encode()).hexdigest()


def _sealing_key() -> bytes:
    return HKDF(
        algorithm=hashes.SHA256(), length=32, salt=None, info=b"token-generator key-request token v1",
    ).derive(get_config().app.secret_key.encode())


def seal(token: str, key_request_id: str) -> str:
    nonce = secrets.token_bytes(12)
    sealed = AESGCM(_sealing_key()).encrypt(nonce, token.encode(), key_request_id.encode())
    return base64.urlsafe_b64encode(nonce + sealed).decode()


def unseal(value: str, key_request_id: str) -> str | None:
    try:
        data = base64.urlsafe_b64decode(value)
        return AESGCM(_sealing_key()).decrypt(data[:12], data[12:], key_request_id.encode()).decode()
    except (InvalidTag, ValueError):
        return None


def clean_text(value: str | None, max_length: int) -> str:
    if not isinstance(value, str):
        return ""
    return without_unsafe_characters(value[:max_length * 2]).strip()[:max_length]


def clean_return_url(value: str | None) -> str | None:
    return value if isinstance(value, str) and _RETURN_URL.fullmatch(value) else None


def clamp_days(days: int | None) -> int:
    tokens = get_config().tokens
    return min(max(days if days is not None else tokens.default_expiration_days, 1), tokens.max_expiration_days)


def approve_url(code: str) -> str:
    return f"{get_config().app.api_url.rstrip('/')}/key-requests/{display_code(code)}"


async def tidy(db: AsyncSession) -> None:
    """Revoke keys approved but never collected, wipe their sealed values,
    and delete requests a day after they expired."""
    now = utcnow()
    stale = (await db.execute(
        select(KeyRequest).where(KeyRequest.expires_at <= now, KeyRequest.sealed_token.is_not(None))
    )).scalars().all()
    for key_request in stale:
        key_request.sealed_token = None
        if key_request.token_id:
            revoked = await db.execute(
                update(Token).where(Token.id == key_request.token_id, Token.revoked_at.is_(None))
                .values(revoked_at=now).execution_options(synchronize_session=False)
            )
            if revoked.rowcount:
                logger.info("user=%s action=revoke_token token_id=%s reason=key_request_not_collected",
                            key_request.user_id, key_request.token_id)
    await db.execute(delete(KeyRequest).where(KeyRequest.expires_at < now - KEEP_EXPIRED))
    await db.commit()


async def same_name_tokens(db: AsyncSession, user: User, name: str, exclude: str | None = None) -> list[Token]:
    """The user's active personal tokens called exactly this: most likely
    the same device, set up again."""
    now = utcnow()
    query = select(Token).where(
        Token.user_id == user.id, Token.application_id.is_(None), Token.course_id.is_(None),
        Token.revoked_at.is_(None), or_(Token.expires_at.is_(None), Token.expires_at > now),
        Token.name == name,
    ).order_by(Token.created_at)
    if exclude:
        query = query.where(Token.id != exclude)
    return list((await db.execute(query)).scalars().all())


# The app: start and poll


class StartRequest(BaseModel):
    name: str = Field(max_length=TOKEN_NAME_MAX_LENGTH * 4)
    description: str | None = Field(None, max_length=TOKEN_DESCRIPTION_MAX_LENGTH * 4)
    days: int | None = None
    return_url: str | None = Field(None, max_length=2048)


class StartResponse(BaseModel):
    request_id: str
    user_code: str
    approve_url: str
    expires_in: int
    interval: int


class PollRequest(BaseModel):
    request_id: Annotated[str, Field(min_length=1, max_length=128)]


@api_router.post("", status_code=201, response_model=StartResponse)
@limiter.limit(RATE_LIMITS.key_request_start)
async def start_key_request(request: Request, body: StartRequest, db: AsyncSession = Depends(get_db)):
    name = clean_text(body.name, TOKEN_NAME_MAX_LENGTH)
    if not name:
        raise HTTPException(status_code=422, detail="A name is required")
    description = clean_text(body.description, TOKEN_DESCRIPTION_MAX_LENGTH) or None
    days = clamp_days(body.days)
    await tidy(db)
    request_id = secrets.token_urlsafe(32)
    for _ in range(5):
        code = new_user_code()
        key_request = KeyRequest(
            request_hash=request_hash(request_id), user_code=code, name=name, description=description,
            days=days, return_url=clean_return_url(body.return_url),
            status=STATUS_PENDING, expires_at=utcnow() + timedelta(seconds=REQUEST_SECONDS),
        )
        db.add(key_request)
        try:
            await db.commit()
            break
        except IntegrityError:
            await db.rollback()
    else:
        raise HTTPException(status_code=503, detail="Try again")
    logger.info("action=key_request_started key_request_id=%s client=%s", key_request.id,
                loggable_address(request.client.host if request.client else None))
    return StartResponse(request_id=request_id, user_code=display_code(code), approve_url=approve_url(code),
                         expires_in=REQUEST_SECONDS, interval=POLL_INTERVAL_SECONDS)


def status_answer(status: str, **extra) -> JSONResponse:
    return JSONResponse({"status": status, **extra}, headers={"Cache-Control": "no-store"})


@api_router.post("/poll")
@limiter.limit(RATE_LIMITS.key_request_poll)
async def poll_key_request(request: Request, body: PollRequest, db: AsyncSession = Depends(get_db)):
    now = utcnow()
    key_request = (await db.execute(
        select(KeyRequest).where(KeyRequest.request_hash == request_hash(body.request_id))
    )).scalar_one_or_none()
    if key_request is None:
        return status_answer("expired")
    paced = await db.execute(
        update(KeyRequest)
        .where(KeyRequest.id == key_request.id, or_(
            KeyRequest.last_polled_at.is_(None),
            KeyRequest.last_polled_at <= now - timedelta(seconds=POLL_INTERVAL_SECONDS - POLL_SLACK_SECONDS)))
        .values(last_polled_at=now)
        .execution_options(synchronize_session=False)
    )
    await db.commit()
    if paced.rowcount != 1:
        return JSONResponse(status_code=429, content={"detail": "Polling too fast"},
                            headers={"Retry-After": str(POLL_INTERVAL_SECONDS)})
    expired = key_request.expires_at <= now
    if key_request.status == STATUS_DENIED:
        return status_answer("denied")
    if key_request.status == STATUS_COLLECTED or expired:
        return status_answer("expired")
    if key_request.status != STATUS_APPROVED or key_request.sealed_token is None:
        # Pending, or approved a moment ago and still being sealed.
        return status_answer("pending")
    token = unseal(key_request.sealed_token, key_request.id)
    # Whoever moves it from approved to collected gets the key: exactly once.
    claimed = await db.execute(
        update(KeyRequest)
        .where(KeyRequest.id == key_request.id, KeyRequest.status == STATUS_APPROVED,
               KeyRequest.sealed_token.is_not(None))
        .values(status=STATUS_COLLECTED, sealed_token=None)
        .execution_options(synchronize_session=False)
    )
    await db.commit()
    if claimed.rowcount != 1:
        return status_answer("expired")
    if token is None:
        logger.error("action=key_request_unseal_failed key_request_id=%s", key_request.id)
        return status_answer("expired")
    issued = await db.get(Token, key_request.token_id) if key_request.token_id else None
    logger.info("user=%s action=key_request_collected key_request_id=%s token_id=%s",
                key_request.user_id, key_request.id, key_request.token_id)
    return status_answer("approved", token=token, name=key_request.name,
                         expires_at=isoformat_utc(issued.expires_at) if issued else None)


# The user: approve or deny in the browser


def problem_of(key_request: KeyRequest | None) -> str | None:
    if key_request is None:
        return "This request does not exist. Start again from the app."
    if key_request.status != STATUS_PENDING or key_request.expires_at <= utcnow():
        return "This request has expired or was already answered. Start again from the app."
    return None


def page(request: Request, state: str, status_code: int = 200, **context) -> HTMLResponse:
    return templates.TemplateResponse(request, "key_request.html", {
        "app_name": get_config().app.name, "state": state, **context,
    }, status_code=status_code, headers={"Cache-Control": "no-store"})


def problem_page(request: Request, message: str, status_code: int = 410) -> HTMLResponse:
    return page(request, "problem", status_code, message=message)


def form_csrf_valid(request: Request, submitted: str) -> bool:
    cookie = request.cookies.get(CSRF_COOKIE)
    return bool(cookie) and secrets.compare_digest(submitted.encode(), cookie.encode())


def day(value: datetime | None) -> str:
    return value.strftime("%Y-%m-%d") if value else "never"


async def signed_in_user(request: Request, db: AsyncSession) -> User | None:
    try:
        return await get_current_user(request, db)
    except HTTPException as exc:
        if exc.status_code != 302:
            raise
        return None


@page_router.get("/{code}", response_class=HTMLResponse)
@limiter.limit(RATE_LIMITS.pages, key_func=user_or_ip)
async def key_request_page(
    request: Request, code: str = FastAPIPath(..., max_length=16), db: AsyncSession = Depends(get_db),
):
    normalized = normalize_user_code(code)
    user = await signed_in_user(request, db)
    if user is None:
        response = RedirectResponse(url="/", status_code=303)
        if normalized:
            set_cookie(response, KEY_REQUEST_COOKIE, normalized, max_age=KEY_REQUEST_COOKIE_SECONDS)
        return response
    key_request = None
    if normalized:
        key_request = (await db.execute(
            select(KeyRequest).where(KeyRequest.user_code == normalized)
        )).scalar_one_or_none()
    problem = problem_of(key_request)
    if problem:
        response = problem_page(request, problem, 404 if key_request is None else 410)
    else:
        same = await same_name_tokens(db, user, key_request.name)
        response = page(
            request, "ask", user=user, key_request=key_request, code=display_code(normalized),
            expires=day(utcnow() + timedelta(days=key_request.days)),
            same_name=[{"name": t.name, "created": day(t.created_at), "expires": day(t.expires_at)} for t in same],
            csrf_token=request.state.csrf_token,
        )
    delete_cookie(response, KEY_REQUEST_COOKIE)
    return response


async def answering_user(request: Request, code: str, csrf_token: str, db: AsyncSession):
    """The signed-in user and the code, or the response to send instead."""
    normalized = normalize_user_code(code)
    user = await signed_in_user(request, db)
    if user is None:
        return None, None, RedirectResponse(url=f"/key-requests/{code if normalized else ''}", status_code=303)
    if not form_csrf_valid(request, csrf_token):
        return None, None, problem_page(request, "This page expired. Open the link from the app again.", 403)
    if normalized is None:
        return None, None, problem_page(request, problem_of(None), 404)
    return user, normalized, None


@page_router.post("/{code}/approve", response_class=HTMLResponse)
@limiter.limit(TOKEN_WRITE_LIMIT, key_func=user_or_ip)
async def approve_key_request(
    request: Request,
    code: str = FastAPIPath(..., max_length=16),
    csrf_token: str = Form("", max_length=256),
    revoke_same_name: str | None = Form(None, max_length=8),
    db: AsyncSession = Depends(get_db),
):
    user, code, answer = await answering_user(request, code, csrf_token, db)
    if answer:
        return answer
    user = await lock_token_owner(request, user, db)
    now = utcnow()
    key_request = (await db.execute(
        select(KeyRequest).where(KeyRequest.user_code == code).with_for_update()
    )).scalar_one_or_none()
    problem = problem_of(key_request)
    if problem:
        await db.rollback()
        return problem_page(request, problem, 404 if key_request is None else 410)
    description, days = key_request.description, key_request.days
    key_request_id, name = key_request.id, key_request.name
    # Claimed in the same transaction that creates the token, so two
    # approvals cannot both make one.
    claimed = await db.execute(
        update(KeyRequest)
        .where(KeyRequest.id == key_request_id, KeyRequest.status == STATUS_PENDING, KeyRequest.expires_at > now)
        .values(status=STATUS_APPROVED, user_id=user.id, decided_at=now)
        .execution_options(synchronize_session=False)
    )
    if claimed.rowcount != 1:
        await db.rollback()
        return problem_page(request, "This request has expired or was already answered.")
    try:
        issued = await issue_token(CreateTokenRequest(
            name=name, description=description, expires_in_days=days), user, db)
    except HTTPException as exc:
        await db.rollback()
        return problem_page(request, str(exc.detail), exc.status_code)

    replaced = await same_name_tokens(db, user, name, exclude=issued.id) if revoke_same_name else []
    for token in replaced:
        token.revoked_at = now
    key_request = await db.get(KeyRequest, key_request_id, populate_existing=True)
    key_request.token_id = issued.id
    key_request.sealed_token = seal(issued.token, key_request_id)
    key_request.expires_at = utcnow() + timedelta(seconds=REQUEST_SECONDS)
    await db.commit()
    for token in replaced:
        logger.info("user=%s action=revoke_token token_id=%s reason=replaced_by_key_request", user.id, token.id)
    logger.info("user=%s action=key_request_approved key_request_id=%s token_id=%s replaced=%d",
                user.id, key_request_id, issued.id, len(replaced))
    return page(request, "approved", key_request=key_request, replaced=len(replaced),
                return_url=clean_return_url(key_request.return_url))


@page_router.post("/{code}/deny", response_class=HTMLResponse)
@limiter.limit(TOKEN_WRITE_LIMIT, key_func=user_or_ip)
async def deny_key_request(
    request: Request,
    code: str = FastAPIPath(..., max_length=16),
    csrf_token: str = Form("", max_length=256),
    db: AsyncSession = Depends(get_db),
):
    user, code, answer = await answering_user(request, code, csrf_token, db)
    if answer:
        return answer
    now = utcnow()
    key_request = (await db.execute(
        select(KeyRequest).where(KeyRequest.user_code == code)
    )).scalar_one_or_none()
    denied = await db.execute(
        update(KeyRequest)
        .where(KeyRequest.user_code == code, KeyRequest.status == STATUS_PENDING, KeyRequest.expires_at > now)
        .values(status=STATUS_DENIED, user_id=user.id, decided_at=now)
        .execution_options(synchronize_session=False)
    )
    await db.commit()
    if denied.rowcount != 1:
        return problem_page(request, problem_of(None) if key_request is None else
                            "This request has expired or was already answered.", 404 if key_request is None else 410)
    logger.info("user=%s action=key_request_denied key_request_id=%s", user.id, key_request.id)
    return page(request, "denied", key_request=key_request, return_url=clean_return_url(key_request.return_url))
