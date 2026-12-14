"""Course quotas: teachers request them, administrators approve, change or
reject them, students get tokens only once approved, and validation reports
the approved policy and quota."""
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.config import get_config
from app.models import Course
import tests.test_courses as course_tests
from tests.test_courses import CSRF, Session, code_of, course_body, fetch, invite, validate

clean_database_afterwards = course_tests.clean_database_afterwards
mailbox = course_tests.mailbox


@pytest.fixture
def client():
    with course_tests.new_client() as test_client:
        yield test_client


@pytest.fixture(autouse=True)
def approval_required(monkeypatch):
    monkeypatch.setattr(get_config().courses, "require_quota_approval", True)


@pytest.fixture
def teacher(client):
    return Session(client, teacher=True)


@pytest.fixture
def admin(client):
    return Session(client, admin=True)


@pytest.fixture
def course(teacher):
    response = teacher.post("/courses", json=course_body(student_limit=100000, course_limit=2000000))
    assert response.status_code == 200, response.text
    return response.json()


def put(session: Session, path: str, **kwargs):
    session._cookies()
    return session.client.put(path, headers=CSRF, **kwargs)


def join_status(client, course):
    student = Session(client)
    return student.post(f"/courses/join/{code_of(course['join_url'])}")


def test_new_course_waits_for_approval(course):
    assert course["quota_status"] == "pending"
    assert course["quota_approved"] is False
    assert course["requested_student_limit"] == 100000
    assert course["requested_course_limit"] == 2000000
    assert course["student_limit"] is None


def test_students_cannot_join_before_approval(client, course):
    response = join_status(client, course)
    assert response.status_code == 410
    assert "approval" in response.json()["detail"]


def test_join_page_explains_waiting(client, course):
    student = Session(client)
    page = student.get(f"/courses/join/{code_of(course['join_url'])}")
    assert "waiting for approval" in page.text


def test_invitations_wait_for_approval(client, teacher, course, mailbox):
    response = invite(teacher, course, ["student@example.org"])
    assert response.status_code == 400
    assert "approved" in response.json()["detail"]
    assert mailbox == []


def test_admin_approves_as_requested_and_student_gets_policy(client, admin, course):
    response = admin.post(f"/api/admin/courses/{course['id']}/quota/approve", json={})
    assert response.status_code == 200, response.text
    approved = response.json()
    assert approved["quota_status"] == "approved"
    assert approved["student_limit"] == 100000
    assert approved["course_limit"] == 2000000
    assert approved["rate_k"] == get_config().courses.default_rate_k

    joined = join_status(client, course)
    assert joined.status_code == 200, joined.text
    body = validate(client, joined.json()["token"]).json()
    assert body["policy"] == {"rateK": get_config().courses.default_rate_k}
    assert body["quota"] == {"student_limit": 100000, "course_limit": 2000000}


def test_admin_changes_the_request(client, admin, course):
    response = admin.post(f"/api/admin/courses/{course['id']}/quota/approve",
                          json={"student_limit": 5000, "course_limit": None, "rate_k": 0.9})
    assert response.status_code == 200, response.text
    joined = join_status(client, course)
    body = validate(client, joined.json()["token"]).json()
    assert body["policy"] == {"rateK": 0.9}
    assert body["quota"] == {"student_limit": 5000, "course_limit": None}
    client.cookies.clear()
    user = client.get("/api/v1/user", headers={"Authorization": f"Bearer {joined.json()['token']}"}).json()
    assert user["policy"] == {"rateK": 0.9}
    assert user["quota"]["student_limit"] == 5000


def test_admin_changes_an_approved_quota(client, admin, course):
    admin.post(f"/api/admin/courses/{course['id']}/quota/approve", json={})
    joined = join_status(client, course)
    admin.post(f"/api/admin/courses/{course['id']}/quota/approve", json={"student_limit": 42, "rate_k": 0.25})
    body = validate(client, joined.json()["token"]).json()
    assert body["quota"]["student_limit"] == 42
    assert body["policy"]["rateK"] == 0.25


@pytest.mark.parametrize("rate_k", [0, 1, 1.5, -0.1])
def test_rate_k_must_lie_strictly_between_zero_and_one(admin, course, rate_k):
    response = admin.post(f"/api/admin/courses/{course['id']}/quota/approve", json={"rate_k": rate_k})
    assert response.status_code == 422


def test_student_limit_cannot_exceed_course_limit(teacher, admin, course):
    response = teacher.post("/courses", json=course_body(student_limit=10, course_limit=5))
    assert response.status_code == 400
    response = admin.post(f"/api/admin/courses/{course['id']}/quota/approve",
                          json={"student_limit": 10, "course_limit": 5})
    assert response.status_code == 400


def test_configured_maximum_limits(teacher, monkeypatch):
    monkeypatch.setattr(get_config().courses, "max_student_limit", 1000)
    response = teacher.post("/courses", json=course_body(student_limit=1001))
    assert response.status_code == 400
    assert "1000" in response.json()["detail"]


def test_reject_then_request_again(client, teacher, admin, course):
    response = admin.post(f"/api/admin/courses/{course['id']}/quota/reject", json={"note": "Too much"})
    assert response.status_code == 200, response.text
    listed = teacher.get("/courses").json()[0]
    assert listed["quota_status"] == "rejected"
    assert listed["quota_review_note"] == "Too much"
    assert join_status(client, course).status_code == 410

    response = put(teacher, f"/courses/{course['id']}/quota", json={"student_limit": 1000, "course_limit": 20000})
    assert response.status_code == 200, response.text
    assert response.json()["quota_status"] == "pending"
    assert response.json()["quota_review_note"] is None
    pending = admin.get("/api/admin/courses?quota_status=pending").json()
    assert course["id"] in [c["id"] for c in pending]
    assert {c["quota_status"] for c in pending} == {"pending"}


def test_only_pending_requests_can_be_rejected(admin, course):
    admin.post(f"/api/admin/courses/{course['id']}/quota/approve", json={})
    response = admin.post(f"/api/admin/courses/{course['id']}/quota/reject", json={"note": "No"})
    assert response.status_code == 409


def test_teacher_cannot_rerequest_an_approved_quota(teacher, admin, course):
    admin.post(f"/api/admin/courses/{course['id']}/quota/approve", json={})
    response = put(teacher, f"/courses/{course['id']}/quota", json={"student_limit": 1})
    assert response.status_code == 409


def test_other_teachers_cannot_request(client, course):
    other = Session(client, teacher=True)
    assert put(other, f"/courses/{course['id']}/quota", json={}).status_code == 404


def test_only_admins_review_quotas(client, teacher, course):
    assert teacher.post(f"/api/admin/courses/{course['id']}/quota/approve", json={}).status_code == 403
    assert teacher.post(f"/api/admin/courses/{course['id']}/quota/reject", json={"note": "x"}).status_code == 403


def test_without_required_approval_the_request_applies(client, teacher, monkeypatch):
    monkeypatch.setattr(get_config().courses, "require_quota_approval", False)
    created = teacher.post("/courses", json=course_body(student_limit=7)).json()
    assert created["quota_status"] == "approved"
    joined = join_status(client, created)
    assert joined.status_code == 200, joined.text
    body = validate(client, joined.json()["token"]).json()
    assert body["quota"] == {"student_limit": 7, "course_limit": None}


def test_other_tokens_have_no_policy_or_quota(client):
    person = Session(client)
    token = person.post("/tokens", json={"name": "mine", "expires_in_days": 5}).json()["token"]
    body = validate(client, token).json()
    assert body["valid"] is True
    assert body.get("policy") is None
    assert body.get("quota") is None


def test_courses_from_before_quotas_count_as_approved(client, teacher):
    """A row written without quota_status, as by a 1.4 instance during a
    rolling upgrade, takes the server default and keeps working."""
    import uuid
    from datetime import timedelta
    from app.timeutil import utcnow
    from sqlalchemy import text
    from app import database

    course_id = str(uuid.uuid4())
    now = utcnow().replace(microsecond=0)

    async def insert():
        async with database.async_session_maker() as db:
            await db.execute(text(
                "INSERT INTO courses (id, name, teacher_id, starts_at, ends_at, max_seats, seats_claimed, "
                "terms_version, terms_accepted_at, created_at) "
                "VALUES (:id, 'Old', :teacher, :start, :end, 3, 0, '1', :now, :now)"
            ), {"id": course_id, "teacher": teacher.user_id, "start": now - timedelta(days=1),
                "end": now + timedelta(days=5), "now": now})
            await db.commit()
    client.portal.call(insert)
    stored = client.portal.call(lambda: fetch(select(Course).where(Course.id == course_id)))[0]
    assert stored.quota_status == "approved"
    listed = [c for c in teacher.get("/courses").json() if c["id"] == course_id][0]
    assert listed["quota_approved"] is True


def test_pending_quotas_are_listed_first(client, admin, course):
    later = Session(client, teacher=True).post("/courses", json=course_body(
        name="Later course", ends_on=(course_tests.today() + timedelta(days=20)).isoformat(),
        student_limit=1000, course_limit=2000))
    assert later.status_code == 200, later.text
    approved = admin.post(f"/api/admin/courses/{later.json()['id']}/quota/approve", json={})
    assert approved.status_code == 200, approved.text
    listed = admin.get("/api/admin/courses", params={"page_size": 100}).json()
    ours = {course["id"], later.json()["id"]}
    assert [c["id"] for c in listed if c["id"] in ours] == [course["id"], later.json()["id"]]
