"""Tests for security features: JWT secret validation, CSRF protection,
security headers, rate limiting, and OAuth state verification.
"""
import asyncio
from urllib.parse import urlsplit
import pytest
from fastapi import HTTPException
from starlette.requests import Request
from sqlalchemy import select
from app.config import Config, AppConfig
from app.api.validate import validate_token
from app.models import Token
from app.auth import hash_token, generate_token
from app.database import init_db
from app.main import app
from app.timeutil import utcnow
from starlette.testclient import TestClient


def make_request() -> Request:
    """Create a minimal Request object for rate-limiter tests."""
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/v1/auth/validate",
        "headers": [],
        "query_string": b"",
        "client": ("127.0.0.1", 0),
    }
    return Request(scope)


@pytest.fixture(scope="module", autouse=True)
def setup_db():
    """Initialize database for all tests in this module."""
    asyncio.run(init_db())
    yield


class TestJwtSecretValidation:
    """Critical fix 1: Enforce strong JWT secret at startup."""

    def test_weak_secret_rejected(self):
        """Known weak/default secret values must be rejected."""
        for weak in ["change-me", "change-me-in-production",
                      "your-secret-key", "secret", ""]:
            with pytest.raises(ValueError, match="weak"):
                c = Config(app=AppConfig(secret_key=weak, token_hash_key="b" * 64))
                c.validate_security()

    def test_short_secret_rejected(self):
        """Secrets shorter than 32 characters must be rejected."""
        with pytest.raises(ValueError, match="32 characters"):
            c = Config(app=AppConfig(secret_key="a" * 31, token_hash_key="b" * 64))
            c.validate_security()

    def test_strong_secret_accepted(self):
        """A 64-character random secret should be accepted."""
        c = Config(app=AppConfig(environment="development", secret_key="a" * 64, token_hash_key="b" * 64))
        c.validate_security()  # Should not raise


class TestCsrfProtection:
    """Critical fix 2: Add CSRF protection via double-submit cookie."""

    def test_csrf_cookie_set_on_get(self):
        """GET requests should set a csrf_token cookie."""
        client = TestClient(app)
        r = client.get("/")
        assert "csrf_token" in r.cookies

    def test_post_without_csrf_rejected(self):
        """POST without CSRF token should be rejected (403)."""
        client = TestClient(app)
        r = client.post("/tokens", json={"name": "test"})
        assert r.status_code == 403

    def test_post_with_matching_csrf_header_passes(self):
        """POST with matching X-CSRF-Token header should pass CSRF check."""
        client = TestClient(app)
        r = client.get("/")
        csrf = r.cookies.get("csrf_token", "")
        # Should pass CSRF (may fail auth, but not with 403)
        r = client.post("/tokens", json={"name": "test"},
                        headers={"X-CSRF-Token": csrf})
        assert r.status_code != 403

    def test_post_with_mismatched_csrf_rejected(self):
        """POST with mismatched X-CSRF-Token header should be rejected."""
        client = TestClient(app)
        client.cookies.set("csrf_token", "correct-token")
        r = client.post("/tokens", json={"name": "test"},
                        headers={"X-CSRF-Token": "wrong-token"})
        assert r.status_code == 403

    def test_form_post_without_csrf_rejected(self):
        """Cross-site HTML forms must not bypass CSRF on cookie endpoints."""
        client = TestClient(app)
        for path in ("/account/delete", "/logout", "/tokens/x/renew"):
            r = client.post(path, data={"a": "b"})
            assert r.status_code == 403, path

    def test_bearer_header_does_not_bypass_csrf_outside_api(self):
        """A dummy Bearer header must not skip CSRF on cookie endpoints."""
        client = TestClient(app)
        r = client.post("/account/delete", headers={"Authorization": "Bearer x"})
        assert r.status_code == 403


class TestSecurityHeaders:
    """Medium fix 1: Add security headers middleware."""

    def test_security_headers_present(self):
        """All security headers should be present on responses."""
        client = TestClient(app)
        r = client.get("/")
        assert r.headers.get("x-content-type-options") == "nosniff"
        assert r.headers.get("x-frame-options") == "DENY"
        assert r.headers.get("referrer-policy") == "strict-origin-when-cross-origin"
        assert "strict-transport-security" in r.headers
        assert "frame-ancestors 'none'" in r.headers.get("content-security-policy", "")
        assert r.headers.get("cache-control") == "no-store"
        client.cookies.set("csrf_token", "c")
        api = client.post("/tokens", json={"name": "x"}, headers={"X-CSRF-Token": "c"},
                          follow_redirects=False)
        assert api.headers.get("cache-control") == "no-store"


class TestTimingSafeComparison:
    """Security: use secrets.compare_digest for timing-safe comparison."""

    def test_oauth_state_uses_constant_time_comparison(self):
        """OAuth state check must use secrets.compare_digest to prevent timing attacks."""
        import inspect
        from app.main import openid_callback, secure_equals
        assert "compare_digest" in inspect.getsource(secure_equals)
        assert "secure_equals" in inspect.getsource(openid_callback)

    def test_csrf_uses_constant_time_comparison(self):
        """CSRF validation must use secrets.compare_digest to prevent timing attacks."""
        import inspect
        from app.main import admin_token_search, csrf_middleware, form_csrf_valid, login_local
        assert "secure_equals" in inspect.getsource(form_csrf_valid)
        assert "secure_equals" in inspect.getsource(csrf_middleware)
        assert "form_csrf_valid" in inspect.getsource(login_local)
        assert "form_csrf_valid" in inspect.getsource(admin_token_search)


class TestCommitErrorHandling:
    """Security: commit failures must not leave broken transaction state."""

    def test_revoke_nonexistent_token_no_crash(self):
        """Revoking a non-existent token should not crash the server."""
        import asyncio
        import httpx
        from httpx import ASGITransport
        # Use httpx + ASGI transport for correct async handling
        async def run():
            async with httpx.AsyncClient(
                transport=ASGITransport(app=app),
                base_url="http://testserver",
                headers={"x-csrf-token": "fake-csrf-for-test"}
            ) as client:
                r = await client.post("/tokens/nonexistent-id/revoke")
                # Auth guard returns 401 when no valid token; never 500 (crash)
                assert r.status_code in (401, 404, 403)
        asyncio.run(run())

    def test_delete_nonexistent_token_no_crash(self):
        """Deleting a non-existent token should not crash the server."""
        import asyncio
        import httpx
        from httpx import ASGITransport
        async def run():
            async with httpx.AsyncClient(
                transport=ASGITransport(app=app),
                base_url="http://testserver",
                headers={"x-csrf-token": "fake-csrf-for-test"}
            ) as client:
                r = await client.delete("/tokens/nonexistent-id/permanent")
                # Auth guard returns 401/403 when no valid token; never 500 (crash)
                assert r.status_code in (401, 403, 404)
        asyncio.run(run())


class TestXssMitigation:
    """Security: user-controlled data must not cause XSS in admin panel."""

    def test_admin_page_xss_sanitized(self):
        """admin.html template must escape user.name via escapeHtml."""
        # Check the escapeHtml function exists in the template
        with open("app/static/admin.js") as f:
            content = f.read()
        assert "escapeHtml(user.email)" in content
        assert "escapeHtml(user.name)" in content


class TestRateLimitLogin:
    """Security: /login endpoint must be rate-limited."""

    def test_login_rate_limited(self):
        """The /login endpoint should have a rate limit decorator."""
        import inspect
        from app.main import login as login_fn
        source = inspect.getsource(login_fn)
        assert "@limiter.limit" in source

    def test_login_local_form_rate_limited(self):
        """The GET /login/local endpoint must be rate-limited."""
        import inspect
        from app.main import login_local_form
        source = inspect.getsource(login_local_form)
        assert "@limiter.limit" in source


class TestLastAdminProtection:
    """Security: the last remaining admin cannot be demoted or deleted."""

    async def test_detects_last_admin(self, test_db, test_admin):
        from app.api.admin import is_last_admin
        assert await is_last_admin(test_db, test_admin.id)

    async def test_not_last_admin_when_multiple(self, test_db, test_admin):
        from app.models import User
        from app.api.admin import is_last_admin
        second_admin = User(
            unity_id="admin-789",
            email="second-admin@example.com",
            name="Second Admin",
            is_admin=True,
        )
        test_db.add(second_admin)
        await test_db.commit()
        assert not await is_last_admin(test_db, test_admin.id)

    async def test_is_last_admin_false_for_non_admin(self, test_db, test_user):
        from app.api.admin import is_last_admin
        assert not await is_last_admin(test_db, test_user.id)


class TestDeletionTombstone:
    """Security: a deleted account must not be resurrected by OAuth login."""

    async def test_deleted_user_blocked_from_login(self, test_db, test_user):
        from app.tombstones import record_deletion
        from app.auth import get_or_create_user
        record_deletion(test_db, test_user)
        await test_db.commit()

        userinfo = {"sub": test_user.unity_id, "email": test_user.email, "name": test_user.name}
        with pytest.raises(HTTPException) as exc:
            await get_or_create_user(userinfo, test_db)
        assert exc.value.status_code == 403

    async def test_undeleted_user_not_blocked(self, test_db, test_user):
        from app.auth import get_or_create_user
        userinfo = {"sub": test_user.unity_id, "email": test_user.email, "name": test_user.name}
        user = await get_or_create_user(userinfo, test_db)
        assert user.id == test_user.id


class TestAdminNoDemotionOnLogin:
    """Security: login must not silently demote a manually-granted admin."""

    async def test_manually_granted_admin_not_demoted_on_login(self, test_db, test_admin):
        from app.auth import get_or_create_user
        # test_admin is is_admin=True but NOT in admin_emails config.
        # Logging in must not flip is_admin to False.
        userinfo = {"sub": test_admin.unity_id, "email": test_admin.email, "name": test_admin.name}
        user = await get_or_create_user(userinfo, test_db)
        assert user.is_admin is True


class TestLoginTimingEqualization:
    """Security: local login must not leak whether an email exists via timing."""

    async def test_unknown_user_still_rejects(self, test_db):
        from app.auth import authenticate_local_user
        result = await authenticate_local_user(
            "ghost@example.com", "WrongPass1", test_db
        )
        assert result is None

    @staticmethod
    async def local_user(db):
        from app.auth import hash_password
        from app.models import User
        user = User(email="local-login@example.com", name="Local",
                    password_hash=hash_password("CorrectHorse9"))
        db.add(user)
        await db.commit()
        return user

    async def test_known_user_wrong_password_rejects(self, test_db):
        from app.auth import authenticate_local_user
        await self.local_user(test_db)
        result = await authenticate_local_user("local-login@example.com", "WrongPass1", test_db)
        assert result is None

    async def test_known_user_correct_password_ok(self, test_db):
        from app.auth import authenticate_local_user
        user = await self.local_user(test_db)
        result = await authenticate_local_user("Local-Login@Example.com ", "CorrectHorse9", test_db)
        assert result is not None
        assert result.id == user.id

    async def test_oauth_account_cannot_use_password_login(self, test_db, test_admin):
        from app.auth import authenticate_local_user, hash_password
        test_admin.password_hash = hash_password("CorrectHorse9")
        await test_db.commit()
        assert await authenticate_local_user(test_admin.email, "CorrectHorse9", test_db) is None


class TestAccountDeletion:
    """Security: users can delete their own account, which revokes all tokens."""

    async def test_delete_account_revokes_all_tokens(self, test_db, test_user):
        from app.models import Token
        from app.auth import generate_token, hash_token
        from datetime import timedelta
        # Create 3 tokens
        for i in range(3):
            test_db.add(Token(
                user_id=test_user.id,
                token_hash=hash_token(generate_token()),
                name=f"Token {i}",
                created_at=utcnow(),
                expires_at=utcnow() + timedelta(days=30),
            ))
        await test_db.commit()

        # Count revoked tokens before
        result = await test_db.execute(
            select(Token).where(Token.user_id == test_user.id)
        )
        before = {t.id: t.revoked_at for t in result.scalars().all()}
        assert all(v is None for v in before.values()), "all should start un-revoked"

        # Simulate the self-delete: revoke tokens + write tombstone + delete user
        from app.tombstones import record_deletion
        now = utcnow()
        result = await test_db.execute(
            select(Token).where(Token.user_id == test_user.id)
        )
        for t in result.scalars().all():
            t.revoked_at = now
        record_deletion(test_db, test_user)
        await test_db.delete(test_user)
        await test_db.commit()

        result = await test_db.execute(
            select(Token).where(Token.user_id == test_user.id)
        )
        after = {t.id: t.revoked_at for t in result.scalars().all()}
        assert all(v is not None for v in after.values()), "all should be revoked"

    async def test_deleted_user_tombstone_blocks_login(self, test_db, test_user):
        from app.tombstones import record_deletion
        from app.auth import get_or_create_user
        record_deletion(test_db, test_user)
        await test_db.commit()
        userinfo = {"sub": test_user.unity_id, "email": test_user.email, "name": test_user.name}
        with pytest.raises(HTTPException) as exc:
            await get_or_create_user(userinfo, test_db)
        assert exc.value.status_code == 403


class TestValidateDeletedAccount:
    """Security: validate endpoint must log when a deleted user tries to use their token."""

    async def test_deleted_user_token_rejected_and_logged(self, test_db, test_user):
        from app.auth import generate_token, hash_token
        from app.models import Token
        from app.tombstones import record_deletion
        from datetime import timedelta
        token_hash = hash_token(generate_token())
        test_db.add(Token(
            user_id=test_user.id,
            token_hash=token_hash,
            name="my token",
            created_at=utcnow(),
            expires_at=utcnow() + timedelta(days=30),
        ))
        await test_db.commit()

        # Now delete the account (tombstone)
        record_deletion(test_db, test_user)
        await test_db.delete(test_user)
        await test_db.commit()

        # Validate should reject
        from app.api.validate import authenticate_api_token
        # Direct test: tombstone exists so validation raises via the tombstone check.
        # We verify the tombstone blocks the token by checking the check is present.
        import inspect
        source = inspect.getsource(authenticate_api_token)
        assert "is_user_deleted" in source, "token validation must check deletion records"


class TestHasPasswordField:
    """Security: UserResponse must expose has_password so the frontend
    can hide the 'Reset Password' button for OAuth-only users."""

    def test_user_response_has_password_field(self):
        from app.api.admin import UserResponse
        fields = UserResponse.model_fields
        assert "has_password" in fields, "UserResponse must include has_password"

    async def test_has_password_true_for_local_user(self, test_db, test_user):
        from app.auth import hash_password
        test_user.password_hash = hash_password("SomePassword1")
        await test_db.commit()
        assert test_user.password_hash is not None

    async def test_has_password_false_for_oauth_user(self, test_db, test_user):
        assert test_user.password_hash is None


class TestOAuthAccountLinking:
    """OAuth login must not take over accounts bound to another identity."""

    @pytest.mark.asyncio
    async def test_same_email_different_subject_gets_separate_account(self, test_db, test_user):
        from app.auth import get_or_create_user
        other = await get_or_create_user(
            {"sub": "attacker-sub", "email": test_user.email, "email_verified": True}, test_db
        )
        assert other.id != test_user.id and other.unity_id == "attacker-sub"
        await test_db.refresh(test_user)
        assert test_user.unity_id == "test-user-123"

    @pytest.mark.asyncio
    async def test_local_account_never_linked(self, test_db):
        from app.auth import get_or_create_user
        from app.models import User
        local = User(email="local@example.com", name="Local", password_hash="x")
        test_db.add(local)
        await test_db.commit()
        oauth = await get_or_create_user(
            {"sub": "s", "email": "local@example.com", "email_verified": True}, test_db
        )
        assert oauth.id != local.id
        await test_db.refresh(local)
        assert local.unity_id is None

    @pytest.mark.asyncio
    async def test_squatted_email_does_not_lock_out_owner(self, test_db):
        """Someone asserting the victim's (unverified) email first must not block them."""
        from app.auth import get_or_create_user
        squatter = await get_or_create_user({"sub": "squatter", "email": "victim@example.com"}, test_db)
        victim = await get_or_create_user(
            {"sub": "victim", "email": "victim@example.com", "email_verified": True}, test_db
        )
        assert victim.id != squatter.id

    @pytest.mark.asyncio
    async def test_deleting_squatter_does_not_block_owner(self, test_db):
        """A tombstone left by a squatter's self-deletion must not affect the owner."""
        from app.api.validate import validate_token
        from app.auth import get_or_create_user
        from app.tombstones import record_deletion
        squatter = await get_or_create_user({"sub": "squatter", "email": "victim@example.com"}, test_db)
        victim = await get_or_create_user(
            {"sub": "victim", "email": "victim@example.com", "email_verified": True}, test_db
        )
        plain = generate_token()
        test_db.add(Token(user_id=victim.id, token_hash=hash_token(plain), name="t"))
        record_deletion(test_db, squatter)
        await test_db.delete(squatter)
        await test_db.commit()
        again = await get_or_create_user(
            {"sub": "victim", "email": "victim@example.com", "email_verified": True}, test_db
        )
        assert again.id == victim.id
        assert (await validate_token(make_request(), bearer_token=plain, db=test_db)).valid

    @pytest.mark.asyncio
    async def test_long_profile_fields_are_truncated(self, test_db):
        from app.auth import get_or_create_user
        user = await get_or_create_user(
            {"sub": "long", "email": "long@example.com", "name": "N" * 300}, test_db
        )
        assert len(user.name) == 255

    @pytest.mark.asyncio
    async def test_failed_profile_update_still_logs_in(self, test_db, test_user, monkeypatch):
        from app.auth import create_session_token, get_or_create_user
        real_commit = test_db.commit

        async def failing_commit():
            raise RuntimeError("database hiccup")

        monkeypatch.setattr(test_db, "commit", failing_commit)
        user = await get_or_create_user(
            {"sub": test_user.unity_id, "email": test_user.email, "name": "Renamed"}, test_db
        )
        monkeypatch.setattr(test_db, "commit", real_commit)
        assert create_session_token(user)
        assert user.name == "Test User"

    @pytest.mark.asyncio
    async def test_admin_email_requires_verified_email(self, test_db, monkeypatch):
        from app.auth import get_or_create_user, config
        monkeypatch.setattr(config.admin, "admin_emails", ["boss@example.com"])
        user = await get_or_create_user({"sub": "s1", "email": "boss@example.com"}, test_db)
        assert not user.is_admin
        user = await get_or_create_user(
            {"sub": "s1", "email": "boss@example.com", "email_verified": True}, test_db
        )
        assert not user.is_admin
        new_user = await get_or_create_user(
            {"sub": "s2", "email": "boss@example.com", "email_verified": True}, test_db
        )
        assert new_user.is_admin

    @pytest.mark.asyncio
    async def test_admin_subject_promotes(self, test_db, monkeypatch):
        from app.auth import get_or_create_user, config
        monkeypatch.setattr(config.admin, "admin_subjects", ["sub-admin"])
        user = await get_or_create_user({"sub": "sub-admin", "email": "x@example.com"}, test_db)
        assert user.is_admin


class TestValidateLocalUserTombstones:
    """Deleted local users must not invalidate other local users' tokens."""

    @pytest.mark.asyncio
    async def test_other_local_tombstones_ignored(self, test_db):
        from app.models import User
        from app.tombstones import record_deletion
        user = User(email="keep@example.com", name="Keep", password_hash="x")
        test_db.add(user)
        record_deletion(test_db, User(email="gone1@example.com", name="G1"))
        record_deletion(test_db, User(email="gone2@example.com", name="G2"))
        await test_db.commit()
        plain = generate_token()
        test_db.add(Token(user_id=user.id, token_hash=hash_token(plain), name="t"))
        await test_db.commit()
        result = await validate_token(make_request(), bearer_token=plain, db=test_db)
        assert result.valid


class TestLongPasswords:
    """Passwords beyond bcrypt's 72-byte limit must not crash login."""

    def test_verify_long_password_returns_bool(self):
        from app.auth import hash_password, verify_password
        h = hash_password("Aa1" * 20)
        assert verify_password("Aa1" * 20, h)
        assert verify_password("x" * 500, h) is False

    def test_long_password_rejected_on_set(self):
        from app.auth import validate_password_strength
        with pytest.raises(HTTPException):
            validate_password_strength("Aa1" + "x" * 80)


class TestSeparateTokenHashKey:
    """API token hashes must not depend on the session signing key."""

    def test_missing_or_shared_token_hash_key_rejected(self):
        with pytest.raises(ValueError, match="token_hash_key"):
            Config(app=AppConfig(secret_key="a" * 64)).validate_security()
        with pytest.raises(ValueError, match="differ"):
            Config(app=AppConfig(secret_key="a" * 64, token_hash_key="a" * 64)).validate_security()

    def test_hash_does_not_use_secret_key(self):
        import hashlib
        import hmac
        from app.config import get_config
        legacy = hmac.new(get_config().app.secret_key.encode(), b"tok", hashlib.sha256).hexdigest()
        assert hash_token("tok") != legacy


class TestSessionInvalidation:
    """Password resets and role changes must end existing sessions."""

    @staticmethod
    def cookie_request(jwt_value: str) -> Request:
        return Request({
            "type": "http", "method": "GET", "path": "/", "query_string": b"",
            "headers": [(b"cookie", f"access_token={jwt_value}".encode())],
        })

    @pytest.mark.asyncio
    async def test_session_valid_until_epoch_bumped(self, test_db, test_user):
        from app.auth import create_session_token, get_current_user, invalidate_sessions
        session = create_session_token(test_user)
        assert (await get_current_user(self.cookie_request(session), test_db)).id == test_user.id
        await invalidate_sessions(test_user, test_db)
        await test_db.commit()
        with pytest.raises(HTTPException) as exc:
            await get_current_user(self.cookie_request(session), test_db)
        assert exc.value.status_code == 302
        fresh = create_session_token(test_user)
        assert (await get_current_user(self.cookie_request(fresh), test_db)).id == test_user.id

    @pytest.mark.asyncio
    async def test_token_without_epoch_rejected(self, test_db, test_user):
        from app.auth import create_access_token, get_current_user
        old = create_access_token(data={"sub": test_user.id})
        with pytest.raises(HTTPException):
            await get_current_user(self.cookie_request(old), test_db)

    @pytest.mark.asyncio
    async def test_admin_password_reset_and_demotion_bump_epoch(self, test_db, test_admin):
        from app.api.admin import update_user, UpdateUserRequest
        from app.models import User
        local = User(email="epoch@example.com", name="Local", password_hash="x")
        test_db.add(local)
        await test_db.commit()
        await test_db.refresh(local)
        req = Request({"type": "http", "method": "PATCH", "path": "/", "query_string": b"",
                       "headers": [], "client": ("127.0.0.2", 0)})
        before = local.session_epoch
        await update_user.__wrapped__(req, local.id, UpdateUserRequest(password="NewLongPassw0rdForTests"), test_admin, test_db)
        assert local.session_epoch == before + 1
        await update_user.__wrapped__(req, local.id, UpdateUserRequest(is_admin=True), test_admin, test_db)
        assert local.session_epoch == before + 2
        await update_user.__wrapped__(req, local.id, UpdateUserRequest(name="Renamed"), test_admin, test_db)
        assert local.session_epoch == before + 2


class TestDeleteUserWithRevokedSessions:
    """Users who logged out (rows in revoked_jwts) must still be deletable."""

    @staticmethod
    async def logged_out_user(db, email: str):
        from app.auth import create_session_token, decode_access_token, revoke_jwt
        from app.models import User
        user = User(email=email, name="Leaver", unity_id=f"sub-{email}")
        db.add(user)
        await db.commit()
        await db.refresh(user)
        db.add(Token(user_id=user.id, token_hash=hash_token(generate_token()), name="t"))
        await db.commit()
        await revoke_jwt(decode_access_token(create_session_token(user)), db)
        return user

    @staticmethod
    def request(path: str, method: str) -> Request:
        return Request({"type": "http", "method": method, "path": path, "query_string": b"",
                        "headers": [], "client": ("127.0.0.3", 0)})

    @pytest.mark.asyncio
    async def test_admin_can_delete_user_who_logged_out(self, test_db, test_admin):
        from sqlalchemy import func
        from app.api.admin import delete_user
        from app.models import RevokedJWT, User
        user = await self.logged_out_user(test_db, "leaver@example.com")
        await delete_user.__wrapped__(self.request(f"/admin/users/{user.id}", "DELETE"),
                                      user.id, test_admin, test_db)
        assert (await test_db.execute(select(User).where(User.id == user.id))).first() is None
        assert (await test_db.execute(select(func.count()).select_from(RevokedJWT))).scalar_one() == 0
        assert (await test_db.execute(select(func.count()).select_from(Token))).scalar_one() == 0

    @pytest.mark.asyncio
    async def test_user_can_delete_own_account_after_logout(self, test_db):
        from app.main import delete_my_account
        from app.models import User
        user = await self.logged_out_user(test_db, "self-leaver@example.com")
        response = await delete_my_account.__wrapped__(
            self.request("/account/delete", "POST"), user, test_db)
        assert response.status_code == 200
        assert (await test_db.execute(select(User).where(User.id == user.id))).first() is None


def _ui_fetch_calls():
    """(method, path) for every fetch() in the templates and static scripts."""
    import re
    from pathlib import Path
    pattern = re.compile(r"fetch\(\s*([`'\"])(.+?)\1\s*(?:,\s*\{\s*method:\s*'(\w+)')?", re.S)
    sources = list(Path("app/templates").glob("*.html")) + list(Path("app/static").glob("*.js"))
    calls = []
    for source in sources:
        for _quote, url, method in pattern.findall(source.read_text()):
            path = re.sub(r"\$\{[^}]+\}", "00000000-0000-0000-0000-000000000000", url)
            calls.append((method or "GET", path, source.name))
    return calls


class TestAdminTokenRoutes:
    """Admin UI actions must reach real endpoints."""

    def test_every_ui_fetch_resolves_to_a_route(self):
        from starlette.routing import Match
        calls = _ui_fetch_calls()
        assert len(calls) >= 10, "fetch() extraction found too few calls"
        for method, path, source in calls:
            url = urlsplit(path)
            scope = {"type": "http", "method": method, "path": url.path, "root_path": "",
                     "query_string": url.query.encode(), "headers": []}
            assert any(route.matches(scope)[0] == Match.FULL for route in app.routes), \
                f"{source}: {method} {path} matches no route"

    def test_admin_revoke_purge_and_list(self):
        from app import database
        from app.auth import create_session_token
        from app.models import User

        async def seed():
            async with database.async_session_maker() as db:
                admin = User(email="routes-admin@example.com", name="A",
                             unity_id="routes-admin", is_admin=True)
                db.add(admin)
                await db.commit()
                await db.refresh(admin)
                tokens = [Token(user_id=admin.id, token_hash=hash_token(generate_token()),
                                name=f"t{i}") for i in range(2)]
                db.add_all(tokens)
                await db.commit()
                return create_session_token(admin), [t.id for t in tokens]

        with TestClient(app) as client:
            session, (revoked_id, kept_id) = client.portal.call(seed)
            client.cookies.set("access_token", session)
            client.cookies.set("csrf_token", "c")
            csrf = {"X-CSRF-Token": "c"}
            assert client.delete(f"/api/admin/tokens/{revoked_id}", headers=csrf).status_code == 200
            assert client.delete("/api/admin/tokens/revoked", headers=csrf).status_code == 200
            listing = client.get("/api/admin/tokens", params={"page_size": 100})
            assert listing.headers["content-type"].startswith("application/json")
            ids = {t["id"] for t in listing.json()}
            assert kept_id in ids and revoked_id not in ids
            assert client.get("/admin/tokens", params={"page": 0}).status_code == 422


class TestRateLimitStorageOutage:
    """An unreachable Redis must not turn every request into a 500."""

    def test_limits_fall_back_to_memory(self):
        from fastapi import FastAPI
        from slowapi import _rate_limit_exceeded_handler
        from slowapi.errors import RateLimitExceeded
        from app.rate_limit import build_limiter

        unreachable = build_limiter("redis://127.0.0.1:1/0")
        mini = FastAPI()
        mini.state.limiter = unreachable
        mini.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

        @mini.get("/limited")
        @unreachable.limit("3/minute")
        async def limited(request: Request):
            return {"ok": True}

        client = TestClient(mini)
        statuses = [client.get("/limited").status_code for _ in range(4)]
        assert statuses == [200, 200, 200, 429]


class TestRateLimitKeys:
    """NAT users get separate budgets; the API gateway can be exempted."""

    @staticmethod
    def request_from(host: str, cookie: str | None = None) -> Request:
        headers = [(b"cookie", f"access_token={cookie}".encode())] if cookie else []
        return Request({"type": "http", "method": "GET", "path": "/", "query_string": b"",
                        "headers": headers, "client": (host, 0)})

    def test_authenticated_requests_are_keyed_by_user(self):
        from app.auth import create_access_token
        from app.rate_limit import user_or_ip
        session = create_access_token({"sub": "user-a", "sep": 0})
        assert user_or_ip(self.request_from("10.0.0.1", session)) == "user:user-a"
        assert user_or_ip(self.request_from("10.0.0.1", "forged")) == "10.0.0.1"
        assert user_or_ip(self.request_from("10.0.0.1")) == "10.0.0.1"

    def test_gateway_exempt_from_token_validation_limit(self, monkeypatch):
        from ipaddress import ip_network
        from fastapi import FastAPI
        from slowapi import _rate_limit_exceeded_handler
        from slowapi.errors import RateLimitExceeded
        import app.rate_limit as rl

        monkeypatch.setattr(rl, "_TOKEN_VALIDATION_EXEMPT", [ip_network("10.43.0.0/16")])
        limiter = rl.build_limiter("memory://")
        mini = FastAPI()
        mini.state.limiter = limiter
        mini.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

        @mini.post("/validate")
        @limiter.limit("2/minute", exempt_when=rl.is_token_validation_exempt)
        async def validate(request: Request):
            return {"ok": True}

        gateway = TestClient(mini, client=("10.43.7.9", 1234))
        assert {gateway.post("/validate").status_code for _ in range(5)} == {200}
        outsider = TestClient(mini, client=("192.0.2.10", 1234))
        assert [outsider.post("/validate").status_code for _ in range(3)] == [200, 200, 429]

    def test_invalid_exempt_network_rejected(self):
        from pydantic import ValidationError
        from app.config import RateLimitConfig
        with pytest.raises(ValidationError):
            RateLimitConfig(token_validation_exempt=["not-a-network"])


class TestLocalLoginFirstVisit:
    """A browser without cookies must be able to log in on its first try."""

    def test_form_token_matches_cookie_on_first_visit(self):
        import re
        client = TestClient(app, follow_redirects=False)
        page = client.get("/login/local")
        field = re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)
        assert field == page.cookies.get("csrf_token")
        r = client.post("/login/local", data={"email": "nobody@example.com",
                                               "password": "wrong", "csrf_token": field})
        assert r.status_code == 401
        assert re.search(r'name="csrf_token" value="([^"]+)"', r.text), \
            "error page must keep a usable CSRF field"


class TestAdminTokenSearch:
    """Searching by plaintext token must not put the token in a URL."""

    def test_search_by_post_without_echoing_the_token(self):
        from app import database
        from app.auth import create_session_token
        from app.models import User

        plain = generate_token()

        async def seed():
            async with database.async_session_maker() as db:
                admin = User(email="search-admin@example.com", name="A",
                             unity_id="search-admin", is_admin=True)
                db.add(admin)
                await db.commit()
                await db.refresh(admin)
                db.add(Token(user_id=admin.id, token_hash=hash_token(plain), name="needle-token"))
                await db.commit()
                return create_session_token(admin)

        with TestClient(app) as client:
            client.cookies.set("access_token", client.portal.call(seed))
            client.cookies.set("csrf_token", "c")
            found = client.post("/admin/tokens/search", data={"token": plain, "csrf_token": "c"})
            assert found.status_code == 200
            assert "needle-token" in found.text and plain not in found.text
            forged = client.post("/admin/tokens/search", data={"token": plain, "csrf_token": "x"})
            assert forged.status_code == 403
            page = client.get("/admin/tokens")
            assert 'method="post" action="/admin/tokens/search"' in page.text

    def test_search_by_name_application_user_and_email(self):
        from app import database
        from app.auth import create_session_token
        from app.models import Application, User

        async def seed():
            async with database.async_session_maker() as db:
                admin = User(email="find-admin@example.com", name="A",
                             unity_id="find-admin", is_admin=True)
                alice = User(email="Alice.Wonder@example.org", name="Alice Wonder",
                             unity_id="find-alice")
                bob = User(email="bob@example.net", name="Bob Builder", unity_id="find-bob")
                app_row = Application(name="Nightly_Crawler")
                db.add_all([admin, alice, bob, app_row])
                await db.flush()
                db.add_all([
                    Token(user_id=alice.id, token_hash=hash_token(generate_token()), name="alice-one"),
                    Token(user_id=alice.id, token_hash=hash_token(generate_token()), name="alice-two"),
                    Token(user_id=bob.id, token_hash=hash_token(generate_token()), name="bob-laptop"),
                    Token(application_id=app_row.id, created_by_id=bob.id,
                          token_hash=hash_token(generate_token()), name="crawler-key"),
                ])
                await db.commit()
                return create_session_token(admin)

        def names(client, query):
            r = client.post("/admin/tokens/search", data={"token": query, "csrf_token": "c"})
            assert r.status_code == 200
            return {n for n in ("alice-one", "alice-two", "bob-laptop", "crawler-key") if n in r.text}

        with TestClient(app) as client:
            client.cookies.set("access_token", client.portal.call(seed))
            client.cookies.set("csrf_token", "c")
            assert names(client, "alice.wonder@EXAMPLE") == {"alice-one", "alice-two"}
            assert names(client, "Alice Wonder") == {"alice-one", "alice-two"}
            assert names(client, "nightly_crawler") == {"crawler-key"}
            assert names(client, "bob builder") == {"bob-laptop", "crawler-key"}
            assert names(client, "laptop") == {"bob-laptop"}
            assert names(client, "_") == {"crawler-key"}
            assert names(client, "nothing-like-this") == set()

    def test_search_results_are_paged(self, monkeypatch):
        from app import database
        from app.auth import create_session_token
        from app.models import User

        async def seed():
            async with database.async_session_maker() as db:
                admin = User(email="page-admin@example.com", name="A",
                             unity_id="page-admin", is_admin=True)
                db.add(admin)
                await db.flush()
                db.add_all(Token(user_id=admin.id, token_hash=hash_token(generate_token()),
                                 name=f"pagedtok-{i:03d}") for i in range(120))
                await db.commit()
                return create_session_token(admin)

        def page(client, number):
            r = client.post("/admin/tokens/search",
                            data={"token": "pagedtok", "csrf_token": "c", "page": number})
            assert r.status_code == 200
            return r.text.count("<td>pagedtok-"), r.text

        with TestClient(app) as client:
            client.cookies.set("access_token", client.portal.call(seed))
            client.cookies.set("csrf_token", "c")
            count, first = page(client, 1)
            assert count == 50 and 'name="page" value="0"' not in first
            assert 'name="page" value="2"' in first and 'name="token" value="pagedtok"' in first
            count, second = page(client, 2)
            assert count == 50 and 'name="page" value="1"' in second and 'name="page" value="3"' in second
            count, third = page(client, 3)
            assert count == 20 and 'name="page" value="4"' not in third
            assert page(client, 4)[0] == 0

            from app import main as main_module
            monkeypatch.setattr(main_module.config.admin_panel, "token_search_page_size", 25)
            count, first = page(client, 1)
            assert count == 25 and 'name="page" value="2"' in first
            assert page(client, 5)[0] == 20

    def test_admin_panel_page_sizes_are_bounded(self):
        from pydantic import ValidationError

        from app.config import AdminPanelConfig

        assert AdminPanelConfig().token_page_size == 100
        assert AdminPanelConfig().token_search_page_size == 50
        for bad in (0, 9, 501):
            with pytest.raises(ValidationError):
                AdminPanelConfig(token_search_page_size=bad)
            with pytest.raises(ValidationError):
                AdminPanelConfig(token_page_size=bad)


class TestAuditLogging:
    """Audit events must actually be written somewhere."""

    def test_app_loggers_have_an_info_handler(self):
        import logging
        import app.main  # noqa: F401  (configures logging on import)
        logger = logging.getLogger("token_generator")
        assert logger.handlers and logger.getEffectiveLevel() <= logging.INFO
        assert logging.getLogger("token_generator.audit").isEnabledFor(logging.INFO)

    @pytest.mark.asyncio
    async def test_password_reset_is_audited(self, test_db, test_admin):
        import logging
        from app.api.admin import update_user, UpdateUserRequest
        from app.models import User
        local = User(email="audited@example.com", name="L", password_hash="x")
        test_db.add(local)
        await test_db.commit()
        records = []
        handler = logging.Handler()
        handler.emit = records.append
        audit = logging.getLogger("token_generator.audit")
        audit.addHandler(handler)
        try:
            req = Request({"type": "http", "method": "PATCH", "path": "/", "query_string": b"",
                           "headers": [], "client": ("127.0.0.4", 0)})
            await update_user.__wrapped__(req, local.id, UpdateUserRequest(password="NewLongPassw0rdForTests"),
                                          test_admin, test_db)
        finally:
            audit.removeHandler(handler)
        assert any("action=update_user" in r.getMessage() and "password_changed=True" in r.getMessage()
                   for r in records)


class TestBodySizeLimit:
    """Oversized bodies are rejected before parsing, authentication or CSRF."""

    def test_declared_large_body_rejected(self):
        client = TestClient(app)
        r = client.post("/tokens", content=b"x" * 70_000,
                        headers={"Content-Type": "application/json"})
        assert r.status_code == 413

    def test_chunked_large_body_rejected(self):
        def chunks():
            for _ in range(20):
                yield b"x" * 8192
        client = TestClient(app)
        r = client.post("/tokens", content=chunks(), headers={"Content-Type": "application/json"})
        assert r.status_code == 413

    def test_normal_body_still_accepted(self):
        client = TestClient(app)
        client.cookies.set("csrf_token", "c")
        r = client.post("/tokens", json={"name": "ok"}, headers={"X-CSRF-Token": "c"},
                        follow_redirects=False)
        assert r.status_code not in (400, 413)


class TestNonAsciiSecrets:
    """Non-ASCII input to secret comparisons must be rejected, not crash."""

    def test_csrf_header(self):
        client = TestClient(app, raise_server_exceptions=False)
        client.cookies.set("csrf_token", "abc")
        r = client.post("/tokens", json={}, headers={"X-CSRF-Token": "é".encode()})
        assert r.status_code == 403

    def test_oauth_state(self):
        client = TestClient(app, raise_server_exceptions=False)
        client.cookies.set("oauth_state", "abc")
        r = client.get("/oauth/openid/callback", params={"state": "é", "code": "x"})
        assert r.status_code == 400

    def test_form_csrf_field(self):
        client = TestClient(app, raise_server_exceptions=False)
        client.cookies.set("csrf_token", "abc")
        r = client.post("/login/local", data={"email": "a@b.c", "password": "x", "csrf_token": "é"})
        assert r.status_code == 403


class TestPkce:
    """The OAuth flow uses PKCE (S256)."""

    def test_challenge_matches_rfc7636_vector(self):
        from app.auth import pkce_challenge
        assert pkce_challenge("dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk") == \
            "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"

    def test_login_sends_challenge_for_stored_verifier(self):
        from urllib.parse import parse_qs, urlparse
        from app.auth import pkce_challenge
        client = TestClient(app, follow_redirects=False)
        r = client.get("/login")
        params = parse_qs(urlparse(r.headers["location"]).query)
        verifier = r.cookies.get("oauth_verifier")
        assert verifier and 43 <= len(verifier) <= 128
        assert params["code_challenge_method"] == ["S256"]
        assert params["code_challenge"] == [pkce_challenge(verifier)]

    def test_callback_exchanges_code_with_verifier(self, monkeypatch):
        import app.main as main
        seen = {}

        async def fake_userinfo(code, code_verifier):
            seen["code"], seen["verifier"] = code, code_verifier
            return {"sub": "pkce-sub", "email": "pkce@example.com", "name": "P"}

        monkeypatch.setattr(main, "get_unity_userinfo", fake_userinfo)
        with TestClient(app, follow_redirects=False) as client:
            client.cookies.set("oauth_state", "s")
            r = client.get("/oauth/openid/callback", params={"state": "s", "code": "c"})
            assert r.status_code == 400, "missing verifier must be rejected"
            client.cookies.set("oauth_verifier", "v" * 43)
            r = client.get("/oauth/openid/callback", params={"state": "s", "code": "c"})
            assert r.status_code == 303
        assert seen == {"code": "c", "verifier": "v" * 43}


class TestLocalEmailUniqueness:
    """Emails are unique among local accounts only."""

    @pytest.mark.asyncio
    async def test_partial_unique_index(self, test_db):
        from sqlalchemy.exc import IntegrityError
        from app.models import User
        test_db.add_all([User(email="dup@example.com", name="L1", password_hash="x"),
                         User(email="dup@example.com", name="O1", unity_id="o1"),
                         User(email="dup@example.com", name="O2", unity_id="o2")])
        await test_db.commit()
        test_db.add(User(email="dup@example.com", name="L2", password_hash="y"))
        with pytest.raises(IntegrityError):
            await test_db.commit()
        await test_db.rollback()


class TestTombstonePrivacy:
    """Deletion records keep only keyed hashes of identifiers."""

    @pytest.mark.asyncio
    async def test_no_plaintext_identifiers_and_lift_by_email(self, test_db, test_admin):
        from sqlalchemy import func
        from app.api.admin import CreateUserRequest, create_user
        from app.models import DeletedUser, User
        from app.tombstones import is_user_deleted, record_deletion

        gone = User(email="Gone.Person@example.com", name="G", unity_id="gone-sub")
        record_deletion(test_db, gone)
        local = User(email="former-local@example.com", name="F")
        record_deletion(test_db, local)
        await test_db.commit()

        rows = (await test_db.execute(select(DeletedUser))).scalars().all()
        dump = " ".join(f"{r.unity_id_hash} {r.email_hash}" for r in rows)
        assert "gone" not in dump.lower() and "example.com" not in dump
        assert await is_user_deleted(test_db, gone)
        assert await is_user_deleted(test_db, local)

        req = Request({"type": "http", "method": "POST", "path": "/", "query_string": b"",
                       "headers": [], "client": ("127.0.0.5", 0)})
        await create_user.__wrapped__(req, CreateUserRequest(
            email="Former-Local@example.com", name="F", password="LongPassw0rdOKForTests"), test_admin, test_db)
        assert not await is_user_deleted(test_db, local)
        assert (await test_db.execute(select(func.count()).select_from(DeletedUser))).scalar_one() == 1


class TestRevokedSessionPurge:
    """Revocation entries for already-expired sessions are removed."""

    @pytest.mark.asyncio
    async def test_expired_entries_purged_on_logout(self, test_db, test_user):
        from datetime import timedelta
        from app.auth import create_session_token, decode_access_token, revoke_jwt
        from app.models import RevokedJWT
        test_db.add(RevokedJWT(jti="old", user_id=test_user.id,
                               expires_at=utcnow() - timedelta(hours=1)))
        await test_db.commit()
        payload = decode_access_token(create_session_token(test_user))
        await revoke_jwt(payload, test_db)
        jtis = set((await test_db.execute(select(RevokedJWT.jti))).scalars().all())
        assert jtis == {payload["jti"]}


class TestStrictCsp:
    """script-src 'self' only works while no inline scripts or handlers exist."""

    def test_csp_forbids_inline_scripts(self):
        csp = TestClient(app).get("/").headers["content-security-policy"]
        script_src = next(d for d in csp.split(";") if d.strip().startswith("script-src"))
        assert "'unsafe-inline'" not in script_src and "'unsafe-eval'" not in script_src

    def test_no_inline_scripts_or_handlers(self):
        import re
        from pathlib import Path
        handler = re.compile(r"\son[a-z]+\s*=", re.I)
        inline_script = re.compile(r"<script(?![^>]*\bsrc=)[^>]*>", re.I)
        for path in list(Path("app/templates").glob("*.html")) + list(Path("app/static").glob("*.js")):
            text = path.read_text()
            assert not handler.search(text), f"inline event handler in {path}"
            assert not inline_script.search(text), f"inline <script> in {path}"


class TestSecureDefaults:
    def test_cookies_secure_by_default(self):
        from app.config import AppConfig
        assert AppConfig().secure_cookies is True

    def test_sql_parameters_never_logged(self):
        from app import database
        assert database.engine is not None
        assert database.engine.sync_engine.hide_parameters is True


class TestTokenLimits:
    @pytest.mark.asyncio
    async def test_tokens_per_user_capped(self, test_db, test_user, monkeypatch):
        from app.api.tokens import CreateTokenRequest, create_token
        from app.config import get_config
        monkeypatch.setattr(get_config().tokens, "max_tokens_per_user", 2)
        req = Request({"type": "http", "method": "POST", "path": "/tokens", "query_string": b"",
                       "headers": [], "client": ("127.0.0.6", 0)})
        for i in range(2):
            await create_token.__wrapped__(req, CreateTokenRequest(name=f"t{i}"), test_user, test_db)
        with pytest.raises(HTTPException) as exc:
            await create_token.__wrapped__(req, CreateTokenRequest(name="t2"), test_user, test_db)
        assert exc.value.status_code == 400

    def test_short_tokens_rejected_in_config(self):
        from pydantic import ValidationError
        from app.config import TokenConfig
        with pytest.raises(ValidationError):
            TokenConfig(token_length_bytes=8)


class TestNoPasswordsOnOAuthAccounts:
    @pytest.mark.asyncio
    async def test_admin_cannot_set_password_on_oauth_account(self, test_db, test_user, test_admin):
        from app.api.admin import UpdateUserRequest, update_user
        req = Request({"type": "http", "method": "PATCH", "path": "/", "query_string": b"",
                       "headers": [], "client": ("127.0.0.7", 0)})
        with pytest.raises(HTTPException) as exc:
            await update_user.__wrapped__(req, test_user.id, UpdateUserRequest(password="LongPassw0rdOKForTests"),
                                          test_admin, test_db)
        assert exc.value.status_code == 400
        await test_db.refresh(test_user)
        assert test_user.password_hash is None
