"""Administrators get a mail for every new account."""
import pytest

from app import auth, mailer
from app.config import get_config
from app.models import User


@pytest.fixture
def mailbox(monkeypatch):
    sent = []
    monkeypatch.setattr(get_config().smtp, "enabled", True)
    monkeypatch.setattr(get_config().admin, "admin_emails", ["Ops@Example.org"])

    async def fake_send(recipients, subject, body, reply_to=None):
        sent.append({"to": recipients, "subject": subject, "body": body})
        return True

    monkeypatch.setattr("app.mailer.send_mail", fake_send)
    return sent


def profile(sub: str, email: str) -> dict:
    return {"sub": sub, "email": email, "email_verified": True, "name": "New Person"}


@pytest.mark.asyncio
async def test_first_sign_in_mails_the_admins_once(test_db, mailbox):
    test_db.add(User(email="boss@example.com", name="Boss", is_admin=True, unity_id="boss"))
    await test_db.commit()
    await auth.get_or_create_user(profile("new-sub", "new@example.com"), test_db)
    await auth.get_or_create_user(profile("new-sub", "new@example.com"), test_db)
    await mailer.drain_mail()
    assert len(mailbox) == 1
    assert mailbox[0]["to"] == ["boss@example.com", "ops@example.org"]
    assert "new user new@example.com" in mailbox[0]["subject"]
    assert "new@example.com (verified)" in mailbox[0]["body"]
    assert "other account" not in mailbox[0]["body"]


@pytest.mark.asyncio
async def test_mail_warns_about_a_second_account_with_the_same_email(test_db, mailbox):
    await auth.get_or_create_user(profile("first", "same@example.com"), test_db)
    await auth.get_or_create_user(profile("second", "same@example.com"), test_db)
    await mailer.drain_mail()
    assert "1 other account(s) already use this email" in mailbox[-1]["body"]


@pytest.mark.asyncio
async def test_new_admin_is_not_mailed_about_themselves(test_db, mailbox):
    await auth.get_or_create_user(profile("ops", "ops@example.org"), test_db)
    await mailer.drain_mail()
    assert mailbox == []


@pytest.mark.asyncio
async def test_no_mail_when_turned_off(test_db, mailbox, monkeypatch):
    monkeypatch.setattr(get_config().notifications, "new_user_admin_mail", False)
    await auth.get_or_create_user(profile("quiet", "quiet@example.com"), test_db)
    await mailer.drain_mail()
    assert mailbox == []


def test_admin_created_user_mails_the_admins(mailbox):
    from tests.test_courses import Session, drain, new_client
    with new_client() as client:
        admin = Session(client, admin=True)
        response = admin.post("/api/admin/users", json={
            "email": "made@example.com", "name": "Made", "password": "A-long-enough-pass-1!", "is_admin": False})
        assert response.status_code == 200, response.text
        drain(client)
    messages = [m for m in mailbox if "made@example.com" in m["subject"]]
    assert len(messages) == 1
    assert "by the administrator" in messages[0]["body"]


@pytest.mark.asyncio
async def test_an_admin_who_opted_out_gets_no_new_user_mail(test_db, mailbox):
    from app.models import AdminMailOptOut
    boss = User(email="boss@example.com", name="Boss", is_admin=True, unity_id="boss")
    test_db.add(boss)
    await test_db.flush()
    test_db.add(AdminMailOptOut(user_id=boss.id, category="new_user"))
    await test_db.commit()
    await auth.get_or_create_user(profile("quiet-sub", "quiet@example.com"), test_db)
    await mailer.drain_mail()
    assert len(mailbox) == 1
    assert "ops@example.org" in mailbox[0]["to"]
    assert "boss@example.com" not in mailbox[0]["to"]
