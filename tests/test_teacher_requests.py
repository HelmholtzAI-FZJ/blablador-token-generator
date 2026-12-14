"""Teacher-role requests name a course; approving grants the role while the
course lasts, denying closes it, and the role ends after the course."""
from datetime import timedelta

import pytest
from sqlalchemy import select, update

from app.config import get_config
from app.courses import QUOTA_APPROVED, QUOTA_REJECTED, QUOTA_TEACHER_REQUEST, TEACHER_REQUEST_DENIED
from app.models import Course, User
from app.timeutil import utcnow
import tests.test_courses as course_tests
from tests.test_course_mail import email_of, sent
from tests.test_courses import Session, code_of, course_body, fetch, run_sql, today

clean_database_afterwards = course_tests.clean_database_afterwards


@pytest.fixture
def mailbox(monkeypatch):
    messages = course_tests.mailbox.__wrapped__(monkeypatch)
    monkeypatch.setattr(get_config().courses, "notify_by_mail", True)
    return messages


@pytest.fixture
def client():
    with course_tests.new_client() as test_client:
        yield test_client


@pytest.fixture(autouse=True)
def settings(monkeypatch):
    monkeypatch.setattr(get_config().courses, "require_quota_approval", True)
    monkeypatch.setattr(get_config().courses, "allow_teacher_requests", True)
    monkeypatch.setattr(get_config().courses, "teacher_role_grace_days", 2)


@pytest.fixture
def admin(client):
    return Session(client, admin=True)


def stored_user(client, session: Session) -> User:
    return client.portal.call(fetch, select(User).where(User.id == session.user_id))[0]


def stored_course(client, course_id: str) -> Course:
    return client.portal.call(fetch, select(Course).where(Course.id == course_id))[0]


def request_role(session: Session, **changes) -> dict:
    response = session.post("/courses/teacher-request", json=course_body(student_limit=50, **changes))
    assert response.status_code == 200, response.text
    return response.json()


def expire(client) -> int:
    from app import database
    from app.teacher_expiry import expire_teacher_roles

    async def run():
        async with database.async_session_maker() as db:
            return await expire_teacher_roles(db)

    return client.portal.call(run)


def test_request_holds_a_course_nobody_can_join(client, admin):
    user = Session(client)
    result = request_role(user)
    course = result["course"]
    assert course["quota_status"] == QUOTA_TEACHER_REQUEST
    assert course["quota_approved"] is False
    assert request_role(user)["course"]["id"] == course["id"]
    assert stored_course(client, course["id"]).join_code_hash is None
    listed = admin.get("/api/admin/users", params={"q": email_of(client, user)}).json()[0]
    assert listed["teacher_request_course"]["name"] == "Intro to LLMs"
    assert listed["teacher_request_course"]["requested_student_limit"] == 50
    refused = admin.post(f"/api/admin/courses/{course['id']}/quota/approve", json={})
    assert refused.status_code == 409


def test_request_without_terms_or_with_bad_dates_is_refused(client):
    user = Session(client)
    assert user.post("/courses/teacher-request", json=course_body(accept_terms=False)).status_code == 400
    backwards = course_body(ends_on=(today() - timedelta(days=1)).isoformat())
    assert user.post("/courses/teacher-request", json=backwards).status_code == 400
    assert user.post("/courses/teacher-request").status_code == 422
    assert stored_user(client, user).teacher_requested_at is None


def test_approval_grants_role_until_after_the_course_and_mails(client, admin, mailbox):
    user = Session(client)
    course_id = request_role(user)["course"]["id"]
    approved = admin.post(f"/api/admin/users/{user.user_id}/teacher-request/approve")
    assert approved.status_code == 200, approved.text
    assert approved.json()["is_teacher"] is True
    assert approved.json()["teacher_requested_at"] is None
    course = stored_course(client, course_id)
    assert course.quota_status == QUOTA_APPROVED
    assert course.student_limit == 50
    teacher = stored_user(client, user)
    assert teacher.teacher_until == course.ends_at + timedelta(days=2)
    messages = sent(client, mailbox, "teacher role approved")
    assert [m["to"] for m in messages] == [[email_of(client, user)]]
    assert teacher.teacher_until.date().isoformat() in messages[0]["body"]
    assert sent(client, mailbox, "you can now run courses") == []

    join_url = user.post(f"/courses/{course_id}/join-link").json()["join_url"]
    student = Session(client)
    assert student.post(f"/courses/join/{code_of(join_url)}").status_code == 200


def test_approving_without_an_open_request_conflicts(client, admin):
    user = Session(client)
    assert admin.post(f"/api/admin/users/{user.user_id}/teacher-request/approve").status_code == 409
    assert admin.post(f"/api/admin/users/{user.user_id}/teacher-request/deny", json={}).status_code == 409


def test_deny_closes_the_course_and_mails_the_note(client, admin, mailbox):
    user = Session(client)
    course_id = request_role(user)["course"]["id"]
    denied = admin.post(f"/api/admin/users/{user.user_id}/teacher-request/deny", json={"note": "Use the lab account"})
    assert denied.status_code == 200, denied.text
    assert denied.json()["is_teacher"] is False
    course = stored_course(client, course_id)
    assert course.quota_status == QUOTA_REJECTED
    assert course.suspended_reason == TEACHER_REQUEST_DENIED
    messages = sent(client, mailbox, "teacher role not approved")
    assert [m["to"] for m in messages] == [[email_of(client, user)]]
    assert "Use the lab account" in messages[0]["body"]
    assert request_role(user)["course"]["id"] != course_id


def test_admin_can_change_the_quota_when_approving(client, admin, mailbox):
    user = Session(client)
    course_id = request_role(user, course_limit=1000)["course"]["id"]
    too_much = {"student_limit": 2000, "course_limit": 1000}
    assert admin.post(f"/api/admin/users/{user.user_id}/teacher-request/approve", json=too_much).status_code == 400
    changed = {"student_limit": 10, "course_limit": 200, "rate_k": 0.25}
    approved = admin.post(f"/api/admin/users/{user.user_id}/teacher-request/approve", json=changed)
    assert approved.status_code == 200, approved.text
    course = stored_course(client, course_id)
    assert (course.student_limit, course.course_limit, course.rate_k) == (10, 200, 0.25)
    assert (course.requested_student_limit, course.requested_course_limit) == (50, 1000)
    assert "Per student: 10 tokens" in sent(client, mailbox, "teacher role approved")[0]["body"]


def test_make_teacher_needs_a_course_and_ends_like_a_request(client, admin, mailbox):
    user = Session(client)
    assert admin.patch(f"/api/admin/users/{user.user_id}", json={"is_teacher": True}).status_code == 400
    assert admin.post(f"/api/admin/users/{user.user_id}/teacher", json={"name": "x"}).status_code == 422
    no_description = admin.post(f"/api/admin/users/{user.user_id}/teacher", json=course_body(description=""))
    assert no_description.status_code == 422
    made = admin.post(f"/api/admin/users/{user.user_id}/teacher", json=course_body(student_limit=5, rate_k=0.5))
    assert made.status_code == 200, made.text
    course = client.portal.call(fetch, select(Course).where(Course.teacher_id == user.user_id))[0]
    assert course.quota_status == QUOTA_APPROVED and course.student_limit == 5 and course.rate_k == 0.5
    assert stored_user(client, user).teacher_until == course.ends_at + timedelta(days=2)
    assert len(sent(client, mailbox, "you can now run courses")) == 1
    to_admins = sent(client, mailbox, "new course")
    assert len(to_admins) == 1 and email_of(client, admin) in to_admins[0]["to"]
    assert email_of(client, user) in to_admins[0]["body"] and "Teacher role ends" in to_admins[0]["body"]
    assert admin.post(f"/api/admin/users/{user.user_id}/teacher", json=course_body()).status_code == 409


def test_make_teacher_refuses_while_a_request_is_open(client, admin):
    user = Session(client)
    request_role(user)
    assert admin.post(f"/api/admin/users/{user.user_id}/teacher", json=course_body()).status_code == 409


def test_request_without_a_course_cannot_be_approved(client, admin):
    user = Session(client)
    client.portal.call(run_sql, update(User).where(User.id == user.user_id).values(teacher_requested_at=utcnow()))
    refused = admin.post(f"/api/admin/users/{user.user_id}/teacher-request/approve")
    assert refused.status_code == 409 and "Make Teacher" in refused.json()["detail"]
    assert admin.post(f"/api/admin/users/{user.user_id}/teacher-request/deny", json={}).status_code == 200


def test_teachers_without_an_end_get_one_from_their_courses(client, admin):
    with_course = Session(client, teacher=True)
    course = with_course.post("/courses", json=course_body()).json()
    without_course = Session(client, teacher=True)
    assert expire(client) == 0
    ends_at = stored_course(client, course["id"]).ends_at
    assert stored_user(client, with_course).teacher_until == ends_at + timedelta(days=2)
    soon = stored_user(client, without_course).teacher_until
    assert utcnow() + timedelta(days=1) < soon <= utcnow() + timedelta(days=2)


def test_temporary_teacher_courses_must_end_with_the_role(client, admin):
    user = Session(client)
    course_id = request_role(user)["course"]["id"]
    admin.post(f"/api/admin/users/{user.user_id}/teacher-request/approve")
    assert user.post(f"/courses/{course_id}/close").status_code == 200
    later = course_body(name="Later", ends_on=(today() + timedelta(days=14)).isoformat())
    refused = user.post("/courses", json=later)
    assert refused.status_code == 400
    assert "must end by" in refused.json()["detail"]
    assert user.post("/courses", json=course_body(name="Again")).status_code == 200


def test_role_ends_after_the_course_and_teacher_is_mailed(client, admin, mailbox):
    user = Session(client)
    request_role(user)
    admin.post(f"/api/admin/users/{user.user_id}/teacher-request/approve")
    assert expire(client) == 0
    assert stored_user(client, user).is_teacher is True

    client.portal.call(run_sql, update(User).where(User.id == user.user_id)
                       .values(teacher_until=utcnow() - timedelta(minutes=1)))
    assert expire(client) == 1
    teacher = stored_user(client, user)
    assert teacher.is_teacher is False
    assert teacher.teacher_until is None
    assert [m["to"] for m in sent(client, mailbox, "teacher role ended")] == [[email_of(client, user)]]
    assert user.post("/courses", json=course_body(name="After")).status_code == 403


def test_removing_the_role_clears_its_end(client, admin):
    user = Session(client)
    request_role(user)
    admin.post(f"/api/admin/users/{user.user_id}/teacher-request/approve")
    admin.patch(f"/api/admin/users/{user.user_id}", json={"is_teacher": False})
    assert stored_user(client, user).teacher_until is None


def test_end_of_role_is_shown_on_the_dashboard(client, admin, mailbox):
    user = Session(client)
    request_role(user)
    pending = user.get("/dashboard").text
    assert "Intro to LLMs" in pending
    admin.post(f"/api/admin/users/{user.user_id}/teacher-request/approve")
    assert "Your teacher role ends on" in user.get("/dashboard").text



def test_signed_in_pages_link_the_documentation_but_not_the_login_page(client, admin, monkeypatch):
    docs = get_config().app.docs_url
    assert docs.startswith("https://")
    for path in ("/dashboard", "/admin/tokens"):
        assert f'href="{docs}"' in admin.get(path).text
    client.cookies.clear()
    assert "Documentation" not in client.get("/").text
    from app import main
    monkeypatch.setitem(main.templates.env.globals, "docs_url", "")
    assert "Documentation" not in admin.get("/dashboard").text


def test_docs_url_must_be_https():
    from pydantic import ValidationError
    from app.config import AppConfig
    assert AppConfig(docs_url="").docs_url == ""
    for bad in ("http://example.org", "javascript:alert(1)", 'https://x" onclick="y'):
        with pytest.raises(ValidationError):
            AppConfig(docs_url=bad)


def test_request_form_is_shown_without_mail(client, monkeypatch):
    monkeypatch.setattr(get_config().smtp, "enabled", False)
    page = Session(client).get("/dashboard").text
    assert 'id="teacherRequestForm"' in page
    assert "once approved, your course appears" in page


def test_no_course_features_when_courses_are_off(client, admin, monkeypatch):
    monkeypatch.setattr(get_config().courses, "enabled", False)
    user = Session(client)
    assert 'id="teacherRequestForm"' not in user.get("/dashboard").text
    assert '<meta name="courses-enabled" content="false">' in admin.get("/admin/tokens").text
    assert admin.post(f"/api/admin/users/{user.user_id}/teacher", json=course_body()).status_code == 404


def test_dates_are_iso_everywhere():
    """Browsers format locale dates by their own language, not the system's:
    every page shows and takes YYYY-MM-DD instead."""
    from pathlib import Path
    root = Path(__file__).parent.parent / "app"
    for script in (root / "static").glob("*.js"):
        text = script.read_text()
        assert "toLocaleDateString" not in text, script.name
        assert "toLocaleTimeString" not in text, script.name
        assert ".toLocaleString()" not in text.replace("Number(value).toLocaleString()", ""), script.name
    for template in (root / "templates").glob("*.html"):
        assert 'type="date"' not in template.read_text(), template.name


def test_pending_requests_are_listed_first(client, admin):
    requester = Session(client)
    request_role(requester)
    newer = Session(client)
    users = admin.get("/api/admin/users", params={"page_size": 100}).json()
    ours = {requester.user_id, newer.user_id}
    assert [u["id"] for u in users if u["id"] in ours] == [requester.user_id, newer.user_id]
