# Security audit — 2026-11-28

Follow-up audit of the 1.4.0 tree (`main` at `f24a57e`, squashed merge of the
courses branch). This file records what was verified, by whom (nobody but the
coordinator, see below), and what is still open.

## Why this audit is smaller than planned

The audit was run with a swarm of subagents in plan mode. That was a mistake:
plan mode also blocks `bash`, so the investigators could not run `rg` or
`sed -n` and re-read whole files serially. Workers reached 2-4M tokens with
no finding and the session was abandoned. Subagent spawning then broke
outright (`could not start the subagent: No such file or directory (os error 2)`
from both the swarm and the task tool, after the Blablador app was replaced
mid-session), so the remaining work was done by the coordinator directly.

Consequence: **everything below was checked by hand, one command at a time.**
It is narrow but it is verified. Reports produced by workers during the
aborted phase were checked and one of them was found to be substantially
fabricated; it is not filed here (see "Discarded" below).

## Verified findings

### AUD-01 — Stale assessment-expiry date in security documentation

Severity: Low (documentation; no runtime effect). Status: confirmed.

`security_audit/container-risk-exceptions.json` carries 56 `not_affected`
assessments, all expiring **2026-12-11**. That commit (`134ad9c`, "security:
renew container risk assessments to 2026-12-11") updated the JSON and
`security_audit/CONTAINER_VULNERABILITIES.md`, but not the documents that
quote the date, which still say **2026-11-10**:

- `docs/deployment/checklist.md:53` — an operator checklist item that says CI
  fails after 2026-11-10
- `docs/operations/monitoring.md:88` — the monitoring/alerting trigger table
- `security_audit/REPORT.md:107`
- `security_audit/OPERATIONS.md:97`
- `security_audit/evidence/README.md:23`
- `security_audit/REPORT-2026-10-17.md` (historical record — arguably fine as
  it stands)

Impact: from 2026-11-11 the docs claim the CI gate is failing when it is not.
The authoritative gate is `reviewed_exceptions()` in
`helm/blablador-token-generator/tests/container_risk_gate.py:15-19`, which
reads `entry["expires"]` from the JSON only, and it passes today:

```
$ .venv/bin/python helm/blablador-token-generator/tests/container_risk_gate.py \
    security_audit/evidence/final-app-trivy.json \
    security_audit/container-risk-exceptions.json
No unreviewed HIGH or CRITICAL container vulnerabilities or secrets
exit=0
```

Operational risk: the renewal on 2026-12-11 is now due in 13 days. An
operator reading `checklist.md` believes the next renewal was 2026-11-10 and
may discount the date; a monitoring alert keyed to the documented date fires
on the wrong day.

Fix: update the five non-historical references to 2026-12-11, and make the
date single-sourced. A test that asserts the documents agree with the JSON
would prevent the next drift.

### AUD-02 — CSP allows inline styles

Severity: Low (no script gadget found). Status: confirmed, unchanged from the
earlier audit; listed for completeness, not a new finding.

`app/security_headers.py:10` sets `style-src 'self' 'unsafe-inline'`.
`script-src` is `'self'` with no `unsafe-inline`, so this is style-only. No
path was found from inline CSS to script execution in the templates.

## Verified as sound (so nobody re-hunts it)

Each of these was checked with a command in this repository on 2026-11-28.

- **Admin authorization is complete.** `app/api/admin.py` declares
  `APIRouter(prefix="/api/admin", tags=["admin"])` at line 32 with no
  router-level guard, so every route must carry its own. All **19** routes
  do: each signature contains `Depends(get_current_admin)`.
  `get_current_admin` (`app/auth.py:300-306`) checks `user.is_admin` and logs
  `admin_access_denied` before raising 403.
- **Course ownership.** `teacher_course()` (`app/api/courses.py:124-132`)
  filters `Course.id == course_id, Course.teacher_id == user.id` and returns
  404 otherwise, so a teacher cannot address another teacher's course and
  cannot distinguish "not yours" from "does not exist".
  `active_teacher_course()` (`:657-665`) additionally requires
  `user.is_teacher` and an active course.
- **Invitation codes.** Generated with `secrets.token_hex`
  (`app/api/courses.py` / `app/courses.py:33-36`), stored only as HMAC
  digests (`join_code_hash`, `invite_code_hash`, `app/courses.py:29-40`),
  unique-constrained (`app/models.py:134`, `:181`), single-use
  (`invitation.code_hash = None` on claim), and shape-checked before any
  query (`is_join_code`, `app/courses.py:54-55`). Concurrent double-accept is
  stopped by the seat `UniqueConstraint("course_id", "user_id")`
  (`app/models.py:152`) with `IntegrityError` rolled back to a 409
  (`app/api/courses.py:417-456`).
- **Invitation acceptance is not a privilege escalation.** `accept_invitation`
  (`app/api/courses.py:474-527`) issues only a token bound to
  `course_id`, tied to the invited address's course user, and requires the
  course to be active and to have a free seat
  (`join_problem`, `app/courses.py` / `app/api/courses.py:405-415`).
- **Course tokens carry no extra privilege.** They cannot be renewed
  (`app/api/tokens.py:295-296`) or rotated (`:346-347`), they are excluded
  from the personal `max_tokens_per_user` count (`:139-141`), and validation
  refuses them outside the course window
  (`course_problem`, `app/api/validate.py:144-151`). A token's shape must
  agree with its record (`app/api/validate.py:197`).
- **CSRF double-submit** is constant-time and fails closed
  (`app/main.py:399-402`), and both form endpoints declare the field.
- **The container risk gate itself** enforces a `not_affected` status and a
  non-empty reason (`container_risk_gate.py:12-14`), a maximum 120-day
  assessment lifetime (`:15-18`), and expiry (`:19`); its self-test passes
  (`--self-test`).

## Discarded, and why

A worker report filed as `06-infra-deploy.md` during the aborted phase was
checked and is **not** included in this directory. Three of its four findings
fail direct verification:

- INF-01 quoted a `ClusterAdmissionPolicy` with `allowedRegistries` at
  `values.yaml:85-97`. `grep -rn "allowedRegistries\|ClusterAdmissionPolicy" helm/`
  returns nothing; lines 85-97 are the `coursePurge` CronJob block.
- INF-02 quoted a network-policy comment containing "25/465/587 are
  intentionally left out". `grep -rn "465" helm/` returns nothing.
- INF-03 claimed the app Deployment does not mount the config Secret.
  `templates/deployment.yaml:127-130` mounts it at `/app/config`, read-only.

The report's own method note states it never ran `helm template`. Treat any
claim from that phase as unverified.

## Not covered

The follow-up in `06-followup.md` has since covered the areas below (no High or
Medium findings). Originally these areas were not reached:

- `app/api/applications.py` — shared-application membership and what a
  non-owner member can do
- OAuth callback details beyond `get_current_admin`'s dependency
- session JWT issuance (`create_session_token`), `session_epoch` and jti
  revocation coverage on cookie-authenticated page loads
- `app/api/tokens.py` and `app/api/admin.py` beyond the authorization scan
- Helm chart rendering (no `helm template` was run)
- CI/CD workflow contents

## Recommended next steps

1. Fix AUD-01 (five files) and add the drift test.
2. Renew or re-justify the 56 assessments before 2026-12-11.
3. Audit `app/api/applications.py` membership next: it is the remaining area
   where one user's action affects another user's data and nothing has been
   verified.
