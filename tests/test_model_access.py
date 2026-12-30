"""Roles that restrict which models the API gateway shows their holders."""
import uuid

import pytest
from sqlalchemy import select

from app.config import get_config
from app.model_access import normalize_pattern, permits
from app.models import User
import tests.test_courses as course_tests
from tests.test_course_quotas import put
from tests.test_courses import Session, fetch

clean_database_afterwards = course_tests.clean_database_afterwards
GATEWAY_TOKEN = "gateway-" + "x" * 40
POLICY = "/api/v1/gateway/model-access"


@pytest.fixture
def client():
    with course_tests.new_client() as test_client:
        yield test_client


@pytest.fixture
def admin(client):
    return Session(client, admin=True)


@pytest.fixture
def gateway_token(monkeypatch):
    monkeypatch.setattr(get_config().model_access, "gateway_token", GATEWAY_TOKEN)
    return GATEWAY_TOKEN


def unique(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


def policy(client, token=GATEWAY_TOKEN):
    client.cookies.clear()
    return client.get(POLICY, headers={"Authorization": f"Bearer {token}"})


def email_of(client, session: Session) -> str:
    return client.portal.call(fetch, select(User.email).where(User.id == session.user_id))[0]


def test_patterns_match_like_globs_ignoring_case():
    assert permits("allow", ["eve*"], "EVE-1.0")
    assert not permits("allow", ["eve*"], "alias-large")
    assert permits("deny", ["*-research-*"], "alias-large")
    assert not permits("deny", ["*-research-*"], "llama-research-70b")
    assert permits("all", [], "anything")
    assert normalize_pattern("  Alias-EVE?  ") == "alias-eve?"
    assert permits("allow", ["* - eve - earth*"], "1 - Eve - Earth Observation (EO)")
    assert not permits("allow", ["eve.1"], "eveX1")
    for bad in ("", "  ", "eve[12]", "eve\tmodel", "x" * 129):
        with pytest.raises(ValueError):
            normalize_pattern(bad)


def test_role_carries_its_model_rule_and_domains(client, admin):
    created = admin.post("/api/admin/roles", json={
        "name": unique("esa"), "model_access": "allow", "model_patterns": ["EVE*", "eve*", " "],
        "domains": ["@ESA.int", "esa.int"],
    })
    assert created.status_code == 200, created.text
    role = created.json()
    assert (role["model_access"], role["model_patterns"], role["domains"]) == ("allow", ["eve*"], ["esa.int"])

    changed = admin.patch(f"/api/admin/roles/{role['id']}", json={
        "model_access": "deny", "model_patterns": ["*-research-*"], "domains": ["example.com", "esa.int"],
    })
    assert changed.status_code == 200, changed.text
    assert changed.json()["domains"] == ["esa.int", "example.com"]
    listed = next(r for r in admin.get("/api/admin/roles").json() if r["id"] == role["id"])
    assert (listed["model_access"], listed["model_patterns"]) == ("deny", ["*-research-*"])
    assert listed["domains"] == ["esa.int", "example.com"]
    assert admin.delete(f"/api/admin/roles/{role['id']}").status_code == 200


def test_invalid_rules_are_refused(client, admin):
    name = unique("bad")
    assert admin.post("/api/admin/roles", json={"name": name, "model_access": "allow"}).status_code == 400
    assert admin.post("/api/admin/roles", json={"name": name, "model_access": "some"}).status_code == 422
    assert admin.post("/api/admin/roles", json={"name": name, "model_patterns": ["a[b]"]}).status_code == 422
    assert admin.post("/api/admin/roles", json={"name": name, "domains": ["not a domain"]}).status_code == 422
    role = admin.post("/api/admin/roles", json={"name": name}).json()
    # Clearing the patterns of an allow-list would show nothing.
    admin.patch(f"/api/admin/roles/{role['id']}", json={"model_access": "allow", "model_patterns": ["eve*"]})
    assert admin.patch(f"/api/admin/roles/{role['id']}", json={"model_patterns": []}).status_code == 400


def test_policy_needs_the_gateway_token(client, admin, monkeypatch):
    monkeypatch.setattr(get_config().model_access, "gateway_token", "")
    assert policy(client).status_code == 404
    monkeypatch.setattr(get_config().model_access, "gateway_token", GATEWAY_TOKEN)
    assert policy(client, token="wrong").status_code == 401
    client.cookies.clear()
    assert client.get(POLICY).status_code == 401
    # An administrator's session is no substitute.
    assert admin.get(POLICY).status_code == 401
    assert policy(client).status_code == 200


def test_policy_lists_restricting_roles_with_their_domains_and_users(client, admin, gateway_token):
    esa = admin.post("/api/admin/roles", json={
        "name": unique("esa"), "model_access": "allow", "model_patterns": ["eve*"], "domains": ["esa.int"],
    }).json()
    company = admin.post("/api/admin/roles", json={
        "name": unique("company"), "model_access": "deny", "model_patterns": ["*-research-*"],
        "domains": ["esa.int", "acme.com"],
    }).json()
    label = admin.post("/api/admin/roles", json={"name": unique("label"), "domains": ["label.org"]}).json()
    person = Session(client)
    assert put(admin, f"/api/admin/users/{person.user_id}/roles",
               json={"roles": [company["name"], label["name"]]}).status_code == 200

    body = policy(client).json()
    assert body["version"] == 1
    assert body["roles"][esa["name"]] == {"mode": "allow", "models": ["eve*"]}
    assert body["roles"][company["name"]] == {"mode": "deny", "models": ["*-research-*"]}
    assert label["name"] not in body["roles"]
    assert "label.org" not in body["domains"]
    assert sorted(body["domains"]["esa.int"]) == sorted([esa["name"], company["name"]])
    assert body["domains"]["acme.com"] == [company["name"]]
    assert body["users"][email_of(client, person).lower()] == [company["name"]]

    admin.delete(f"/api/admin/roles/{company['id']}")
    body = policy(client).json()
    assert company["name"] not in body["roles"]
    assert body["domains"]["esa.int"] == [esa["name"]]
    assert email_of(client, person).lower() not in body["users"]


def test_policy_carries_rate_categories_for_the_gateway(client, admin, gateway_token):
    from tests.test_rate_categories import seed_categories, set_email
    seed_categories(admin)
    pattern = r"^.*\.(?:ru|by|ir|kp)$"
    admin.put("/api/admin/banned-domains", json={"domains": ["tp.edu.pl", pattern]})
    admin.put("/api/admin/internal-domains", json={"domains": ["fz-juelich.de"]})
    banned, elevated, partner, plain = (Session(client) for _ in range(4))
    for session, email in ((banned, "Banned@Example.org"), (elevated, "boss@fz-juelich.de"),
                           (partner, "partner@tp.edu.pl"), (plain, "plain@example.org")):
        set_email(client, session, email)
    for session, category in ((banned, "banned"), (elevated, "elevated"), (partner, "external")):
        url = f"/api/admin/users/{session.user_id}/rate-category"
        assert admin.put(url, json={"category": category}).status_code == 200

    rates = policy(client).json()["rates"]
    assert rates["users"]["banned@example.org"] == "banned"
    assert rates["users"]["boss@fz-juelich.de"] == "elevated"
    assert rates["users"]["partner@tp.edu.pl"] == "external"
    assert "plain@example.org" not in rates["users"]
    assert rates["banned_domains"] == ["tp.edu.pl"]
    assert rates["banned_domain_patterns"] == [pattern]
    assert rates["internal_domains"] == ["fz-juelich.de"]

    assert admin.put(f"/api/admin/users/{banned.user_id}/rate-category", json={"category": None}).status_code == 200
    assert "banned@example.org" not in policy(client).json()["rates"]["users"]


def test_policy_carries_application_rate_categories(client, admin, gateway_token):
    from tests.test_rate_categories import seed_categories
    seed_categories(admin)
    owner = Session(client)
    application = owner.post("/applications", json={"name": unique("Bot")})
    assert application.status_code == 200, application.text
    application_id = application.json()["id"]
    url = f"/api/admin/applications/{application_id}/rate-category"

    assert admin.put(url, json={"category": "elevated"}).status_code == 200
    assert policy(client).json()["rates"]["applications"] == {application_id: "elevated"}

    assert admin.put(url, json={"category": None}).status_code == 200
    assert policy(client).json()["rates"]["applications"] == {}
