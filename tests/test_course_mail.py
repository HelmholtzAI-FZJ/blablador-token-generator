"""Mail about teacher roles and courses: requests reach the administrators,
decisions reach the requester."""
import pytest
from sqlalchemy import select

from app.config import get_config
from app.models import User
import tests.test_courses as course_tests
from tests.test_course_quotas import put
from tests.test_courses import Session, course_body, drain, fetch

clean_database_afterwards = course_tests.clean_database_afterwards


@pytest.fixture
def mailbox(monkeypatch):
    sent = course_tests.mailbox.__wrapped__(monkeypatch)
    monkeypatch.setattr(get_config().courses, "notify_by_mail", True)
    return sent


@pytest.fixture
def client():
    with course_tests.new_client() as test_client:
        yield test_client


@pytest.fixture(autouse=True)
def settings(monkeypatch):
    monkeypatch.setattr(get_config().courses, "require_quota_approval", True)
    monkeypatch.setattr(get_config().courses, "allow_teacher_requests", True)
    monkeypatch.setattr(get_config().admin, "admin_emails", ["Ops@Example.org"])


@pytest.fixture
def admin(client):
    return Session(client, admin=True)


def email_of(client, session: Session) -> str:
    return client.portal.call(fetch, select(User.email).where(User.id == session.user_id))[0]


def sent(client, mailbox, subject_part: str) -> list[dict]:
    drain(client)
    return [m for m in mailbox if subject_part in m["subject"]]


def test_teacher_request_mails_admins_once(client, admin, mailbox):
    user = Session(client)
    first = user.post("/courses/teacher-request", json=course_body())
    assert first.status_code == 200, first.text
    assert first.json()["teacher_requested_at"]
    again = user.post("/courses/teacher-request", json=course_body())
    assert again.json() == first.json()
    messages = sent(client, mailbox, "teacher role requested")
    assert len(messages) == 1
    assert "ops@example.org" in messages[0]["to"]
    assert email_of(client, admin) in messages[0]["to"]
    assert email_of(client, user) in messages[0]["body"]
    assert "Prompting and evaluating language models." in messages[0]["body"]


def test_admin_list_shows_request_and_granting_mails_the_user(client, admin, mailbox):
    user = Session(client)
    user.post("/courses/teacher-request", json=course_body())
    listed = admin.get("/api/admin/users", params={"q": email_of(client, user)}).json()
    assert listed[0]["teacher_requested_at"]
    granted = admin.post(f"/api/admin/users/{user.user_id}/teacher-request/approve")
    assert granted.status_code == 200, granted.text
    assert granted.json()["is_teacher"] is True
    assert granted.json()["teacher_requested_at"] is None
    messages = sent(client, mailbox, "teacher role approved")
    assert [m["to"] for m in messages] == [[email_of(client, user)]]


def test_granting_without_request_also_mails(client, admin, mailbox):
    user = Session(client)
    admin.post(f"/api/admin/users/{user.user_id}/teacher", json=course_body())
    assert len(sent(client, mailbox, "you can now run courses")) == 1


def test_decline_clears_request_closes_course_and_mails(client, admin, mailbox):
    user = Session(client)
    user.post("/courses/teacher-request", json=course_body())
    declined = admin.patch(f"/api/admin/users/{user.user_id}", json={"teacher_requested": False})
    assert declined.status_code == 200, declined.text
    assert declined.json()["teacher_requested_at"] is None
    assert declined.json()["is_teacher"] is False
    assert sent(client, mailbox, "run courses") == []
    assert [m["to"] for m in sent(client, mailbox, "teacher role not approved")] == [[email_of(client, user)]]
    assert user.post("/courses/teacher-request", json=course_body()).status_code == 200


def test_teachers_and_disabled_requests_are_refused(client, monkeypatch):
    assert Session(client, teacher=True).post("/courses/teacher-request", json=course_body()).status_code == 409
    monkeypatch.setattr(get_config().courses, "allow_teacher_requests", False)
    assert Session(client).post("/courses/teacher-request", json=course_body()).status_code == 404


def test_new_course_mails_admins_and_approval_mails_teacher(client, admin, mailbox):
    teacher = Session(client, teacher=True)
    course = teacher.post("/courses", json=course_body(student_limit=100, course_limit=1000)).json()
    created = sent(client, mailbox, "new course")
    assert len(created) == 1
    assert "ops@example.org" in created[0]["to"]
    assert "approve or reject" in created[0]["body"]
    approved = admin.post(f"/api/admin/courses/{course['id']}/quota/approve", json={})
    assert approved.status_code == 200, approved.text
    messages = sent(client, mailbox, "approved")
    assert [m["to"] for m in messages] == [[email_of(client, teacher)]]
    assert "Per student: 100 tokens" in messages[0]["body"]


def test_rejection_mails_note_and_rerequest_mails_admins(client, admin, mailbox):
    teacher = Session(client, teacher=True)
    course = teacher.post("/courses", json=course_body()).json()
    admin.post(f"/api/admin/courses/{course['id']}/quota/reject", json={"note": "Too many seats"})
    rejected = sent(client, mailbox, "not approved")
    assert rejected[0]["to"] == [email_of(client, teacher)]
    assert "Too many seats" in rejected[0]["body"]
    response = put(teacher, f"/courses/{course['id']}/quota", json={"student_limit": 10})
    assert response.status_code == 200, response.text
    assert len(sent(client, mailbox, "course quota request")) == 1


def test_notify_by_mail_off_sends_nothing(client, admin, mailbox, monkeypatch):
    monkeypatch.setattr(get_config().courses, "notify_by_mail", False)
    user = Session(client)
    user.post("/courses/teacher-request", json=course_body())
    admin.post(f"/api/admin/users/{user.user_id}/teacher-request/approve")
    Session(client, teacher=True).post("/courses", json=course_body())
    drain(client)
    assert mailbox == []


def test_recipient_lookup_failure_never_fails_the_request(client, admin, mailbox, monkeypatch):
    async def failing(db, category):
        raise RuntimeError("boom")

    monkeypatch.setattr("app.course_mail.admin_recipients", failing)
    assert Session(client).post("/courses/teacher-request", json=course_body()).status_code == 200
    assert Session(client, teacher=True).post("/courses", json=course_body()).status_code == 200
    drain(client)


def test_shutdown_waits_for_mail_still_being_sent(monkeypatch, mailbox):
    """Stopping the app no longer cancels a send mid-query, which lost the
    mail and, on SQLite, left the next writer waiting on a lock."""
    import asyncio
    import app.course_mail as course_mail
    from app.models import User as UserModel

    async def slow_recipients(db, category):
        await db.execute(select(UserModel.id).limit(1))
        await asyncio.sleep(0.3)
        return ["late@example.org"]

    monkeypatch.setattr(course_mail, "admin_recipients", slow_recipients)
    with course_tests.new_client() as client:
        assert Session(client).post("/courses/teacher-request", json=course_body()).status_code == 200
    assert [m["to"] for m in mailbox if "teacher role requested" in m["subject"]] == [["late@example.org"]]


def test_shutdown_gives_up_on_mail_after_the_smtp_timeout(monkeypatch, mailbox):
    import asyncio
    import app.course_mail as course_mail

    async def stuck(db, category):
        await asyncio.sleep(60)

    monkeypatch.setattr(course_mail, "admin_recipients", stuck)
    monkeypatch.setattr(get_config().smtp, "timeout_seconds", 0.2)
    with course_tests.new_client() as client:
        assert Session(client).post("/courses/teacher-request", json=course_body()).status_code == 200
    from app import mailer
    assert not mailer._pending and not [m for m in mailbox if "teacher role requested" in m["subject"]]
