"""Token descriptions and the prefilled token link (/tokens/new) the apps open."""
import asyncio
import base64
import json
from urllib.parse import parse_qs, urlsplit

import pytest
from sqlalchemy import select
from starlette.requests import Request

from app.auth import hash_password
from app.config import get_config
from app.models import Token, User
from tests.test_courses import Session, new_client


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


def query_of(location: str) -> dict:
    parts = urlsplit(location)
    assert parts.scheme == "" and parts.netloc == "" and parts.path == "/dashboard"
    return {key: values[0] for key, values in parse_qs(parts.query, keep_blank_values=True).items()}


def request_with_cookie(name: str, value: str) -> Request:
    return Request({"type": "http", "method": "GET", "path": "/", "query_string": b"",
                    "headers": [(b"cookie", f"{name}={value}".encode())]})


# Descriptions


@pytest.mark.asyncio
async def test_token_model_keeps_a_description(test_db, test_user):
    test_db.add(Token(user_id=test_user.id, token_hash="d" * 64, name="App", description="On my laptop"))
    await test_db.commit()
    token = (await test_db.execute(select(Token).where(Token.token_hash == "d" * 64))).scalar_one()
    assert token.description == "On my laptop"


def test_create_token_with_description(client):
    user = Session(client)
    created = user.post("/tokens", json={"name": "Blablador", "description": "Blablador app on my Mac"})
    assert created.status_code == 200, created.text
    assert created.json()["description"] == "Blablador app on my Mac"
    listed = user.get("/tokens").json()
    assert listed[0]["description"] == "Blablador app on my Mac"
    page = user.get("/dashboard").text
    assert "Blablador app on my Mac" in page


def test_description_is_optional_and_blank_means_none(client):
    user = Session(client)
    assert user.post("/tokens", json={"name": "A"}).json()["description"] is None
    assert user.post("/tokens", json={"name": "B", "description": "   "}).json()["description"] is None


def test_description_is_validated(client):
    user = Session(client)
    assert user.post("/tokens", json={"name": "A", "description": "x" * 1001}).status_code == 422
    assert user.post("/tokens", json={"name": "A", "description": "evil‮txt"}).status_code == 422
    assert user.post("/tokens", json={"name": "A", "description": "x" * 1000}).status_code == 200


def test_description_is_escaped_on_the_dashboard(client):
    user = Session(client)
    user.post("/tokens", json={"name": "A", "description": "<script>alert(1)</script>"})
    page = user.get("/dashboard").text
    assert "<script>alert(1)</script>" not in page
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in page


def test_admin_sees_descriptions(client):
    user = Session(client)
    user.post("/tokens", json={"name": "Described", "description": "<b>note</b>"})
    admin = Session(client, admin=True)
    tokens = admin.get("/api/admin/tokens").json()
    assert any(t["description"] == "<b>note</b>" for t in tokens)
    page = admin.get("/admin/tokens").text
    assert "&lt;b&gt;note&lt;/b&gt;" in page and "<b>note</b>" not in page


# The prefilled link, signed in


def test_signed_in_link_opens_the_prefilled_dashboard(client):
    user = Session(client)
    response = user.get("/tokens/new", params={"name": "Blablador", "description": "Mac app", "days": "365"},
                        follow_redirects=False)
    assert response.status_code == 303
    assert query_of(response.headers["location"]) == {
        "prefill": "1", "name": "Blablador", "description": "Mac app", "days": "365"}
    page = user.get(response.headers["location"]).text
    assert 'id="tokenPrefill"' in page
    assert 'data-name="Blablador"' in page and 'data-description="Mac app"' in page and 'data-days="365"' in page
    assert "press <strong>Create Token</strong>" in page


def test_link_creates_nothing(client):
    user = Session(client)
    user.get("/tokens/new", params={"name": "Blablador", "days": "30"})
    assert user.get("/tokens").json() == []


def test_dashboard_without_the_link_has_no_prefill(client):
    page = Session(client).get("/dashboard", params={"name": "x"}).text
    assert 'id="tokenPrefill"' not in page


@pytest.mark.parametrize("days, expected", [
    ("365", 365), ("1", 1), ("0", 1), ("-5", 1), ("100000", None), ("abc", "default"),
    ("", "default"), ("1e3", "default"), ("9" * 5000, "default"), (None, "default"),
])
def test_days_are_clamped(client, days, expected):
    config = get_config().tokens
    expected = {None: config.max_expiration_days, "default": config.default_expiration_days}.get(expected, expected)
    params = {"name": "A"} if days is None else {"name": "A", "days": days}
    response = Session(client).get("/tokens/new", params=params, follow_redirects=False)
    assert query_of(response.headers["location"])["days"] == str(expected)


def test_text_is_cut_and_cleaned(client):
    response = Session(client).get("/tokens/new", params={
        "name": " Bla‮\x00dor " + "n" * 400, "description": "d" * 5000}, follow_redirects=False)
    query = query_of(response.headers["location"])
    assert query["name"].startswith("Blador") and len(query["name"]) == 255
    assert len(query["description"]) == 1000


def test_prefill_is_escaped(client):
    user = Session(client)
    page = user.get("/tokens/new", params={"name": '"><script>alert(1)</script>',
                                           "description": "<img src=x onerror=alert(1)>"}).text
    assert "<script>alert(1)</script>" not in page and "<img src=x" not in page
    assert "&lt;script&gt;" in page and "&#34;&gt;" in page


@pytest.mark.parametrize("name", ["//evil.example", "https://evil.example/", "\\\\evil.example"])
def test_no_open_redirect(client, name):
    response = Session(client).get("/tokens/new", params={"name": name, "next": "https://evil.example"},
                                   follow_redirects=False)
    assert response.headers["location"].startswith("/dashboard?prefill=1&")
    query_of(response.headers["location"])


# The prefilled link, signed out


def test_signed_out_link_remembers_the_form_and_sends_to_sign_in(client):
    from app.main import after_sign_in

    client.cookies.clear()
    response = client.get("/tokens/new", params={"name": "Blablador", "description": "Phone", "days": "7"},
                          follow_redirects=False)
    assert response.status_code == 303 and response.headers["location"] == "/"
    cookie = response.cookies.get("token_prefill")
    assert cookie and "Max-Age=900" in response.headers["set-cookie"]
    assert "HttpOnly" in response.headers["set-cookie"]
    location = after_sign_in(request_with_cookie("token_prefill", cookie))
    assert query_of(location) == {"prefill": "1", "name": "Blablador", "description": "Phone", "days": "7"}


def test_forged_cookies_are_cleaned_or_ignored():
    from app.main import after_sign_in

    def encoded(data) -> str:
        return base64.urlsafe_b64encode(json.dumps(data).encode()).decode().rstrip("=")

    for value in ("garbage", "!!!", encoded([1, 2]), encoded("x"), "a" * 5000):
        assert after_sign_in(request_with_cookie("token_prefill", value)) == "/dashboard"
    forged = encoded({"name": "x‮" + "n" * 900, "description": 5, "days": 9999})
    query = query_of(after_sign_in(request_with_cookie("token_prefill", forged)))
    assert len(query["name"]) == 255 and query["description"] == ""
    assert query["days"] == str(get_config().tokens.max_expiration_days)


def test_long_unicode_description_fits_in_a_cookie(client):
    client.cookies.clear()
    response = client.get("/tokens/new", params={"name": "A", "description": "\U0001F954" * 1000},
                          follow_redirects=False)
    cookie = response.cookies.get("token_prefill")
    assert cookie and len(cookie) <= 3000
    from app.main import after_sign_in
    assert query_of(after_sign_in(request_with_cookie("token_prefill", cookie)))["description"]


def test_prefill_cookie_round_trip():
    from app.main import after_sign_in, prefill_cookie_value
    request = Request({"type": "http", "method": "GET", "path": "/", "query_string": b"",
                       "headers": [(b"cookie", ("token_prefill=" + prefill_cookie_value(
                           {"name": "A", "description": "", "days": 1})).encode())]})
    assert after_sign_in(request).startswith("/dashboard?prefill=1")


def test_local_sign_in_lands_on_the_prefilled_form(client):
    from app import database

    email = "prefill-local@example.com"
    password = "a sufficiently long passphrase 42"

    async def seed():
        async with database.async_session_maker() as db:
            db.add(User(email=email, name="Local", password_hash=hash_password(password), email_verified=True))
            await db.commit()

    client.portal.call(seed)
    client.cookies.clear()
    first = client.get("/tokens/new", params={"name": "Blablador", "days": "365"}, follow_redirects=False)
    client.cookies.set("token_prefill", first.cookies.get("token_prefill"))
    client.cookies.set("csrf_token", "c")
    response = client.post("/login/local", data={"email": email, "password": password, "csrf_token": "c"},
                           follow_redirects=False)
    assert response.status_code == 303
    assert query_of(response.headers["location"]) == {
        "prefill": "1", "name": "Blablador", "description": "", "days": "365"}
    assert any(h.startswith("token_prefill=") and "Max-Age=0" in h for h in response.headers.get_list("set-cookie"))
    page = client.get(response.headers["location"]).text
    assert 'data-name="Blablador"' in page


def test_dashboard_script_never_submits_the_form():
    from pathlib import Path
    script = (Path(__file__).parent.parent / "app" / "static" / "dashboard.js").read_text()
    assert "tokenPrefill" in script and ".submit()" not in script and "requestSubmit" not in script
