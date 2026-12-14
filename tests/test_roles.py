"""Roles administrators define: what they grant and what follows."""
import uuid

import pytest
from fastapi import HTTPException
from sqlalchemy import delete, insert, select, update

from app.access import admin_remains, is_last_admin, refuse_removing_last_admin
from app.auth import create_session_token
from app.config import get_config
from app.models import Course, Role, User, user_roles
from app.roles import can_teach, is_administrator
import tests.test_courses as course_tests
from tests.test_course_quotas import put
from tests.test_courses import Session, course_body, drain, fetch

clean_database_afterwards = course_tests.clean_database_afterwards


@pytest.fixture
def client():
    with course_tests.new_client() as test_client:
        yield test_client


@pytest.fixture
def admin(client):
    return Session(client, admin=True)


def unique(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


def create_role(admin: Session, **fields) -> dict:
    response = admin.post("/api/admin/roles", json=fields)
    assert response.status_code == 200, response.text
    return response.json()


def fresh_session(client, session: Session) -> None:
    """Sign the user in again, after a change ended their sessions."""
    user = client.portal.call(fetch, select(User).where(User.id == session.user_id))[0]
    session.session = create_session_token(user)


def test_built_in_roles_are_listed_and_fixed(client, admin):
    listed = admin.get("/api/admin/roles").json()
    assert [role["name"] for role in listed[:2]] == ["admin", "teacher"]
    assert listed[0]["builtin"] and listed[0]["grants_admin"] and listed[0]["user_count"] >= 1
    assert listed[1]["builtin"] and listed[1]["grants_teaching"]
    for name in ("admin", "teacher"):
        assert admin.post("/api/admin/roles", json={"name": name}).status_code == 400
        assert admin.patch(f"/api/admin/roles/{name}", json={"grants_admin": False}).status_code == 400
        assert admin.delete(f"/api/admin/roles/{name}").status_code == 400


def test_create_rename_and_delete_a_label_role(client, admin):
    name = unique("operator")
    role = create_role(admin, name=name, description="Keeps the lights on")
    assert role["builtin"] is False and role["user_count"] == 0
    assert not role["grants_admin"] and not role["grants_teaching"]
    assert admin.post("/api/admin/roles", json={"name": name}).status_code == 409
    renamed = admin.patch(f"/api/admin/roles/{role['id']}", json={"name": name + "-x", "description": ""})
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["name"] == name + "-x" and renamed.json()["description"] is None
    assert name + "-x" in [r["name"] for r in admin.get("/api/admin/roles").json()]
    assert admin.delete(f"/api/admin/roles/{role['id']}").status_code == 200
    assert admin.delete(f"/api/admin/roles/{role['id']}").status_code == 404


def test_renaming_a_role_to_an_existing_name_is_a_conflict(client, admin):
    first = create_role(admin, name=unique("operator"))
    second = create_role(admin, name=unique("maintainer"))
    refused = admin.patch(f"/api/admin/roles/{second['id']}", json={"name": first["name"]})
    assert refused.status_code == 409
    names = [role["name"] for role in admin.get("/api/admin/roles").json()]
    assert second["name"] in names and first["name"] in names
    unchanged = admin.patch(f"/api/admin/roles/{second['id']}", json={"name": second["name"]})
    assert unchanged.status_code == 200, unchanged.text


@pytest.mark.parametrize("name", ["Operator", "1st", "has space", "a" * 33, "", "émile"])
def test_role_names_are_lowercase_slugs(client, admin, name):
    assert admin.post("/api/admin/roles", json={"name": name}).status_code == 422


def test_only_administrators_manage_roles(client, admin):
    person = Session(client)
    role = create_role(admin, name=unique("maintainer"))
    assert person.get("/api/admin/roles").status_code == 403
    assert person.post("/api/admin/roles", json={"name": unique("x")}).status_code == 403
    assert person.delete(f"/api/admin/roles/{role['id']}").status_code == 403
    assert put(person, f"/api/admin/users/{person.user_id}/roles", json={"roles": ["admin"]}).status_code == 403


def test_number_of_roles_is_limited(client, admin, monkeypatch):
    existing = len(admin.get("/api/admin/roles").json()) - 2
    monkeypatch.setattr(get_config().roles, "max_roles", existing + 1)
    create_role(admin, name=unique("one"))
    refused = admin.post("/api/admin/roles", json={"name": unique("two")})
    assert refused.status_code == 400 and "roles.max_roles" in refused.json()["detail"]


def test_roles_per_user_are_limited(client, admin, monkeypatch):
    person = Session(client, teacher=True)
    first = create_role(admin, name=unique("first"))
    second = create_role(admin, name=unique("second"))
    monkeypatch.setattr(get_config().roles, "max_roles", 1)
    allowed = put(admin, f"/api/admin/users/{person.user_id}/roles", json={"roles": [first["name"]]})
    assert allowed.status_code == 200, allowed.text
    refused = put(admin, f"/api/admin/users/{person.user_id}/roles",
                  json={"roles": [first["name"], second["name"]]})
    assert refused.status_code == 400 and "roles.max_roles" in refused.json()["detail"]
    repeated = put(admin, f"/api/admin/users/{person.user_id}/roles",
                   json={"roles": [first["name"], first["name"]]})
    assert repeated.status_code == 200, repeated.text
    # The limit is on defined roles; the built-in ones are not counted.
    builtin = put(admin, f"/api/admin/users/{person.user_id}/roles",
                  json={"roles": ["admin", first["name"]]})
    assert builtin.status_code == 200, builtin.text
    assert builtin.json()["roles"] == ["admin", first["name"]]


def test_assigning_roles_sets_flags_and_defined_roles(client, admin):
    person = Session(client, teacher=True)
    name = unique("maintainer")
    create_role(admin, name=name)
    response = put(admin, f"/api/admin/users/{person.user_id}/roles", json={"roles": [name, "teacher"]})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["roles"] == ["teacher", name]
    assert body["is_teacher"] is True and body["is_admin"] is False and body["can_teach"] is True
    email = client.portal.call(fetch, select(User.email).where(User.id == person.user_id))[0]
    listed = admin.get("/api/admin/users", params={"q": email}).json()
    assert any(u["id"] == person.user_id and u["roles"] == ["teacher", name] for u in listed)
    cleared = put(admin, f"/api/admin/users/{person.user_id}/roles", json={"roles": []}).json()
    assert cleared["roles"] == [] and cleared["is_teacher"] is False
    # The teacher role is given only with a course (Make Teacher).
    again = put(admin, f"/api/admin/users/{person.user_id}/roles", json={"roles": ["teacher"]})
    assert again.status_code == 400 and "Make Teacher" in again.json()["detail"]


def test_unknown_roles_are_refused(client, admin):
    person = Session(client)
    response = put(admin, f"/api/admin/users/{person.user_id}/roles", json={"roles": ["no-such-role"]})
    assert response.status_code == 400 and "no-such-role" in response.json()["detail"]
    assert put(admin, f"/api/admin/users/{uuid.uuid4()}/roles", json={"roles": []}).status_code == 404


def test_course_users_get_no_roles(client, admin):
    async def seed():
        from app import database
        async with database.async_session_maker() as db:
            user = User(email=f"{uuid.uuid4().hex[:8]}@example.com", name="Student", is_course_user=True)
            db.add(user)
            await db.commit()
            return user.id
    user_id = client.portal.call(seed)
    name = unique("operator")
    create_role(admin, name=name)
    assert put(admin, f"/api/admin/users/{user_id}/roles", json={"roles": [name]}).status_code == 400
    assert put(admin, f"/api/admin/users/{user_id}/roles", json={"roles": []}).status_code == 200


def test_a_role_granting_administration_opens_the_admin_api(client, admin):
    person = Session(client)
    assert person.get("/api/admin/users").status_code == 403
    role = create_role(admin, name=unique("operator"), grants_admin=True)
    granted = put(admin, f"/api/admin/users/{person.user_id}/roles", json={"roles": [role["name"]]})
    assert granted.json()["can_administer"] is True and granted.json()["is_admin"] is False
    # Like making someone an admin: their sessions end.
    assert person.get("/api/admin/users").status_code != 200
    fresh_session(client, person)
    assert person.get("/api/admin/users").status_code == 200
    assert "/admin/tokens" in person.get("/dashboard").text
    # Taking the permission away from the role applies to its holders.
    assert admin.patch(f"/api/admin/roles/{role['id']}", json={"grants_admin": False}).status_code == 200
    fresh_session(client, person)
    assert person.get("/api/admin/users").status_code == 403


def test_deleting_a_role_granting_administration_ends_sessions(client, admin):
    person = Session(client)
    role = create_role(admin, name=unique("operator"), grants_admin=True)
    put(admin, f"/api/admin/users/{person.user_id}/roles", json={"roles": [role["name"]]})
    fresh_session(client, person)
    assert person.get("/api/admin/users").status_code == 200
    assert admin.delete(f"/api/admin/roles/{role['id']}").status_code == 200
    assert person.get("/api/admin/users").status_code != 200
    fresh_session(client, person)
    assert person.get("/api/admin/users").status_code == 403


def test_role_admins_receive_administrator_mail(client, admin):
    from app.memberships import admin_recipients
    person = Session(client)
    role = create_role(admin, name=unique("operator"), grants_admin=True)
    put(admin, f"/api/admin/users/{person.user_id}/roles", json={"roles": [role["name"]]})
    email = client.portal.call(fetch, select(User.email).where(User.id == person.user_id))[0]

    async def recipients():
        from app import database
        async with database.async_session_maker() as db:
            return await admin_recipients(db, "new_user")
    assert email in client.portal.call(recipients)


def test_a_role_granting_teaching_runs_courses_and_removing_it_closes_them(client, admin, monkeypatch):
    sent = course_tests.mailbox.__wrapped__(monkeypatch)
    monkeypatch.setattr(get_config().courses, "notify_by_mail", True)
    person = Session(client)
    assert person.post("/courses", json=course_body()).status_code == 403
    role = create_role(admin, name=unique("lecturer"), grants_teaching=True)
    put(admin, f"/api/admin/users/{person.user_id}/roles", json={"roles": [role["name"]]})
    drain(client)
    assert any("you can now run courses" in m["subject"] for m in sent)
    created = person.post("/courses", json=course_body())
    assert created.status_code == 200, created.text
    assert admin.delete(f"/api/admin/roles/{role['id']}").status_code == 200
    course = client.portal.call(fetch, select(Course).where(Course.id == created.json()["id"]))[0]
    assert course.suspended_at is not None
    assert person.post("/courses", json=course_body()).status_code == 403


def test_a_role_updated_to_grant_teaching_mails_its_holders(client, admin, monkeypatch):
    sent = course_tests.mailbox.__wrapped__(monkeypatch)
    monkeypatch.setattr(get_config().courses, "notify_by_mail", True)
    person = Session(client)
    role = create_role(admin, name=unique("lecturer"))
    put(admin, f"/api/admin/users/{person.user_id}/roles", json={"roles": [role["name"]]})
    drain(client)
    sent.clear()
    updated = admin.patch(f"/api/admin/roles/{role['id']}", json={"grants_teaching": True})
    assert updated.status_code == 200, updated.text
    drain(client)
    assert any("you can now run courses" in mail["subject"] for mail in sent)


def test_holding_teaching_twice_keeps_courses_open(client, admin):
    person = Session(client, teacher=True)
    created = person.post("/courses", json=course_body())
    assert created.status_code == 200, created.text
    role = create_role(admin, name=unique("lecturer"), grants_teaching=True)
    put(admin, f"/api/admin/users/{person.user_id}/roles", json={"roles": ["teacher", role["name"]]})
    put(admin, f"/api/admin/users/{person.user_id}/roles", json={"roles": [role["name"]]})
    course = client.portal.call(fetch, select(Course).where(Course.id == created.json()["id"]))[0]
    assert course.suspended_at is None


async def only_this_test(db) -> None:
    """A shared test database (PostgreSQL) may hold administrators from
    other tests; test_db drops every table afterwards anyway."""
    await db.execute(delete(Role))
    await db.execute(update(User).values(is_admin=False))
    await db.commit()


@pytest.mark.asyncio
async def test_a_role_administrator_counts_as_an_administrator(test_db):
    await only_this_test(test_db)
    role = Role(name="operator", grants_admin=True)
    user = User(email="op@example.com", name="Op", unity_id="op-subject")
    test_db.add_all([role, user])
    await test_db.flush()
    await test_db.execute(insert(user_roles).values(user_id=user.id, role_id=role.id))
    await test_db.commit()
    assert await is_administrator(test_db, user)
    assert not await can_teach(test_db, user)
    assert await admin_remains(test_db)
    assert await is_last_admin(test_db, user.id)
    assert not await admin_remains(test_db, excluding=[user.id])


@pytest.mark.asyncio
async def test_a_change_may_not_remove_the_last_administrator(test_db):
    await only_this_test(test_db)
    role = Role(name="operator", grants_admin=True)
    user = User(email="op@example.com", name="Op", unity_id="op-subject")
    test_db.add_all([role, user])
    await test_db.flush()
    await test_db.execute(insert(user_roles).values(user_id=user.id, role_id=role.id))
    await test_db.commit()
    with pytest.raises(HTTPException) as refused:
        await refuse_removing_last_admin(test_db, [user.id])
    assert refused.value.status_code == 400
    await refuse_removing_last_admin(test_db, [])
    test_db.add(User(email="other@example.com", name="Other", unity_id="other-subject", is_admin=True))
    await test_db.commit()
    await refuse_removing_last_admin(test_db, [user.id])


@pytest.mark.asyncio
async def test_role_endpoints_keep_the_last_administrator(test_db):
    from app.api.roles import SetUserRolesRequest, UpdateRoleRequest, delete_role, set_user_roles, update_role
    from tests.test_api_fixes import request
    await only_this_test(test_db)
    role = Role(name="operator", grants_admin=True)
    other = Role(name="auditor", grants_admin=True)
    user = User(email="op@example.com", name="Op", unity_id="op-subject")
    test_db.add_all([role, other, user])
    await test_db.flush()
    await test_db.execute(insert(user_roles).values(user_id=user.id, role_id=role.id))
    await test_db.commit()
    attempts = [
        lambda: update_role.__wrapped__(request(), role.id, UpdateRoleRequest(grants_admin=False), user, test_db),
        lambda: delete_role.__wrapped__(request(), role.id, user, test_db),
        lambda: set_user_roles.__wrapped__(request(), user.id, SetUserRolesRequest(roles=["teacher"]), user, test_db),
    ]
    for attempt in attempts:
        with pytest.raises(HTTPException) as refused:
            await attempt()
        assert refused.value.status_code == 400
    assert await is_administrator(test_db, user)
    # Administering through another role too, the user may lose this one.
    changed = await set_user_roles.__wrapped__(
        request(), user.id, SetUserRolesRequest(roles=["operator", "auditor"]), user, test_db)
    assert changed.roles == ["auditor", "operator"]
    await delete_role.__wrapped__(request(), role.id, user, test_db)
    assert await is_administrator(test_db, user)


def test_token_validation_reports_the_users_roles(client, admin):
    person = Session(client, teacher=True)
    name = unique("operator")
    create_role(admin, name=name)
    put(admin, f"/api/admin/users/{person.user_id}/roles", json={"roles": [name, "teacher"]})
    fresh_session(client, person)
    created = person.post("/tokens", json={"name": "gateway check"})
    assert created.status_code == 200, created.text
    token = created.json()["token"]
    client.cookies.clear()
    for method in (client.post, client.get):
        body = method("/api/v1/auth/validate", headers={"Authorization": f"Bearer {token}"}).json()
        assert body["valid"] and body["user"]["roles"] == ["teacher", name]
        assert body["user"]["can_teach"] is True and body["user"]["can_administer"] is False
    current = client.get("/api/v1/user", headers={"Authorization": f"Bearer {token}"}).json()
    assert current["user"]["roles"] == ["teacher", name]
    # Teaching through a defined role alone still counts.
    lecturer = create_role(admin, name=unique("lecturer"), grants_teaching=True)
    put(admin, f"/api/admin/users/{person.user_id}/roles", json={"roles": [lecturer["name"]]})
    client.cookies.clear()
    body = client.post("/api/v1/auth/validate", headers={"Authorization": f"Bearer {token}"}).json()
    assert body["user"]["roles"] == [lecturer["name"]] and body["user"]["can_teach"] is True


def test_dashboard_shows_the_users_roles(client, admin):
    person = Session(client, teacher=True)
    name = unique("maintainer")
    create_role(admin, name=name)
    put(admin, f"/api/admin/users/{person.user_id}/roles", json={"roles": [name, "teacher"]})
    page = person.get("/dashboard").text
    assert 'aria-label="Your roles"' in page
    assert page.index(">teacher<") < page.index(f">{name}<")
