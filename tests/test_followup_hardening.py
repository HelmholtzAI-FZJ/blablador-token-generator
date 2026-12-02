"""Hardening from the 2026-11-28 follow-up audit (APP-02, APP-03, AUTH-01, AUTH-02, AUTH-04)."""
from datetime import datetime, timezone

import pytest
from fastapi import HTTPException
from starlette.requests import Request

import app.admission as admission
import app.auth as auth
import app.main as main
from app.api.applications import remove_member
from app.api.tokens import revoke_all_tokens, rotate_token
from app.api.validate import validate_token
from app.config import RateLimitConfig, get_config
from app.cookies import SESSION_COOKIE
from app.tombstones import record_deletion
from tests.test_applications import add, make_application, make_application_token, make_user, members_of, request


async def is_valid(db, plain: str) -> bool:
    try:
        return (await validate_token.__wrapped__(request(), plain, db)).valid
    except HTTPException:
        return False


@pytest.mark.asyncio
async def test_removing_a_member_can_revoke_the_tokens_they_hold(test_db, test_user):
    application = await make_application(test_db, test_user)
    colleague = await make_user(test_db, "holder@example.com")
    await add(test_db, test_user, application.id, "holder@example.com")
    theirs = await make_application_token(test_db, colleague, application.id)
    mine = await make_application_token(test_db, test_user, application.id)
    other = await make_application_token(test_db, test_user, application.id)
    await test_db.refresh(colleague)
    rotated = await rotate_token.__wrapped__(request(), other.id, None, colleague, test_db)

    row = next(m for m in await members_of(test_db, test_user, application.id) if not m.you)
    await test_db.refresh(test_user)
    result = await remove_member.__wrapped__(request(), application.id, row.id, test_user, test_db,
                                             revoke_tokens=True)

    assert result["tokens_revoked"] == 2
    assert not await is_valid(test_db, theirs.token)
    assert not await is_valid(test_db, rotated.token)
    assert await is_valid(test_db, mine.token)


@pytest.mark.asyncio
async def test_removing_a_member_keeps_tokens_by_default(test_db, test_user):
    application = await make_application(test_db, test_user)
    colleague = await make_user(test_db, "keeper@example.com")
    await add(test_db, test_user, application.id, "keeper@example.com")
    theirs = await make_application_token(test_db, colleague, application.id)
    row = next(m for m in await members_of(test_db, test_user, application.id) if not m.you)
    await test_db.refresh(test_user)
    result = await remove_member.__wrapped__(request(), application.id, row.id, test_user, test_db)
    assert result["tokens_revoked"] == 0
    assert await is_valid(test_db, theirs.token)


@pytest.mark.asyncio
async def test_revoke_all_reports_and_optionally_revokes_application_tokens(test_db, test_user, test_token):
    application = await make_application(test_db, test_user)
    shared = await make_application_token(test_db, test_user, application.id)
    await test_db.refresh(test_user)
    result = await revoke_all_tokens.__wrapped__(request(), test_user, test_db)
    assert result["tokens_revoked"] == 1 and result["application_tokens_active"] == 1
    assert await is_valid(test_db, shared.token)

    await test_db.refresh(test_user)
    result = await revoke_all_tokens.__wrapped__(request(), test_user, test_db, include_applications=True)
    assert result["tokens_revoked"] == 1 and result["application_tokens_active"] == 0
    assert not await is_valid(test_db, shared.token)


@pytest.mark.parametrize("is_admin, setting", [(True, "admin_jwt_expiration_hours"), (False, "jwt_expiration_hours")])
def test_session_cookie_lives_as_long_as_the_session(test_user, is_admin, setting):
    test_user.is_admin = is_admin
    seconds = auth.session_lifetime_seconds(test_user)
    assert seconds == getattr(get_config().app, setting) * 3600
    payload = auth.decode_access_token(auth.create_session_token(test_user))
    remaining = payload["exp"] - datetime.now(timezone.utc).timestamp()
    assert seconds - 60 < remaining <= seconds
    source = open(main.__file__).read()
    assert "jwt_expiration_hours * 3600" not in source
    assert source.count("max_age=session_lifetime_seconds(user, administrator)") == 2


@pytest.mark.asyncio
async def test_deleted_account_response_clears_the_session_cookie(test_db, test_user):
    token = auth.create_session_token(test_user)
    record_deletion(test_db, test_user)
    await test_db.commit()
    page = Request({"type": "http", "method": "GET", "path": "/dashboard", "query_string": b"",
                    "headers": [(b"cookie", f"{SESSION_COOKIE}={token}".encode()), (b"accept", b"text/html")],
                    "client": ("127.0.0.91", 1)})
    with pytest.raises(HTTPException) as failure:
        await auth.get_current_user(page, test_db)
    assert failure.value.status_code == 403
    response = await main.http_exception_handler(page, failure.value)
    assert response.status_code == 403
    cleared = [h for h in response.headers.getlist("set-cookie") if h.startswith(f"{SESSION_COOKIE}=")]
    assert cleared and "Max-Age=0" in cleared[0]


@pytest.mark.asyncio
async def test_other_errors_keep_the_session_cookie(test_db):
    page = Request({"type": "http", "method": "GET", "path": "/x", "query_string": b"",
                    "headers": [], "client": ("127.0.0.92", 1)})
    response = await main.http_exception_handler(page, HTTPException(status_code=403, detail="no"))
    assert not response.headers.getlist("set-cookie")


@pytest.mark.asyncio
async def test_sustained_per_account_login_window(monkeypatch):
    limits = get_config().rate_limits
    monkeypatch.setattr(limits, "local_login_account", "100/minute")
    monkeypatch.setattr(limits, "local_login_account_sustained", "3/hour")
    email = "sustained-window@example.org"
    for _ in range(3):
        await admission.enforce_account_login_limit(email)
    with pytest.raises(HTTPException) as failure:
        await admission.enforce_account_login_limit(email)
    assert failure.value.status_code == 429
    assert failure.value.headers["Retry-After"] == "3600"
    await admission.enforce_account_login_limit("another-account@example.org")


def test_sustained_window_is_validated():
    assert RateLimitConfig().local_login_account_sustained == "30/hour"
    with pytest.raises(ValueError):
        RateLimitConfig(local_login_account_sustained="0/hour")
