"""The key hand-off: an app starts a request, the user approves it in the
browser, the app collects the key once by polling."""
import asyncio
import hashlib
import re
from datetime import timedelta

import pytest
from sqlalchemy import select, update
from starlette.requests import Request

from app.api import key_requests as kr
from app.auth import hash_password
from app.config import get_config
from app.models import KeyRequest, Token, User
from app.timeutil import utcnow
from tests.test_courses import Session, fetch, new_client, run_sql, validate

START = "/api/v1/key-requests"
POLL = "/api/v1/key-requests/poll"


@pytest.fixture(scope="module", autouse=True)
def clean_database_afterwards():
    yield
    import os
    from app.database import build_engine
    from tests.conftest import drop_schema

    async def drop():
        engine = build_engine(os.environ["DATABASE_URL"])
        async with engine.begin() as conn:
            await drop_schema(conn)
        await engine.dispose()

    asyncio.run(drop())


@pytest.fixture
def client():
    with new_client() as test_client:
        yield test_client


def start(client, **body):
    client.cookies.clear()
    body.setdefault("name", "Blablador for Mac (Studio)")
    response = client.post(START, json=body)
    assert response.status_code == 201, response.text
    return response.json()


def poll(client, request_id):
    client.cookies.clear()
    return client.post(POLL, json={"request_id": request_id})


def unpace(client, request_id):
    """Forget the last poll, as if the interval had passed."""
    client.portal.call(run_sql, update(KeyRequest).where(
        KeyRequest.request_hash == hashlib.sha256(request_id.encode()).hexdigest()).values(last_polled_at=None))


def code_path(started) -> str:
    return started["approve_url"].removeprefix(get_config().app.api_url.rstrip("/"))


def answer(session: Session, started, action="approve", csrf="c", **form):
    """A plain HTML form post, as the browser sends it (no CSRF header)."""
    session._cookies()
    return session.client.post(f"{code_path(started)}/{action}", data={"csrf_token": csrf, **form},
                               follow_redirects=False)


def stored(client, started) -> KeyRequest:
    code = started["user_code"].replace("-", "")
    return client.portal.call(fetch, select(KeyRequest).where(KeyRequest.user_code == code))[0]


def personal_tokens(client, user_id):
    return client.portal.call(fetch, select(Token).where(Token.user_id == user_id).order_by(Token.created_at))


# Start


def test_start_answers_as_the_contract_says(client):
    started = start(client, description="API key for Blablador for Mac", days=365, return_url="blablador://key")
    assert set(started) == {"request_id", "user_code", "approve_url", "expires_in", "interval"}
    assert len(started["request_id"]) >= 43 and re.fullmatch(r"[A-Za-z0-9_-]+", started["request_id"])
    assert re.fullmatch(r"[2-9A-HJKMNP-Z]{4}-[2-9A-HJKMNP-Z]{4}", started["user_code"])
    assert started["approve_url"] == f"{get_config().app.api_url.rstrip('/')}/key-requests/{started['user_code']}"
    assert started["expires_in"] == 600 and started["interval"] == 2
    row = stored(client, started)
    assert row.request_hash == hashlib.sha256(started["request_id"].encode()).hexdigest()
    assert started["request_id"] not in (row.request_hash, row.user_code)
    assert row.status == "pending" and row.days == 365 and row.return_url == "blablador://key"
    assert timedelta(seconds=590) < row.expires_at - utcnow() <= timedelta(seconds=600)


def test_user_codes_avoid_ambiguous_characters():
    codes = "".join(kr.new_user_code() for _ in range(300))
    assert not set(codes) & set("01OIL") and len(set(codes)) == len(kr.USER_CODE_ALPHABET)
    assert kr.normalize_user_code("wdjb-mjht") == "WDJBMJHT"
    for bad in ("WDJB-MJH", "WDJB-MJH0", "WDJBMJHTX", "", None, "W" * 40):
        assert kr.normalize_user_code(bad) is None


@pytest.mark.parametrize("days, expected", [(None, "default"), (0, 1), (-3, 1), (7, 7), (100000, "max")])
def test_days_are_clamped(client, days, expected):
    tokens = get_config().tokens
    expected = {"default": tokens.default_expiration_days, "max": tokens.max_expiration_days}.get(expected, expected)
    body = {} if days is None else {"days": days}
    assert stored(client, start(client, **body)).days == expected


def test_text_is_cleaned_and_cut(client):
    row = stored(client, start(client, name=" Bla\u202e\x00dor " + "n" * 400, description="d" * 3000))
    assert row.name.startswith("Blador") and len(row.name) == 255
    assert len(row.description) == 1000


@pytest.mark.parametrize("body", [{}, {"name": ""}, {"name": "  \u202e "}, {"name": 5}, {"name": "x" * 2000},
                                  {"name": "A", "days": "many"}])
def test_bad_starts_are_refused(client, body):
    client.cookies.clear()
    assert client.post(START, json=body).status_code == 422


@pytest.mark.parametrize("url, kept", [
    ("blablador://key", True), ("blablador:key", True),
    ("https://evil.example/", False), ("javascript:alert(1)", False), ("BLABLADOR://key", False),
    ("blablador://key?token=x", False), ("blablador://key\n", False), ("blablador-x://key", False),
    ("//evil.example", False),
])
def test_return_url_only_the_apps_scheme(client, url, kept):
    assert stored(client, start(client, return_url=url)).return_url == (url if kept else None)


def test_start_needs_no_session_or_csrf(client):
    client.cookies.clear()
    assert client.post(START, json={"name": "A"}).status_code == 201
    # A stray session cookie changes nothing either.
    Session(client)._cookies()
    assert client.post(START, json={"name": "A"}).status_code == 201


def test_start_is_rate_limited_per_address(client):
    limit = int(get_config().rate_limits.key_request_start.split("/")[0])
    statuses = [client.post(START, json={"name": "A"}).status_code for _ in range(limit + 1)]
    assert statuses[:limit] == [201] * limit and statuses[-1] == 429
    with new_client() as other:
        assert other.post(START, json={"name": "A"}).status_code == 201


# Poll


def test_full_flow_pending_approved_collected_once(client):
    started = start(client, days=30, return_url="blablador://key")
    assert poll(client, started["request_id"]).json() == {"status": "pending"}
    user = Session(client)
    page = user.get(code_path(started))
    assert page.status_code == 200
    assert started["user_code"] in page.text and "Blablador for Mac (Studio) asks for a Blablador API key" in page.text
    assert 'name="csrf_token"' in page.text and "<script" not in page.text
    done = answer(user, started)
    assert done.status_code == 200, done.text
    assert "The key is on its way to <strong>Blablador for Mac (Studio)</strong>" in done.text
    assert 'href="blablador://key"' in done.text
    sealed = stored(client, started).sealed_token
    assert sealed and "blablador" not in sealed

    unpace(client, started["request_id"])
    collected = poll(client, started["request_id"])
    assert collected.status_code == 200 and collected.headers["cache-control"] == "no-store"
    body = collected.json()
    assert set(body) == {"status", "token", "name", "expires_at"}
    assert body["status"] == "approved" and body["name"] == "Blablador for Mac (Studio)"
    assert body["expires_at"].endswith("+00:00")
    assert validate(client, body["token"]).json()["valid"] is True
    tokens = personal_tokens(client, user.user_id)
    assert len(tokens) == 1 and tokens[0].name == "Blablador for Mac (Studio)"
    assert timedelta(days=29) < tokens[0].expires_at - utcnow() <= timedelta(days=30)
    row = stored(client, started)
    assert row.status == "collected" and row.sealed_token is None and row.token_id == tokens[0].id

    unpace(client, started["request_id"])
    assert poll(client, started["request_id"]).json() == {"status": "expired"}


def test_collection_is_exactly_once_under_concurrency(client, monkeypatch):
    started = start(client)
    answer(Session(client), started)
    unpace(client, started["request_id"])
    monkeypatch.setattr(kr, "POLL_INTERVAL_SECONDS", 0)
    monkeypatch.setattr(kr, "POLL_SLACK_SECONDS", 0)

    async def race():
        from app import database

        async def one():
            async with database.async_session_maker() as db:
                body = PollRequestStub(started["request_id"])
                response = await kr.poll_key_request.__wrapped__(body.request, body, db)
                return response.body
        return await asyncio.gather(*(one() for _ in range(5)))

    results = client.portal.call(race)
    assert sum(b'"approved"' in result for result in results) == 1


class PollRequestStub:
    def __init__(self, request_id):
        self.request_id = request_id
        self.request = Request({"type": "http", "method": "POST", "path": POLL, "query_string": b"",
                                "headers": [], "client": ("192.0.2.1", 1)})


def test_polling_too_fast_is_429(client):
    started = start(client)
    assert poll(client, started["request_id"]).json() == {"status": "pending"}
    fast = poll(client, started["request_id"])
    assert fast.status_code == 429 and fast.headers["retry-after"] == "2"
    unpace(client, started["request_id"])
    assert poll(client, started["request_id"]).status_code == 200


@pytest.mark.parametrize("body, status", [
    ({"request_id": "unknown-but-well-formed"}, 200), ({"request_id": ""}, 422), ({}, 422),
    ({"request_id": "x" * 129}, 422), ({"request_id": 5}, 422),
])
def test_unknown_or_bad_request_ids(client, body, status):
    client.cookies.clear()
    response = client.post(POLL, json=body)
    assert response.status_code == status
    if status == 200:
        assert response.json() == {"status": "expired"}


def test_poll_is_rate_limited_per_address(client):
    limit = int(get_config().rate_limits.key_request_poll.split("/")[0])
    statuses = [client.post(POLL, json={"request_id": f"id-{n}"}).status_code for n in range(limit + 1)]
    assert statuses[:limit] == [200] * limit and statuses[-1] == 429


def test_expired_requests(client):
    started = start(client)
    client.portal.call(run_sql, update(KeyRequest).where(KeyRequest.user_code == started["user_code"].replace("-", ""))
                       .values(expires_at=utcnow() - timedelta(seconds=1)))
    assert poll(client, started["request_id"]).json() == {"status": "expired"}
    user = Session(client)
    page = user.get(code_path(started))
    assert page.status_code == 410 and "expired" in page.text
    assert answer(user, started).status_code == 410
    assert personal_tokens(client, user.user_id) == []


def test_approved_but_never_collected_is_revoked_and_wiped(client):
    started = start(client)
    user = Session(client)
    answer(user, started)
    code = started["user_code"].replace("-", "")
    client.portal.call(run_sql, update(KeyRequest).where(KeyRequest.user_code == code)
                       .values(expires_at=utcnow() - timedelta(seconds=1)))
    unpace(client, started["request_id"])
    assert poll(client, started["request_id"]).json() == {"status": "expired"}
    start(client)  # tidies up
    row = stored(client, started)
    assert row.sealed_token is None
    assert personal_tokens(client, user.user_id)[0].revoked_at is not None


def test_old_requests_are_deleted(client):
    started = start(client)
    code = started["user_code"].replace("-", "")
    client.portal.call(run_sql, update(KeyRequest).where(KeyRequest.user_code == code)
                       .values(expires_at=utcnow() - timedelta(days=2)))
    start(client)
    assert client.portal.call(fetch, select(KeyRequest).where(KeyRequest.user_code == code)) == []


# Approve and deny


def test_deny(client):
    started = start(client, return_url="blablador://key")
    user = Session(client)
    denied = answer(user, started, "deny")
    assert denied.status_code == 200 and "Request denied" in denied.text and 'href="blablador://key"' in denied.text
    assert poll(client, started["request_id"]).json() == {"status": "denied"}
    assert answer(user, started).status_code == 410
    assert personal_tokens(client, user.user_id) == []


def test_approve_twice_makes_one_token(client):
    started = start(client)
    user = Session(client)
    assert answer(user, started).status_code == 200
    again = answer(user, started)
    assert again.status_code == 410 and "already answered" in again.text
    assert len(personal_tokens(client, user.user_id)) == 1


@pytest.mark.parametrize("action", ["approve", "deny"])
def test_csrf_is_required(client, action):
    started = start(client)
    user = Session(client)
    response = answer(user, started, action, csrf="wrong")
    assert response.status_code == 403
    user._cookies()
    missing = client.post(f"{code_path(started)}/{action}", data={}, follow_redirects=False)
    assert missing.status_code == 403
    user._cookies()
    client.cookies.delete("csrf_token")
    assert client.post(f"{code_path(started)}/{action}", data={"csrf_token": "c"},
                       follow_redirects=False).status_code == 403
    assert stored(client, started).status == "pending"


@pytest.mark.parametrize("action", ["approve", "deny"])
def test_signed_out_answers_go_back_to_the_page(client, action):
    started = start(client)
    client.cookies.clear()
    client.cookies.set("csrf_token", "c")
    response = client.post(f"{code_path(started)}/{action}", data={"csrf_token": "c"}, follow_redirects=False)
    assert response.status_code == 303 and response.headers["location"] == code_path(started)
    assert stored(client, started).status == "pending"


def test_unknown_code_page(client):
    user = Session(client)
    assert user.get("/key-requests/WDJB-MJHT").status_code == 404
    assert user.get("/key-requests/not-a-code").status_code == 404
    assert answer(user, {"approve_url": "/key-requests/WDJB-MJHT"}).status_code == 404


def test_page_accepts_the_code_in_any_case(client):
    started = start(client)
    page = Session(client).get(code_path(started).lower())
    assert page.status_code == 200 and started["user_code"] in page.text


def test_page_escapes_the_apps_text(client):
    started = start(client, name="<script>alert(1)</script>", description="<img src=x onerror=alert(1)>")
    page = Session(client).get(code_path(started)).text
    assert "<script>alert(1)" not in page and "<img src=x" not in page and "&lt;script&gt;" in page


def test_token_limit_applies(client, monkeypatch):
    monkeypatch.setattr(get_config().tokens, "max_tokens_per_user", 1)
    user = Session(client)
    first, second = start(client, name="One"), start(client, name="Two")
    assert answer(user, first).status_code == 200
    refused = answer(user, second)
    assert refused.status_code == 400 and "Token limit reached" in refused.text
    assert stored(client, second).status == "pending"
    assert len(personal_tokens(client, user.user_id)) == 1


def test_approval_is_audit_logged(client, caplog):
    started = start(client)
    with caplog.at_level("INFO", logger="token_generator.audit"):
        answer(Session(client), started)
        unpace(client, started["request_id"])
        token = poll(client, started["request_id"]).json()["token"]
    messages = " ".join(record.getMessage() for record in caplog.records)
    assert "action=create_token" in messages and "action=key_request_approved" in messages
    assert "action=key_request_collected" in messages
    assert token not in messages and started["request_id"] not in messages


# Signed out: sign in first, then back to the page


def test_signed_out_page_remembers_the_code(client):
    from app.main import after_sign_in

    started = start(client)
    client.cookies.clear()
    response = client.get(code_path(started), follow_redirects=False)
    assert response.status_code == 303 and response.headers["location"] == "/"
    cookie = response.cookies.get("key_request")
    assert cookie == started["user_code"].replace("-", "")
    assert "Max-Age=900" in response.headers["set-cookie"] and "HttpOnly" in response.headers["set-cookie"]
    request = Request({"type": "http", "method": "GET", "path": "/", "query_string": b"",
                       "headers": [(b"cookie", f"key_request={cookie}".encode())]})
    assert after_sign_in(request) == code_path(started)


@pytest.mark.parametrize("value", ["//evil.example", "WDJB-MJH0", "x" * 100, "../dashboard"])
def test_forged_key_request_cookie_is_ignored(value):
    from app.main import after_sign_in
    request = Request({"type": "http", "method": "GET", "path": "/", "query_string": b"",
                       "headers": [(b"cookie", f"key_request={value}".encode())]})
    assert after_sign_in(request) == "/dashboard"


def test_local_sign_in_returns_to_the_request_and_approves(client):
    from app import database

    email, password = "key-request-local@example.com", "a sufficiently long passphrase 42"

    async def seed():
        async with database.async_session_maker() as db:
            db.add(User(email=email, name="Local", password_hash=hash_password(password), email_verified=True))
            await db.commit()

    client.portal.call(seed)
    started = start(client)
    client.cookies.clear()
    first = client.get(code_path(started), follow_redirects=False)
    client.cookies.set("key_request", first.cookies.get("key_request"))
    client.cookies.set("csrf_token", "c")
    signed_in = client.post("/login/local", data={"email": email, "password": password, "csrf_token": "c"},
                            follow_redirects=False)
    assert signed_in.status_code == 303 and signed_in.headers["location"] == code_path(started)
    assert any(h.startswith("key_request=") and "Max-Age=0" in h for h in signed_in.headers.get_list("set-cookie"))
    page = client.get(signed_in.headers["location"])
    assert page.status_code == 200 and started["user_code"] in page.text
    done = client.post(f"{code_path(started)}/approve", data={"csrf_token": "c"})
    assert done.status_code == 200 and "on its way" in done.text
    unpace(client, started["request_id"])
    assert poll(client, started["request_id"]).json()["status"] == "approved"


# Same name twice


def make_token(client, user: Session, name: str, **changes):
    response = user.post("/tokens", json={"name": name})
    assert response.status_code == 200, response.text
    if changes:
        client.portal.call(run_sql, update(Token).where(Token.id == response.json()["id"]).values(**changes))
    return response.json()["id"]


def test_same_name_is_listed_and_revoked_by_default(client):
    user = Session(client)
    name = "Blablador for iPhone (iPhone)"
    old = make_token(client, user, name)
    other = make_token(client, user, "Something else")
    gone = make_token(client, user, name, revoked_at=utcnow())
    expired = make_token(client, user, name, expires_at=utcnow() - timedelta(days=1))
    started = start(client, name=name)
    page = user.get(code_path(started)).text
    assert "You already have an active key with this name" in page
    assert 'name="revoke_same_name" value="1" checked' in page and "revoke the old key" in page
    assert page.count("<li>") == 1
    done = answer(user, started, revoke_same_name="1")
    assert "1 old key was revoked" in done.text
    tokens = {t.id: t for t in personal_tokens(client, user.user_id)}
    assert tokens[old].revoked_at is not None and tokens[other].revoked_at is None
    assert tokens[expired].revoked_at is None and tokens[gone].revoked_at is not None
    new = stored(client, started).token_id
    assert tokens[new].revoked_at is None


def test_same_name_kept_when_unticked(client):
    user = Session(client)
    name = "bla (command line) on host"
    first, second = make_token(client, user, name), make_token(client, user, name)
    started = start(client, name=name)
    page = user.get(code_path(started)).text
    assert "active keys with this name" in page and "revoke the old keys" in page
    answer(user, started)
    assert all(t.revoked_at is None for t in personal_tokens(client, user.user_id))
    assert {first, second} < {t.id for t in personal_tokens(client, user.user_id)}


def test_other_users_tokens_are_not_touched(client):
    name = "Blablador desktop (Linux, box)"
    owner, approver = Session(client), Session(client)
    theirs = make_token(client, owner, name)
    started = start(client, name=name)
    assert "already have" not in approver.get(code_path(started)).text
    answer(approver, started, revoke_same_name="1")
    assert personal_tokens(client, owner.user_id)[0].id == theirs
    assert personal_tokens(client, owner.user_id)[0].revoked_at is None


def test_prefilled_dashboard_mentions_the_same_name(client):
    user = Session(client)
    make_token(client, user, "Blablador for Mac (Studio)")
    page = user.get("/tokens/new", params={"name": "Blablador for Mac (Studio)"}).text
    assert 'class="same-name-note"' in page and "You already have 1 active token called" in page
    page = user.get("/tokens/new", params={"name": "Something new"}).text
    assert 'class="same-name-note"' not in page
    assert len(personal_tokens(client, user.user_id)) == 1


# The sealed value


def test_sealing_is_bound_to_the_request():
    sealed = kr.seal("blablador-secret", "request-a")
    assert "blablador-secret" not in sealed
    assert kr.unseal(sealed, "request-a") == "blablador-secret"
    assert kr.unseal(sealed, "request-b") is None
    assert kr.unseal("not base64!", "request-a") is None
    assert kr.seal("blablador-secret", "request-a") != sealed
