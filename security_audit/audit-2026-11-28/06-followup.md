# Follow-up audit — 2026-11-28

Covers the areas listed as "Not covered" in `README.md`, at `main` `f24a57e`.
Three read-only reviewers, one per area. Every claim cites code they read or a
command they ran. The coordinator re-checked AUTH-01, AUTH-03, INF-01 and INF-02
against the source. No pytest proofs were written: no finding was exploitable.

Result: **no High or Medium findings.** Everything below is Low or Info.

## Findings

| ID | Sev | Location | Issue | Suggested fix |
|----|-----|----------|-------|---------------|
| APP-01 | Low (design) | `app/api/tokens.py:34-37`, `333-383`; `app/api/applications.py:23` | Any application member, not only owners, can rotate (receiving the new plaintext) or permanently delete tokens another member created. Intended per comment. | Limit rotate/delete to owners or `created_by_id`, or document it. |
| APP-02 | Low | `app/api/applications.py:308-337` | Removing a member (or leaving) revokes no tokens; a removed member keeps any plaintext they hold until expiry. | Document "rotate after removing a member", or offer revoking tokens with `created_by_id == member`. |
| APP-03 | Info | `app/api/tokens.py:191-205` | `revoke-all` only covers personal tokens (`user_id == user.id`); application tokens (`user_id=None`) survive. | Say so in the UI/response, or add an option to include them. |
| AUTH-01 | Low | `app/main.py:605-606`, `app/auth.py:278` | Session cookie `max_age` uses `jwt_expiration_hours` even for admins whose JWT lives `admin_jwt_expiration_hours`. JWT `exp` is enforced; the browser just keeps a dead cookie. | Derive `max_age` from the lifetime `create_session_token` uses. |
| AUTH-02 | Low | `app/admission.py:24-37` | Local login: 5/min per account, 10/min per IP, fixed windows, no longer window or backoff (~7,200 guesses/day per account spread over IPs; bcrypt + password strength mitigate). | Add a longer per-account window in its own config section. |
| AUTH-03 | Info | `app/auth.py:446-447`, `463-464` | With `oauth.trust_provider_emails` on, an unverified provider email can match `admin_emails` at account creation. | Warn about this in `docs/configuration.md`, or let only `admin_subjects` grant admin. |
| AUTH-04 | Info | `app/auth.py:268-269` | A deleted (tombstoned) user gets 403 and the cookie is not cleared. | Cosmetic. |
| INF-01 | Low | `.github/workflows/release.yml:189,198` | The release also pushes a mutable minor tag (`:X.Y`); the chart only rejects `latest`. | Document deploying by digest, or reject two-part tags in the chart. |
| INF-02 | Low | `templates/redis.yaml:100`, `templates/postgresql.yaml:110` | Datastores have a readiness probe but no liveness probe. | Add liveness probes or document why not. |

## Status

Fixed on branch `security/followup-hardening` (tests in
`tests/test_followup_hardening.py`): APP-02, APP-03, AUTH-01, AUTH-02, AUTH-04.
Open: APP-01 (design decision), AUTH-03, INF-01, INF-02.

## Verified sound

- **Applications/tokens:** every `/tokens/{id}` route filters in SQL and returns 404
  (no cross-user access, no existence leak); member role changes, member addition and app
  deletion need owner; last owner protected / orphaning notifies admins; invitations link
  only to a uniquely held verified email; `max_tokens_per_user` enforced under row locks;
  expiry bounded on create/renew/rotate; renew cannot un-revoke; plaintext only in
  create/rotate responses.
- **OAuth:** 128-bit state compared in constant time, PKCE, fixed redirect URI, no open
  redirect (`is_join_code`), `follow_redirects=False`, strict response models; accounts
  linked by subject only, never email; tombstones checked before and after create.
- **Sessions:** HS256 pinned, required claims, strong distinct secrets enforced in
  production; jti revocation, tombstone and `session_epoch` checked in
  `get_current_user`, so they apply to page loads as well as the API; epoch bumped on
  password/role change; logout blacklists the jti and fails 503 rather than lying;
  local login is CSRF-checked, rate-limited fail-closed, timing-safe and generic.
- **Helm:** `security_render.py` passes; default render fails closed without a Redis
  secret; every workload is non-root, read-only root filesystem, `drop: [ALL]`, no
  privilege escalation, seccomp, no service-account token; 4 NetworkPolicies with
  Ingress and Egress; credentials through `secretKeyRef`; CronJobs `Forbid` concurrency.
- **CI:** `contents: read` by default, elevated per job only; no `pull_request_target`;
  no `${{ github.event.* }}` in `run:`; all actions pinned to SHAs;
  `persist-credentials: false`; release requires tag/version match, ancestry to main,
  green CI, the `release` environment, and never overwrites a published version.

## Still not covered

GitHub settings that live outside the repository (`release` environment reviewers,
tag and branch protection) and live-deployment behaviour (no running cluster or browser).
