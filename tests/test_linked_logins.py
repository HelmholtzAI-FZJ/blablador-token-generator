import asyncio
import os
import uuid

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from starlette.testclient import TestClient

import app.main as main
from app.auth import get_or_create_user
from app.config import get_config
from app.database import build_engine, init_db
from app.linked_logins import link_login, linked_logins_of
from app.main import app
from app.models import LinkedLogin, User
from app.tombstones import is_subject_deleted, record_deletion, record_linked_deletions
from tests.conftest import drop_schema


def profile(subject: str, email: str | None = None) -> dict:
    return {"sub": subject, "email": email or f"{subject}@example.org", "name": subject, "email_verified": True}


@pytest.mark.asyncio
async def test_linked_login_opens_the_account_without_changing_its_profile(test_db, test_user):
    assert await link_login(test_db, test_user, profile("orcid-1", "other@example.org"))

    user = await get_or_create_user(profile("orcid-1", "other@example.org"), test_db)

    assert user.id == test_user.id
    assert user.email == "test@example.com" and user.unity_id == "test-user-123"
    assert await test_db.scalar(select(User.id).where(User.unity_id == "orcid-1")) is None


@pytest.mark.asyncio
async def test_same_email_still_does_not_link(test_db, test_user):
    other = await get_or_create_user(profile("elsewhere", test_user.email), test_db)
    assert other.id != test_user.id


@pytest.mark.asyncio
async def test_own_login_is_not_linked_twice(test_db, test_user):
    assert not await link_login(test_db, test_user, profile(test_user.unity_id))
    assert await link_login(test_db, test_user, profile("second"))
    assert not await link_login(test_db, test_user, profile("second"))
    assert len(await linked_logins_of(test_db, test_user)) == 1


@pytest.mark.asyncio
async def test_login_of_another_account_is_refused(test_db, test_user, test_admin):
    with pytest.raises(HTTPException) as refused:
        await link_login(test_db, test_user, profile(test_admin.unity_id))
    assert refused.value.status_code == 409
    await test_db.rollback()
    await test_db.refresh(test_admin)
    assert await link_login(test_db, test_admin, profile("admins-second"))
    await test_db.refresh(test_user)
    with pytest.raises(HTTPException) as refused:
        await link_login(test_db, test_user, profile("admins-second"))
    assert refused.value.status_code == 409


@pytest.mark.asyncio
async def test_login_of_a_deleted_account_is_refused(test_db, test_user):
    gone = User(email="gone@example.org", name="Gone", unity_id="gone-sub")
    record_deletion(test_db, gone)
    await test_db.commit()
    with pytest.raises(HTTPException) as refused:
        await link_login(test_db, test_user, profile("gone-sub"))
    assert refused.value.status_code == 403


@pytest.mark.asyncio
async def test_number_of_linked_logins_is_limited(test_db, test_user, monkeypatch):
    monkeypatch.setattr(get_config().oauth, "max_linked_logins", 1)
    assert await link_login(test_db, test_user, profile("first"))
    with pytest.raises(HTTPException) as refused:
        await link_login(test_db, test_user, profile("one-too-many"))
    assert refused.value.status_code == 409


@pytest.mark.asyncio
async def test_deleting_the_account_keeps_its_linked_logins_out(test_db, test_user):
    await link_login(test_db, test_user, profile("linked-sub"))
    record_deletion(test_db, test_user)
    await record_linked_deletions(test_db, test_user)
    await test_db.delete(test_user)
    await test_db.commit()

    assert await is_subject_deleted(test_db, "linked-sub")
    assert await test_db.scalar(select(LinkedLogin.id)) is None
    with pytest.raises(HTTPException) as refused:
        await get_or_create_user(profile("linked-sub"), test_db)
    assert refused.value.status_code == 403


class TestLinkingOverHttp:
    @pytest.fixture(scope="class", autouse=True)
    def setup_db(self):
        asyncio.run(init_db())
        yield

        async def drop():
            engine = build_engine(os.environ["DATABASE_URL"])
            async with engine.begin() as conn:
                await drop_schema(conn)
            await engine.dispose()

        asyncio.run(drop())

    @staticmethod
    def provider_returns(monkeypatch, subject: str) -> None:
        async def fake_userinfo(code, code_verifier):
            return profile(subject)

        monkeypatch.setattr(main, "get_unity_userinfo", fake_userinfo)

    def callback(self, client: TestClient):
        return client.get("/oauth/openid/callback", params={"state": "state", "code": "code"})

    def sign_in(self, client: TestClient, monkeypatch, subject: str) -> str:
        self.provider_returns(monkeypatch, subject)
        client.cookies.set("oauth_state", "state")
        client.cookies.set("oauth_verifier", "v" * 43)
        assert self.callback(client).status_code == 303
        client.get("/")
        return client.cookies.get("csrf_token")

    def start_link(self, client: TestClient, csrf: str) -> str:
        response = client.post("/account/logins/link", headers={"X-CSRF-Token": csrf})
        assert response.status_code == 200
        assert "prompt=login" in response.json()["url"]
        return response.json()["url"].split("state=")[1].split("&")[0]

    def test_link_sign_in_with_it_and_unlink(self, monkeypatch):
        tag = uuid.uuid4().hex[:8]
        with TestClient(app, follow_redirects=False) as client:
            csrf = self.sign_in(client, monkeypatch, f"primary-{tag}")
            state = self.start_link(client, csrf)
            self.provider_returns(monkeypatch, f"orcid-{tag}")
            linked = client.get("/oauth/openid/callback", params={"state": state, "code": "code"})
            assert linked.status_code == 303 and linked.headers["location"] == "/dashboard#logins"
            assert "oauth_link" not in client.cookies
            page = client.get("/dashboard")
            assert f"orcid-{tag}@example.org" in page.text
            login_id = page.text.split('data-action="unlink-login" data-id="')[1].split('"')[0]

        with TestClient(app, follow_redirects=False) as other:
            self.sign_in(other, monkeypatch, f"orcid-{tag}")
            assert f"primary-{tag}@example.org" in other.get("/dashboard").text

            with TestClient(app, follow_redirects=False) as client:
                csrf = self.sign_in(client, monkeypatch, f"primary-{tag}")
                response = client.delete(f"/account/logins/{login_id}", headers={"X-CSRF-Token": csrf})
                assert response.status_code == 200
                assert client.get("/dashboard").status_code == 200
            # The session opened with the unlinked login has ended.
            assert other.get("/dashboard").status_code != 200

    def test_link_needs_the_session_that_started_it(self, monkeypatch):
        tag = uuid.uuid4().hex[:8]
        with TestClient(app, follow_redirects=False) as client:
            csrf = self.sign_in(client, monkeypatch, f"starter-{tag}")
            state = self.start_link(client, csrf)
            client.cookies.delete("oauth_link")
            client.cookies.set("oauth_link", "someone-else")
            self.provider_returns(monkeypatch, f"intruder-{tag}")
            refused = client.get("/oauth/openid/callback", params={"state": state, "code": "code"})
            assert refused.status_code == 400

    def test_link_without_a_session_is_refused(self, monkeypatch):
        with TestClient(app, follow_redirects=False) as client:
            client.cookies.set("oauth_state", "state")
            client.cookies.set("oauth_verifier", "v" * 43)
            client.cookies.set("oauth_link", "anyone")
            self.provider_returns(monkeypatch, "nobody")
            assert self.callback(client).status_code == 401

    def test_linking_a_login_that_has_an_account_is_refused(self, monkeypatch):
        tag = uuid.uuid4().hex[:8]
        with TestClient(app, follow_redirects=False) as client:
            self.sign_in(client, monkeypatch, f"existing-{tag}")
        with TestClient(app, follow_redirects=False) as client:
            csrf = self.sign_in(client, monkeypatch, f"mine-{tag}")
            state = self.start_link(client, csrf)
            self.provider_returns(monkeypatch, f"existing-{tag}")
            refused = client.get("/oauth/openid/callback", params={"state": state, "code": "code"})
            assert refused.status_code == 409
            assert "already belongs to another account" in refused.text
