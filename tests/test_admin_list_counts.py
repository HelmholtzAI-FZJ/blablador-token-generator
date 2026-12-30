"""The admin lists report how many items they have on all pages."""
import uuid
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from app import __version__
from app.auth import create_session_token, hash_token
from app.models import Application, ApplicationMember, Course, RateCategory, Token, User
from app.timeutil import utcnow


async def seed(tag: str) -> str:
    from app import database
    async with database.async_session_maker() as db:
        admin = User(email=f"admin-{tag}@example.org", name="Admin", unity_id=f"admin-{tag}", is_admin=True)
        category = RateCategory(name=f"c{tag}")
        db.add_all([admin, category])
        await db.flush()
        now = utcnow()
        for index in range(3):
            user = User(email=f"{index}-{tag}@example.org", name="Member", unity_id=f"{index}-{tag}",
                        rate_category_id=category.id)
            application = Application(name=f"app {index} {tag}")
            db.add_all([user, application])
            await db.flush()
            for email in (f"a-{tag}@example.org", f"b-{tag}@example.org"):
                db.add(ApplicationMember(application_id=application.id, email=email, role="member"))
            db.add(Token(name=f"token {tag}", token_hash=hash_token(uuid.uuid4().hex), user_id=user.id))
            db.add(Course(name=f"course {tag}", teacher_id=user.id, starts_at=now, ends_at=now + timedelta(days=1),
                          max_seats=5, join_code_hash=uuid.uuid4().hex, terms_version="1", terms_accepted_at=now))
        await db.commit()
        await db.refresh(admin)
        return create_session_token(admin)


@pytest.fixture
def setup():
    from app.main import app
    tag = uuid.uuid4().hex[:8]
    with TestClient(app, client=("203.0.113.78", 50000)) as client:
        client.cookies.set("access_token", client.portal.call(lambda: seed(tag)))
        yield client, tag


def total(client: TestClient, path: str, **params) -> int:
    response = client.get(f"/api/admin/{path}", params=params)
    assert response.status_code == 200, response.text
    return int(response.headers["X-Total-Count"])


@pytest.mark.parametrize("path", ["users", "applications"])
def test_search_counts_matches_on_all_pages(setup, path):
    client, tag = setup
    query = f"-{tag}@" if path == "applications" else f"-{tag}@example"
    expected = 3 if path == "applications" else 4
    assert total(client, path, q=query, page_size=1) == expected
    assert total(client, path, q=query, page_size=1, page=50) == expected
    assert total(client, path, q=f"nobody-{tag}") == 0
    assert total(client, path) >= expected


@pytest.mark.parametrize("path", ["tokens", "courses", "rate-overrides"])
def test_total_does_not_depend_on_the_page(setup, path):
    client, _ = setup
    count = total(client, path, page_size=1)
    assert count >= 3 and total(client, path, page_size=1, page=2) == count


def test_course_total_follows_the_filter(setup):
    client, _ = setup
    parts = [total(client, "courses", quota_status=status)
             for status in ("pending", "approved", "rejected", "teacher_request")]
    assert sum(parts) == total(client, "courses")


def test_token_page_shows_totals(setup, monkeypatch):
    from app import main
    client, tag = setup
    monkeypatch.setattr(main.config.admin_panel, "token_search_page_size", 2)
    page = client.get("/admin/tokens")
    assert f'id="tokensCount">({total(client, "tokens")})<' in page.text
    for name in ("users", "roles", "categories", "internalDomains", "bannedDomains", "overrides", "applications", "courses"):
        assert f'id="{name}Count"' in page.text
    found = client.post("/admin/tokens/search", data={"token": tag, "csrf_token": client.cookies["csrf_token"]})
    assert "3 matching tokens (page 1)" in found.text
    assert f'<span class="version">{__version__}</span>' in page.text
