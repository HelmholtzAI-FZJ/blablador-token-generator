"""Each administrator chooses which kinds of administrator mail they receive."""
import pytest

from app import admin_mail
import tests.test_course_mail as mail_tests
from tests.test_course_mail import email_of, sent
from tests.test_courses import Session, course_body
import tests.test_courses as course_tests

clean_database_afterwards = course_tests.clean_database_afterwards
admin = mail_tests.admin
client = mail_tests.client
mailbox = mail_tests.mailbox
settings = mail_tests.settings


def test_all_kinds_are_on_by_default(admin):
    preferences = admin.get("/api/admin/mail-preferences").json()
    assert [p["category"] for p in preferences] == list(admin_mail.CATEGORIES)
    assert all(p["enabled"] for p in preferences)


def test_unticking_a_kind_stops_only_that_mail_to_that_admin(client, admin, mailbox):
    other = Session(client, admin=True)
    enabled = [c for c in admin_mail.CATEGORIES if c != admin_mail.TEACHER_REQUESTS]
    response = admin.put("/api/admin/mail-preferences", json={"enabled": enabled})
    assert response.status_code == 200, response.text
    assert {p["category"]: p["enabled"] for p in response.json()}[admin_mail.TEACHER_REQUESTS] is False

    Session(client).post("/courses/teacher-request", json=course_body())
    requested = sent(client, mailbox, "teacher role requested")
    assert len(requested) == 1
    assert email_of(client, admin) not in requested[0]["to"]
    assert email_of(client, other) in requested[0]["to"]

    Session(client, teacher=True).post("/courses", json=course_body())
    created = sent(client, mailbox, "new course")
    assert created and email_of(client, admin) in created[0]["to"]


def test_ticking_it_again_resumes_the_mail(client, admin, mailbox):
    admin.put("/api/admin/mail-preferences", json={"enabled": []})
    assert not any(p["enabled"] for p in admin.get("/api/admin/mail-preferences").json())
    admin.put("/api/admin/mail-preferences", json={"enabled": list(admin_mail.CATEGORIES)})
    Session(client).post("/courses/teacher-request", json=course_body())
    assert email_of(client, admin) in sent(client, mailbox, "teacher role requested")[0]["to"]


def test_opting_out_also_covers_a_configured_admin_email(client, admin, mailbox, monkeypatch):
    from app.config import get_config
    monkeypatch.setattr(get_config().admin, "admin_emails", [email_of(client, admin).upper()])
    admin.put("/api/admin/mail-preferences", json={"enabled": []})
    Session(client).post("/courses/teacher-request", json=course_body())
    for message in sent(client, mailbox, "teacher role requested"):
        assert email_of(client, admin) not in message["to"]


@pytest.mark.parametrize("body", [{"enabled": ["nonsense"]}, {"enabled": "new_user"}, {}])
def test_unknown_kinds_are_refused(admin, body):
    assert admin.put("/api/admin/mail-preferences", json=body).status_code == 422


def test_non_admins_cannot_read_or_change_preferences(client):
    user = Session(client)
    assert user.get("/api/admin/mail-preferences").status_code == 403
    assert user.put("/api/admin/mail-preferences", json={"enabled": []}).status_code == 403
