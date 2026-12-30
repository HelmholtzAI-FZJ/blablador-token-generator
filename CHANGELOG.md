# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[semantic versioning](https://semver.org/).

## [1.17.0](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/compare/v1.16.0...v1.17.0) (2026-12-30)


### Added

* **admin:** show the version in the admin header ([#116](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/issues/116)) ([614b747](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/commit/614b7473dc5c8d26083fa09d76577a1b6985141a))

## [1.16.0](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/compare/v1.15.0...v1.16.0) (2026-12-30)


### Added

* **rates:** support regular expressions for banned domains ([#114](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/issues/114)) ([fce5f99](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/commit/fce5f99154002c80639db5e070b1c7e6474e5828))

## [1.15.0](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/compare/v1.14.1...v1.15.0) (2026-12-23)


### Added

* allow rate categories on applications ([#108](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/issues/108)) ([609b169](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/commit/609b16989379e299151fa2137f5947c333b12017))

## [1.14.1](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/compare/v1.14.0...v1.14.1) (2026-12-22)


### Fixed

* **api:** report application info on /api/v1/user and assess new SQLite CVEs ([#106](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/issues/106)) ([0418cb2](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/commit/0418cb27ed1d825583251d8c6314ae7e31651ff3))

## [1.14.0](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/compare/v1.13.1...v1.14.0) (2026-12-18)


### Added

* **gateway:** publish rate categories to the API gateway ([#100](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/issues/100)) ([2ef4f19](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/commit/2ef4f1997a5345b3da2979d3716944581d57c8c0))

## [1.13.1](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/compare/v1.13.0...v1.13.1) (2026-12-18)


### Fixed

* **ui:** label the sign-in button "Login" ([#98](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/issues/98)) ([c1ad0d1](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/commit/c1ad0d1b65a796f7b73f1117cb1e8a14bac581de))

## [1.13.0](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/compare/v1.12.0...v1.13.0) (2026-12-18)


### Added

* **roles:** roles limit which models the API gateway shows ([#95](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/issues/95)) ([dec8cc3](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/commit/dec8cc372a1803e750368ad23a667c615853348e))

## [1.12.0](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/compare/v1.11.1...v1.12.0) (2026-12-18)


### Added

* **courses:** allow courses of up to 100 days ([#93](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/issues/93)) ([6ead09e](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/commit/6ead09eb78d637d82f084dd9ba7c840dfceabdda))

## [1.11.1](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/compare/v1.11.0...v1.11.1) (2026-12-17)


### Fixed

* **mail:** finish sending mail before shutting down ([#91](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/issues/91)) ([1acb0ce](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/commit/1acb0ceb7e933d5e5848d6fcd99100017fefebf1))

## [1.11.0](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/compare/v1.10.0...v1.11.0) (2026-12-17)


### Added

* **admin:** show the number of items in every list ([#86](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/issues/86)) ([10c55a4](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/commit/10c55a4e1bd9af6c7a3c8e02befecb344801c7e3))
* **rates:** ban users by email domain ([#89](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/issues/89)) ([df4d5ea](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/commit/df4d5ea355874865c4ffcd6771b1a277ae488343))


### Fixed

* **deploy:** install the shadow security update ([#87](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/issues/87)) ([01b8dfc](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/commit/01b8dfca1f131863024dc9a9cad41412ff43b371))

## [1.10.0](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/compare/v1.9.0...v1.10.0) (2026-12-14)


### Added

* **accounts:** link logins, per-admin mail preferences and pending requests first ([#84](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/issues/84)) ([44e3271](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/commit/44e3271eea5d6b93178dadf30499843dab51ff31))

## [1.9.0](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/compare/v1.8.0...v1.9.0) (2026-12-11)


### Added

* rate categories per user, course descriptions and new-account mail ([#77](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/issues/77)) ([409b6a1](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/commit/409b6a11da190665eedf6afee885d300c32c6c4b))

## [1.8.0](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/compare/v1.7.1...v1.8.0) (2026-12-10)


### Added

* **courses:** tie teacher roles to a course and end them with it ([#69](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/issues/69)) ([71b63b1](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/commit/71b63b10cd4d386f73d523b8703c3601826894ec))


### Fixed

* **ci:** rebuild the datastore images only when they changed ([#74](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/issues/74)) ([4e4553e](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/commit/4e4553ee099431c9cb02248d4c4bdf5aa8d8f3b3))

## [1.7.1](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/compare/v1.7.0...v1.7.1) (2026-12-10)


### Fixed

* **ci:** finish interrupted releases and retry registry logins ([#58](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/issues/58)) ([47dd70c](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/commit/47dd70cbe2489da9c5abf7c8ba8bfdcde3b56e6a))
* **ci:** reuse published images when re-running a release ([#60](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/issues/60)) ([1b987cc](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/commit/1b987cc6eb7e2fc7e5c34bc869c690a7cf86e510))
* **deploy:** install the glibc security update ([#62](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/issues/62)) ([600b76e](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/commit/600b76eabf5b69cefd258632d480e8029a234164))

## [1.7.0](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/compare/v1.6.1...v1.7.0) (2026-12-08)


### Added

* **ci:** hand a published release to the GitOps repository ([#57](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/issues/57)) ([cb1477e](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/commit/cb1477e0c5481e757354575501306c0f733dd150))
* **helm:** protect data volumes from GitOps pruning ([#53](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/issues/53)) ([b4bd097](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/commit/b4bd097b2642752fa1a252615d74152b3d4e5c0f))


### Changed

* update filelock to 4.3.3 ([#55](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/issues/55)) ([4b84ebe](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/commit/4b84ebea2fe000cf63bdf67ef124347e97de455c))

## [1.6.1](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/compare/v1.6.0...v1.6.1) (2026-12-03)


### Fixed

* **security:** close the December 2026 audit findings ([#46](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/issues/46)) ([28cf77e](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/commit/28cf77e65c74e7438bdd8fbd9b0359fbb3188ec1))

## [1.6.0](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/compare/v1.5.0...v1.6.0) (2026-12-02)


### Added

* admin-defined roles, token descriptions and app key hand-off ([#35](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/issues/35)) ([815f6df](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/commit/815f6df4c2393804cb598e8aec0146137fdd7b9b))
* **courses:** teacher-role requests and course mail notifications ([#32](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/issues/32)) ([48d1b83](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/commit/48d1b83d8958653ae57e610c67a05924cec56eca))


### Fixed

* **tests:** use the CSRF cookie set by the page in local sign-in tests ([#43](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/issues/43)) ([1f32b54](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/commit/1f32b542ea48d4a3e1086bbc3fc4d0e297144878))

## [1.5.0] - 2026-11-30

### Added

- Course quotas. A teacher requests a token limit per student and per course
  when creating a course (or later, after a rejection, with **Request
  quota**); an administrator approves it as requested or changed, sets the
  rate-limit factor `rateK` (strictly between 0 and 1), or rejects it with a
  note. Students get tokens, and invitations can be sent, only once it is
  approved. Validation and `/api/v1/user` report a course token's
  `policy.rateK` and `quota.student_limit` / `quota.course_limit`. New
  settings `courses.require_quota_approval` (default `true`),
  `max_student_limit`, `max_course_limit` and `default_rate_k`. Migration
  0010; existing courses count as approved, without limits.

### Changed

- The admin token search also matches the token name, application name, and
  the user's name and email, showing matches newest first, 50 per page. The page sizes of the
  token list and search are set in the new `admin_panel` configuration section.

## [1.4.0] - 2026-11-30

### Added

- Courses, for teachers handing out short-lived tokens to a class. An
  administrator marks an account as a teacher; the teacher creates a course
  with a date range (at most 21 days) and a number of seats (at most 60),
  accepts the course terms and gets a join link. Each student signs in, opens
  the link and gets one token, `blablador-course-<hex>`, valid from the first
  day until the end of the last day (UTC). A link opened before signing in is
  resumed after sign-in. Claimed seats are never given back, so the link
  stops working once the course is full. A teacher runs one course at a time.
- Validation reports course tokens as `token_type: "course"` with a `course`
  object (`id`, `name`, `starts_at`, `ends_at`), and refuses them before the
  course starts, after it ends and once it is closed. Every use of a course
  token is counted (`use_count`) so teachers can spot shared tokens.
- Teachers see who joined, each token's last use and use count, and can revoke
  one student's token, replace the join link, or revoke everything and close
  the course. Administrators list and suspend courses. Removing the teacher
  role or deleting the teacher's account closes their active course.
- Teachers can have the service mail invitations (with `smtp.enabled`): one
  single-use link per address that shows the student their token once,
  without an account or sign-in, each holding a seat until claimed or
  cancelled. The token is recorded against the address (validation reports
  it as `email` and `course.student_email`, with `course.student_id` for
  per-student limits) and moves to the student's account when they sign in
  with that address verified by JSC. Teachers see usage per address, never
  tokens; they can revoke one student's token or reissue a lost one without
  using another seat. `courses.admin_can_view_invitation_links` (testing)
  lets administrators open unused links. Invitations are from an editable template (`courses.invitation_subject`,
  `courses.invitation_body`). The link, the dates and a footer naming the
  teacher (`courses.invitation_footer`, which teachers cannot change) are
  always added; replies go to the teacher. Invitations can be
  resent (`courses.max_invitation_sends`) or cancelled, and failed deliveries
  are shown. Links are not tied to the address.
- `python -m app.manage purge-course-tokens` and the chart's `coursePurge`
  CronJob delete the tokens of courses that ended more than
  `courses.retention_days` ago.
- The dashboard is split into tabs: Tokens, My courses (teachers) and
  Applications. The active tab is kept in the address, so reloading after an
  action stays on it.
- The admin panel has an Applications tab listing every application with its
  owners, member count and tokens, searchable by name or member email
  (`GET /api/admin/applications`). Orphaned ones come first, with the take
  over and delete actions.
- Courses can be deleted, with their tokens, students and invitations: by
  their teacher once closed or ended, and by administrators at any time.
  Deletions are audit-logged.
- Pages that show a new token (the dashboard and the course token page) have
  copy buttons next to the token and a ready-to-paste `curl` command that
  tries it: against this service's `/api/v1/user` (which checks the token and
  names its owner) unless `blablador.test_url` names another endpoint. On the dashboard the command follows the View/Hide
  state; Copy always copies the real one.
- Using a mailed invitation creates (or reuses) a **course user** for the
  address, which owns the token and appears on the admin Users tab with a
  Course badge. Course users cannot sign in and cannot be given a password,
  admin or teacher role; validation marks them (`user.course_user`). Signing
  in with JSC and the same verified address moves their seats and tokens to
  the real account and removes the course user. An existing password account
  with the address receives the token directly. Migration 0008 adds
  `users.is_course_user`; migration 0009 gives tokens of invitations used
  before that a course user and a seat.
- The admin Courses tab's **Students** panel lists everyone with a seat,
  whether they joined through the shared link or an invitation, and the
  invitations; teachers' Students panel shows how each student joined.
- Deleting a course user removes them from their courses; their invitations
  then show "account deleted" and can be reissued. Course users leave no
  deletion record, so the address can be invited again.
- Rejected tokens get an RFC 6750 answer: `WWW-Authenticate: Bearer
  error="invalid_token", error_description="…"` and a JSON body with
  `valid: false`, `error`, a machine-readable `reason` (`malformed`,
  `unknown_or_revoked`, `expired`, `course_closed`, …) and a readable
  `error_description`. `detail` is kept. A malformed token's explanation now
  names both token forms and the expected length.
- Pages that show a new token have a "Test your token" box with the curl
  command and what a working and a failing token answer look like.
- `courses.max_invitation_sends: 0` removes the per-invitation send limit
  (for testing); `rate_limits.course_invite` still limits sending.
- Invitation subjects always name the course: `{course}` in the subject is
  filled in, and a subject without the name gets it in front. The default
  is `Blablador access for the course {course}`.
- Teachers can add students to a running course (**Add students**, the
  former "Invite by email") and change its seats (**Seats**,
  `PATCH /courses/{id}`), up to `courses.max_seats` and never below the
  seats in use.
- `/api/v1/user` reports the token's `email` at the top level, as
  `/api/v1/auth/validate` does.
- Administrators can search users by part of their email, name or OAuth
  subject (search box on the Users tab; `q` on `GET /api/admin/users`).
- Configuration: `courses.*`, `rate_limits.course_join` and
  `rate_limits.course_invite`. Courses are off
  until `courses.enabled` is set.

### Changed

- The chart runs one Uvicorn worker per pod (`workers: 1`, was 2). With the
  default half-CPU limit a second worker added no throughput but about
  120 MiB plus a supervisor process, leaving pods at 216 of 256 MiB; one
  worker uses about half of that. Scale with `replicaCount`.
- Course tokens do not count towards `tokens.max_tokens_per_user`, cannot be
  renewed or rotated, and get no expiry reminders.
- Migration 0006 adds `users.is_teacher`, the `courses`, `course_seats` and `course_invitations`
  tables, and `tokens.course_id` and `tokens.use_count`; migration 0007 lets
  a token belong to an invitation and keeps test links
  (`tokens.course_invitation_id`, `course_invitations.link`). It is safe during a
  rolling upgrade: 1.3.x instances reject course tokens as malformed.

### Fixed

- The documentation said the container risk assessments expire on
  2026-11-10, but the renewed assessments in
  `security_audit/container-risk-exceptions.json` expire on 2026-12-11. The
  deployment checklist, the monitoring guide and the security records now
  agree with the file that CI actually reads.

### Security

- Removing someone from an application can now also revoke the application
  tokens they created or last rotated (`?revoke_tokens=true`; the dashboard
  asks). Rotating an application token now records who holds its value.
- "Revoke all" reports how many application tokens still work and can revoke
  them too (`?include_applications=true`; the dashboard asks).
- The session cookie now expires with the session: one hour for admins
  instead of 24.
- Local sign-in has a second per-account window,
  `rate_limits.local_login_account_sustained` (default `30/hour`).
- A deleted account's response clears its session cookie.
- The follow-up security audit is recorded in
  `security_audit/audit-2026-11-28/`.

## [1.3.2] - 2026-11-25

### Fixed

- Creating an application with an empty description fails with a 500. The
  dashboard sends `"description": null`, and the display-text validator ran on
  the optional union and iterated `None`. Optional fields now pass `None`
  through instead of raising.

## [1.3.1] - 2026-11-20

### Added

- `/api/v1/auth/validate` reports the user's `email` at the top level of the
  response, next to `valid` and `user_id`, so gateways that already parse other
  identity providers' replies find it without descending into `user`. It is
  `null` for application tokens, which authenticate an application rather than a
  person; the nested `user.email` is unchanged.

## [1.3.0] - 2026-11-19

### Added

- **Expiry warnings by mail.** `notifications.expiry_reminders` (off by
  default) and the chart's `expiryReminders` CronJob send one message per token
  and threshold (`notifications.warning_days`, default 30/7/1 days) through
  `python -m app.manage notify-expiring-tokens`, which also accepts
  `--dry-run`. Application tokens go to their owners who have signed in and to
  their creator while that account exists; the tightest warning sent is stored
  on the token, so a daily run does not repeat itself. Requires
  `smtp.enabled`.
- The chart injects `SMTP_PASSWORD` from `smtpPasswordSecret` into the
  application and the reminder Job, so the password stays out of values.

### Fixed

- Renewing a token — or rotating it with a new expiry — starts a new expiry
  warning cycle. The stored threshold used to survive the new expiry and could
  suppress every later reminder for that token, including the 1-day warning.

### Security

- **PostgreSQL datastore image rebuilt on `postgres:16-alpine` 16.16.** The
  pinned base carried 30 HIGH findings (CVE-2026-116304 … CVE-2026-14661) that
  the container risk gate now blocks. A minor-version bump inside 16 keeps the
  on-disk format compatible. Trivy and Grype both report no unreviewed HIGH or
  CRITICAL finding on the rebuilt image.

## [1.2.1] - 2026-11-16

### Fixed

- **Helm chart: `imagePullSecrets` reached only the application.** PostgreSQL,
  Redis and the backup Job ignored it and were pulled anonymously, so the
  chart could not run against a private registry. Every workload now uses the
  global list, and `postgresql.imagePullSecrets` / `redis.imagePullSecrets`
  add per-component entries, deduplicated by name.

### Security

- `opentelemetry-api` 1.45.1 → 1.45.2 (CVE-2026-126360), pulled in
  transitively by FastAPI.

## [1.2.0] - 2026-11-12

### Added

- **Shared applications.** Applications have owners and members instead of a
  single owner. Owners add people by email (an address without an account
  joins when someone signs in with it verified; responses never reveal
  whether an account exists), change roles and delete the application;
  members manage its tokens. Endpoints under
  `/applications/{id}/members`; a People panel on the dashboard.
- **Orphaned applications.** When the last owner leaves or their account is
  deleted, the application passes to the administrators: a warning in the
  admin panel, with take-over and delete
  (`/api/admin/applications/...`), and an email if configured.
- `smtp` settings (and `SMTP_PASSWORD`) for those emails; disabled by
  default.

### Changed

- Application tokens belong to the application, not their creator: they
  survive the creator leaving or being deleted. Validation reports the
  creator as `user` while their account exists, else `null`. Each
  application has its own `tokens.max_tokens_per_user` budget.
- `POST /tokens/revoke-all` and an administrator's revoke-credentials revoke
  personal tokens only.
- Migration `0004` replaces `applications.user_id` with memberships. It is
  not compatible with 1.1.0 instances during a rolling upgrade: stop them
  first if applications are in use.
- SQLite migrations run with foreign keys switched off, so rebuilding a table
  no longer cascade-deletes the rows referencing it.

## [1.1.0] - 2026-11-11

### Added

- **Application tokens.** Users register applications (`/applications`) and
  issue tokens owned by them; validation reports the application. New
  setting `tokens.max_applications_per_user` (default 20). Migration `0003`.
  The dashboard has an Applications section and a "Belongs to" choice when
  creating a token; token lists in the dashboard and admin panel show the
  application.
- `GET /api/v1/auth/validate`, for gateways limited to `GET` subrequests.
- `GET /api/v1/user`: the token's owner, token type and application.
- Validation responses include `token_type`, `user` (`id`, `email`, `name`)
  and `application`.

### Changed

- Releases publish the images and the Helm chart only to the JSC registry
  (`registry.jsc.fz-juelich.de/kaas/rke2-clusters/blablador/`), no longer to
  GHCR. `JSC_REGISTRY_USER` and `JSC_REGISTRY_TOKEN` are required.

### Security

- certifi 2026.10.23 (PYSEC-2026-4320) and a refreshed `python:3.12-slim`.
- Container risk assessments renewed to 2026-12-11, with new assessments
  for `libsqlite3-0` and `zlib1g`.

## [1.0.0] - 2026-10-16

First production release. It contains the remediation of the October 2026
security audit ([report](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/blob/main/security_audit/REPORT.md)), the production
hardening listed below, and the fixes of a follow-up security audit
([report](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/blob/main/security_audit/REPORT-2026-10-17.md)).

### Upgrade notes

- **Schema migrations.** The schema is now managed with Alembic. The service
  migrates at startup (set `database.auto_migrate: false` to run
  `python -m app.migrate` yourself). Databases created by `create_all` since
  October 2026 are adopted automatically; older schemas are refused with an
  explanation. Back up the database first.
- **PostgreSQL and Redis are required in production**, both over verified TLS.
  The chart no longer accepts `latest` images, wildcard proxy trust, missing
  NetworkPolicy peers or missing TLS/credential Secrets.
- **Redis outages no longer fail readiness.** `/readyz` only requires the
  database and reports `"rate_limit_storage": "degraded"` when Redis is
  unreachable; alert on that and on `action=admission_storage_failed`.
- API responses now carry timestamps with an explicit `+00:00` offset.
- The chart's startup probe now allows 180 seconds (`startupProbe`), enough for
  a pod to wait for another pod's migration; migration connections wait up
  to 30 seconds for locks.
- **Redis 8.** The hardened Redis image is based on Redis 8.10 (Alpine 3.23)
  instead of 7.4 (Alpine 3.21, end of support 2026-11-01). Redis holds only
  rate-limit counters, which reset on the switch.
- **Stricter production checks.** `FORWARDED_ALLOW_IPS` and
  `token_validation_exempt` must be addresses or networks written without
  host bits and at most `/8` wide; database and Redis URLs must not repeat a
  query parameter; the database role must not be able to read all data,
  call server-file functions or change server parameters. Fix such settings
  before upgrading, or startup refuses them.
- **Chart.** The chart `version` now equals the release version. Unknown
  top-level values are refused, and `shutdownDelaySeconds` must be at least
  5 seconds shorter than `terminationGracePeriodSeconds`.
- **PostgreSQL administrator.** New volumes accept the administrator only
  inside the database pod; the restore procedure runs that step with
  `kubectl exec`. For existing volumes, see the
  [upgrade guide](https://helmholtzai-fzj.github.io/blablador-token-generator/operations/upgrades/#postgresql-volumes-from-older-charts).
- **Docker Compose.** The application sits on a fixed `edge` network whose
  gateway is the trusted proxy (`FORWARDED_ALLOW_IPS` default
  `172.30.240.1`), and PostgreSQL and Redis on an internal network. If you
  set `FORWARDED_ALLOW_IPS` yourself, check that the access log shows
  clients' addresses.
- **Local accounts** are refused while `local.enabled` is false.
- **Releases** are made from tags on commits of `main` whose CI passed; the
  publishing jobs use the `release` environment (add reviewers there).

### Added

- Alembic migrations (`app/migrations`) with automatic, lock-protected
  startup migration and a `python -m app.migrate [upgrade|check|current]`
  command.
- Operator commands: `python -m app.manage create-local-admin` and
  `grant-admin`, for deployments without OAuth and for regaining
  administrator access.
- Access log: one line per request with route template, status, duration and
  client address; never query strings (`app.access_log`).
- Admin UI: grant or remove administrator rights, OAuth subjects shown for
  each account, paging through all tokens.
- Credential containment: rotate a token, revoke all of one's own tokens and
  sessions, administrator revocation of another account's credentials,
  restoration of a disabled OAuth subject.
- Helm: optional nightly PostgreSQL backups (`postgresql.backup`), graceful
  rollouts (`shutdownDelaySeconds`, `terminationGracePeriodSeconds`), a
  disruption budget, a values schema and CI values.
- Container images carry OCI labels (source, version, revision).
- Documentation website (`docs/`, published with GitHub Pages).

### Changed

- The service keeps serving when Redis is unavailable: admission falls back to
  per-process limits and retries Redis every 5 seconds. The per-account local
  password limiter still fails closed. This deliberately reverses the audit's
  fail-closed choice; see [Security](https://helmholtzai-fzj.github.io/blablador-token-generator/security/#deliberate-changes-since-the-audit).
- The validation API (`/api/v1/`) never needs a CSRF token; a call without a
  bearer token gets `401` with `WWW-Authenticate: Bearer`, and the scheme is
  matched case-insensitively.
- Failed sign-ins (cancelled at the identity provider, expired state, disabled
  account, provider outage) and unknown pages show an HTML page with the right
  status instead of JSON.
- Dependencies updated (FastAPI 0.143, Starlette 1.8, Pydantic 2.14,
  SQLAlchemy 2.1, Uvicorn 0.54).

### Fixed

- Dashboard and admin pages showed times shifted by the viewer's UTC offset.
- `/login` redirected to a broken URL when no OAuth client was configured.
- `uv sync` failed because setuptools found several top-level packages.
- The image build pinned an exact Debian package version, which breaks as
  soon as Debian publishes the next security update.

### Security

- All findings of the October 2026 audit (F01-F34) are fixed in code,
  deployment templates and tests; see the [report](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/blob/main/security_audit/REPORT.md)
  for what still needs evidence from the real environment.
- Follow-up audit (F35-F69, none critical or high); see its
  [report](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/blob/main/security_audit/REPORT-2026-10-17.md).
  Among the fixes:
  - Releases publish exactly the scanned images: built once without caches
    by a job without credentials, scanned per architecture, pushed by a
    separate job; tags only from `main` after CI; no overwriting.
  - A hung Redis no longer causes bursts of 503 for users, the gateway and
    readiness; a full Redis shows as degraded.
  - Docker Compose behind a host proxy no longer puts every client into one
    rate-limit budget.
  - The Redis TLS check could be bypassed with repeated URL parameters; the
    database role check missed whole-cluster and server-file privileges;
    proxy trust accepted entries that Uvicorn ignores or that trust everyone.
  - NUL characters no longer cause errors on PostgreSQL; names refuse
    invisible formatting characters.
  - WebSocket handshakes (unlimited, logged with query strings) are refused;
    FastAPI's own tracing, which records OAuth codes, is off.
  - The last-administrator rule counts only administrators who can sign in.
  - Migrations start without the schema lock when nothing is pending, and
    adopt old databases only when their schema matches.
  - The backup job retries until the database is reachable and deletes only
    its own dumps; long release names no longer break the database pod.
  - Fuller audit trail, safer restore and upgrade procedures.

[1.4.0]: https://github.com/HelmholtzAI-FZJ/blablador-token-generator/releases/tag/v1.4.0
[1.2.1]: https://github.com/HelmholtzAI-FZJ/blablador-token-generator/releases/tag/v1.2.1
[1.2.0]: https://github.com/HelmholtzAI-FZJ/blablador-token-generator/releases/tag/v1.2.0
[1.1.0]: https://github.com/HelmholtzAI-FZJ/blablador-token-generator/releases/tag/v1.1.0
[1.0.0]: https://github.com/HelmholtzAI-FZJ/blablador-token-generator/releases/tag/v1.0.0
