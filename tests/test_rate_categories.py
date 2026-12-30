"""Rate categories: defined in the Rates tab, set per user, reported to the gateway."""
import pytest
from sqlalchemy import select, update

import tests.test_courses as course_tests
from app.models import BannedDomain, InternalDomain, User
from tests.test_courses import Session, fetch, run_sql

clean_database_afterwards = course_tests.clean_database_afterwards


@pytest.fixture
def client():
    with course_tests.new_client() as test_client:
        yield test_client


@pytest.fixture
def admin(client):
    return Session(client, admin=True)


def set_email(client, session: Session, email: str) -> None:
    client.portal.call(run_sql, update(User).where(User.id == session.user_id).values(email=email))


def seed_categories(admin: Session) -> dict[str, str]:
    ids = {c["name"]: c["id"] for c in admin.get("/api/admin/rate-categories").json()}
    for name in ("external", "internal", "elevated", "banned"):
        if name not in ids:
            response = admin.post("/api/admin/rate-categories", json={"name": name, "description": f"{name} users"})
            assert response.status_code == 200, response.text
            ids[name] = response.json()["id"]
    return ids


def validated(client, session: Session) -> dict:
    token = session.post("/tokens", json={"name": "rate", "expires_in_days": 5}).json()["token"]
    client.cookies.clear()
    response = client.post("/api/v1/auth/validate", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200, response.text
    return response.json()["user"]


def application_token(client, session: Session, name: str = "Bot") -> tuple[str, str]:
    application = session.post("/applications", json={"name": name})
    assert application.status_code == 200, application.text
    application_id = application.json()["id"]
    token = session.post(f"/applications/{application_id}/tokens",
                         json={"name": "deploy", "expires_in_days": 5})
    assert token.status_code == 200, token.text
    return application_id, token.json()["token"]


def validate_token(client, token: str) -> dict:
    client.cookies.clear()
    response = client.post("/api/v1/auth/validate", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200, response.text
    return response.json()


def current_user(client, token: str) -> dict:
    client.cookies.clear()
    response = client.get("/api/v1/user", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200, response.text
    return response.json()


def test_domains_decide_internal_or_external(client, admin):
    assert admin.put("/api/admin/internal-domains",
                     json={"domains": ["FZ-Juelich.de", "@ptj.de", "helmholtz.de.", ""]}).json() == {
        "domains": ["fz-juelich.de", "helmholtz.de", "ptj.de"]}
    for email, expected in (("a@fz-juelich.de", "internal"), ("b@PTJ.DE", "internal"),
                            ("c@helmholtz.de", "internal"), ("d@sub.fz-juelich.de", "external"),
                            ("e@example.org", "external")):
        user = Session(client)
        set_email(client, user, email)
        info = validated(client, user)
        assert (info["rate_category"], info["rate_automatic"]) == (expected, True), email
    assert admin.put("/api/admin/internal-domains", json={"domains": ["not a domain"]}).status_code == 400
    assert admin.get("/api/admin/internal-domains").json()["domains"] == ["fz-juelich.de", "helmholtz.de", "ptj.de"]


def test_category_set_by_hand_wins_and_resets(client, admin):
    ids = seed_categories(admin)
    admin.put("/api/admin/internal-domains", json={"domains": ["fz-juelich.de"]})
    user = Session(client)
    set_email(client, user, "x@fz-juelich.de")
    assert admin.put(f"/api/admin/users/{user.user_id}/rate-category", json={"category": "nope"}).status_code == 400
    set_ = admin.put(f"/api/admin/users/{user.user_id}/rate-category", json={"category": "elevated"})
    assert set_.json()["rate_category"] == "elevated" and set_.json()["rate_automatic"] is False
    assert validated(client, user)["rate_category"] == "elevated"
    listed = admin.get("/api/admin/users", params={"q": "x@fz-juelich.de"}).json()[0]
    assert (listed["rate_category"], listed["rate_automatic"]) == ("elevated", False)
    assert [u["id"] for u in admin.get("/api/admin/rate-overrides").json()] == [user.user_id]
    counts = {c["name"]: c["user_count"] for c in admin.get("/api/admin/rate-categories").json()}
    assert counts["elevated"] == 1
    # Renaming follows through; deleting returns the user to automatic.
    admin.patch(f"/api/admin/rate-categories/{ids['elevated']}", json={"name": "production"})
    assert validated(client, user)["rate_category"] == "production"
    assert admin.delete(f"/api/admin/rate-categories/{ids['elevated']}").json()["users_reset"] == 1
    info = validated(client, user)
    assert (info["rate_category"], info["rate_automatic"]) == ("internal", True)
    admin.put(f"/api/admin/users/{user.user_id}/rate-category", json={"category": "banned"})
    admin.put(f"/api/admin/users/{user.user_id}/rate-category", json={"category": None})
    assert admin.get("/api/admin/rate-overrides").json() == []


def test_automatic_categories_cannot_be_renamed_or_deleted(client, admin):
    ids = seed_categories(admin)
    for name in ("internal", "external", "banned"):
        assert admin.patch(f"/api/admin/rate-categories/{ids[name]}", json={"name": "other"}).status_code == 400
        assert admin.delete(f"/api/admin/rate-categories/{ids[name]}").status_code == 400
        changed = admin.patch(f"/api/admin/rate-categories/{ids[name]}", json={"description": "new text"})
        assert changed.status_code == 200 and changed.json()["description"] == "new text"
    assert admin.patch(f"/api/admin/rate-categories/{ids['elevated']}", json={"name": "internal"}).status_code == 400
    assert admin.post("/api/admin/rate-categories", json={"name": "elevated"}).status_code == 409
    assert admin.post("/api/admin/rate-categories", json={"name": "Bad Name"}).status_code == 422


def test_category_limit(client, admin, monkeypatch):
    from app.config import get_config
    existing = len(admin.get("/api/admin/rate-categories").json())
    monkeypatch.setattr(get_config().rate_categories, "max_categories", existing + 2)
    assert admin.post("/api/admin/rate-categories", json={"name": "limit-one"}).status_code == 200
    assert admin.post("/api/admin/rate-categories", json={"name": "limit-two"}).status_code == 200
    assert admin.post("/api/admin/rate-categories", json={"name": "limit-three"}).status_code == 400


def test_only_admins_manage_rates(client):
    user = Session(client)
    for method, path in (("get", "/api/admin/rate-categories"), ("get", "/api/admin/internal-domains"),
                         ("get", "/api/admin/banned-domains"),
                         ("get", "/api/admin/rate-overrides")):
        assert getattr(user, method)(path).status_code == 403
    for kind in ("internal", "banned"):
        assert user.put(f"/api/admin/{kind}-domains", json={"domains": []}).status_code == 403
    assert user.put(f"/api/admin/users/{user.user_id}/rate-category", json={"category": None}).status_code == 403
    application = user.post("/applications", json={"name": "Bot"}).json()
    assert user.put(f"/api/admin/applications/{application['id']}/rate-category",
                    json={"category": None}).status_code == 403


def test_application_category_overrides_its_creator(client, admin):
    seed_categories(admin)
    admin.put("/api/admin/internal-domains", json={"domains": ["fz-juelich.de"]})
    owner = Session(client)
    set_email(client, owner, "app-owner@fz-juelich.de")
    application_id, token = application_token(client, owner)

    response = validate_token(client, token)
    assert response["user"]["rate_category"] == "internal"
    assert (response["application"]["rate_category"], response["application"]["rate_automatic"]) == (
        "internal", True)

    url = f"/api/admin/applications/{application_id}/rate-category"
    assert admin.put(url, json={"category": "nope"}).status_code == 400
    assert admin.put("/api/admin/applications/missing/rate-category",
                     json={"category": "elevated"}).status_code == 404
    set_ = admin.put(url, json={"category": "elevated"})
    assert set_.status_code == 200 and set_.json()["rate_category"] == "elevated"

    # The creator keeps their own category; the application token uses the override.
    response = validate_token(client, token)
    assert response["user"]["rate_category"] == "internal"
    assert (response["application"]["rate_category"], response["application"]["rate_automatic"]) == (
        "elevated", False)
    me = current_user(client, token)
    assert me["user"] is None and me["application"]["rate_category"] == "elevated"

    listed = next(a for a in admin.get("/api/admin/applications",
                                       params={"q": "app-owner@fz-juelich.de"}).json()
                  if a["id"] == application_id)
    assert listed["rate_category"] == "elevated"
    counts = {c["name"]: c for c in admin.get("/api/admin/rate-categories").json()}
    assert counts["elevated"]["application_count"] == 1

    assert admin.put(url, json={"category": None}).json()["rate_category"] is None
    response = validate_token(client, token)
    assert (response["application"]["rate_category"], response["application"]["rate_automatic"]) == (
        "internal", True)


def test_deleting_category_resets_applications(client, admin):
    ids = seed_categories(admin)
    owner = Session(client)
    set_email(client, owner, "app-reset@example.org")
    application_id, token = application_token(client, owner, "Reset Bot")
    url = f"/api/admin/applications/{application_id}/rate-category"
    assert admin.put(url, json={"category": "elevated"}).status_code == 200
    deleted = admin.delete(f"/api/admin/rate-categories/{ids['elevated']}").json()
    assert deleted["applications_reset"] == 1
    response = validate_token(client, token)
    assert (response["application"]["rate_category"], response["application"]["rate_automatic"]) == (
        "external", True)
    listed = admin.get("/api/admin/applications", params={"q": "app-reset@example.org"}).json()[0]
    assert listed["rate_category"] is None


def test_domains_are_stored(client, admin):
    admin.put("/api/admin/internal-domains", json={"domains": ["fz-juelich.de"]})
    assert client.portal.call(fetch, InternalDomain.__table__.select()) == ["fz-juelich.de"]


def test_banned_domains_ban_new_and_existing_users(client, admin):
    seed_categories(admin)
    existing = Session(client)
    set_email(client, existing, "before@tp.edu.pl")
    admin.put("/api/admin/internal-domains", json={"domains": ["fz-juelich.de", "lab.tp.edu.pl"]})
    admin.put("/api/admin/banned-domains", json={"domains": []})
    assert validated(client, existing)["rate_category"] == "external"
    assert admin.put("/api/admin/banned-domains", json={"domains": ["@TP.edu.pl", ""]}).json() == {
        "domains": ["tp.edu.pl"]}
    assert admin.get("/api/admin/banned-domains").json() == {"domains": ["tp.edu.pl"]}
    assert client.portal.call(fetch, BannedDomain.__table__.select()) == ["tp.edu.pl"]
    # The internal list is separate.
    assert admin.get("/api/admin/internal-domains").json()["domains"] == ["fz-juelich.de", "lab.tp.edu.pl"]
    assert validated(client, existing)["rate_category"] == "banned"
    for email, expected in (("A@TP.EDU.PL", "banned"), ("b@student.tp.edu.pl", "banned"),
                            ("c@lab.tp.edu.pl", "banned"), ("d@nottp.edu.pl", "external"),
                            ("e@edu.pl", "external"), ("f@tp.edu.pl.example.org", "external"),
                            ("g@fz-juelich.de", "internal")):
        user = Session(client)
        set_email(client, user, email)
        info = validated(client, user)
        assert (info["rate_category"], info["rate_automatic"]) == (expected, True), email
        listed = admin.get("/api/admin/users", params={"q": email}).json()[0]
        assert (listed["rate_category"], listed["rate_automatic"]) == (expected, True), email


def test_category_set_by_hand_exempts_from_a_banned_domain(client, admin):
    seed_categories(admin)
    admin.put("/api/admin/banned-domains", json={"domains": ["tp.edu.pl"]})
    user = Session(client)
    set_email(client, user, "partner@tp.edu.pl")
    url = f"/api/admin/users/{user.user_id}/rate-category"
    assert admin.put(url, json={"category": "external"}).json()["rate_category"] == "external"
    assert validated(client, user)["rate_category"] == "external"
    assert admin.put(url, json={"category": None}).json()["rate_category"] == "banned"


def test_banned_domains_are_checked_and_limited(client, admin, monkeypatch):
    from app.config import get_config
    monkeypatch.setattr(get_config().rate_categories, "max_banned_domains", 1)
    assert admin.put("/api/admin/banned-domains", json={"domains": ["no domain"]}).status_code == 400
    refused = admin.put("/api/admin/banned-domains", json={"domains": ["a.example", "b.example"]})
    assert refused.status_code == 400 and "max_banned_domains" in refused.json()["detail"]
    assert admin.put("/api/admin/banned-domains", json={"domains": ["a.example"]}).status_code == 200


def test_banned_domain_regex_patterns(client, admin):
    seed_categories(admin)
    pattern = r"^.*\.(?:ru|by|ir|kp)$"
    domains = ["tp.edu.pl", pattern]
    assert admin.put("/api/admin/banned-domains", json={"domains": domains}).json() == {
        "domains": sorted(domains)}
    assert admin.get("/api/admin/banned-domains").json() == {"domains": sorted(domains)}
    assert client.portal.call(fetch, select(BannedDomain.domain).where(BannedDomain.is_pattern.is_(True))) == [pattern]
    assert client.portal.call(fetch, select(BannedDomain.domain).where(BannedDomain.is_pattern.is_(False))) == [
        "tp.edu.pl"]
    for email, expected in (("a@example.ru", "banned"), ("b@sub.example.ru", "banned"),
                            ("c@example.by", "banned"), ("d@x.ir", "banned"),
                            ("e@x.kp", "banned"), ("f@ru", "external"),
                            ("g@example.ru.example.org", "external"), ("h@example.com", "external"),
                            ("i@tp.edu.pl", "banned"), ("j@student.tp.edu.pl", "banned")):
        user = Session(client)
        set_email(client, user, email)
        info = validated(client, user)
        assert (info["rate_category"], info["rate_automatic"]) == (expected, True), email
        listed = admin.get("/api/admin/users", params={"q": email}).json()[0]
        assert (listed["rate_category"], listed["rate_automatic"]) == (expected, True), email


def test_banned_domain_patterns_are_validated(client, admin):
    for bad in ("no domain", "ru", "*.ru", "foo[", "(unclosed", "a" * 254):
        response = admin.put("/api/admin/banned-domains", json={"domains": [bad]})
        assert response.status_code == 400, bad
    # A pattern with a literal dot matches the whole domain, ignoring case.
    assert admin.put("/api/admin/banned-domains",
                     json={"domains": [r"example\.org", r"^.*\.RU$"]}).status_code == 200
    for email, expected in (("a@example.org", "banned"), ("b@x.example.org", "external"),
                            ("c@x.ru", "banned"), ("d@x.ru.example.org", "external")):
        user = Session(client)
        set_email(client, user, email)
        assert validated(client, user)["rate_category"] == expected, email
