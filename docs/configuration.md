# Configuration reference

Configuration is one YAML file, read from `CONFIG_PATH` (default:
`config.yaml` in the repository root; `/app/config/config.yaml` in the
container image). Start from
[`config.yaml.example`](https://github.com/HelmholtzAI-FZJ/blablador-token-generator/blob/main/config.yaml.example).
Unknown keys are rejected, so a typo stops the service from starting instead of
being ignored.

## Environment variables

Secrets and deployment-specific values can come from the environment instead
of the file; the environment wins.

| Variable | Overrides |
| --- | --- |
| `APP_ENVIRONMENT` | `app.environment` |
| `JWT_SECRET_KEY` | `app.secret_key` |
| `TOKEN_HASH_KEY` | `app.token_hash_key` |
| `OAUTH_CLIENT_SECRET` | `oauth.client_secret` |
| `SMTP_PASSWORD` | `smtp.password` |
| `MODEL_ACCESS_GATEWAY_TOKEN` | `model_access.gateway_token` |
| `DATABASE_URL` | `database.url` |
| `DATABASE_SSL_CA_FILE` | `database.ssl_ca_file` |
| `RATE_LIMIT_STORAGE_URI` | `rate_limits.storage_uri` |

The process launchers read a few more: `WORKERS` (Uvicorn worker processes,
1–32, default 2), `FORWARDED_ALLOW_IPS` (proxies whose `X-Forwarded-*` headers
are trusted, default `127.0.0.1`), `GRACEFUL_SHUTDOWN_SECONDS` (container
only, default 20) and `HOST`/`PORT` (`start.sh` only).

## Production checks

With `app.environment: production` (the default) the service refuses to start
unless:

- `secret_key` and `token_hash_key` are different, at least 32 characters, and
  not a known default or `REPLACE_…`/`YOUR_…` placeholder;
- `debug` is off and `secure_cookies` is on;
- sign-in is possible: a complete OAuth client (`client_id`, `client_secret`
  and all four URLs) or `local.enabled`;
- `app.api_url` and the OAuth URLs are `https://` without credentials or
  fragments;
- the database is PostgreSQL (`postgresql+asyncpg://`) with TLS, verified
  against `ssl_ca_file` or with `ssl=verify-full`;
- rate-limit counters are in Redis over verified TLS (`rediss://`, certificate
  and host name checked);
- the database and Redis URLs do not repeat a query parameter (clients
  disagree on which copy counts);
- `FORWARDED_ALLOW_IPS` and `token_validation_exempt` contain only IP
  addresses or networks written without host bits (`10.42.0.0/16`, not
  `10.42.0.7/16`, which Uvicorn would silently ignore), each no wider than
  `/8`, and never `*`;
- the database role is not a superuser and cannot create roles or databases,
  replicate or bypass row security; it is not a member of the predefined roles
  that reach server files and programs, every table (`pg_read_all_data`,
  `pg_write_all_data`), subscriptions or other sessions; and it has no
  `EXECUTE` on the server-file functions (`pg_read_file`, `lo_export`, …) and
  no `SET`/`ALTER SYSTEM` grant on server parameters. Monitoring roles such
  as `pg_monitor` are allowed.

`development` relaxes the transport and storage rules (SQLite, in-memory
counters, plain HTTP) for local work. Never use it for a shared deployment.

## `app`

| Key | Default | Description |
| --- | --- | --- |
| `environment` | `production` | `production` or `development`; see above. |
| `name` | `Token Generator` | Shown in page titles and headers. |
| `host`, `port` | `0.0.0.0`, `8080` | Only used by `python -m app.main`; the launchers bind on their own. |
| `secret_key` | — (required) | Signs session cookies (JWT, HS256). Rotating it signs everyone out but keeps API tokens valid. |
| `token_hash_key` | — (required) | Keys the HMAC-SHA256 of stored API tokens and of deleted-account records. **Never change it** without a migration plan: every token stops working. |
| `debug` | `false` | Exposes interactive API docs at `/docs`. Development only. |
| `api_url` | `https://localhost:8080` | Public base URL, shown in the dashboard's usage example. |
| `docs_url` | `https://helmholtzai-fzj.github.io/blablador-token-generator/` | Linked as "Documentation" from every page (opens in a new tab). `""` hides the link. Must be `https://`. |
| `secure_cookies` | `true` | `Secure` cookies with the `__Host-` prefix. Disable only for plain HTTP on localhost. |
| `jwt_expiration_hours` | `24` | Session lifetime, 1–24. |
| `admin_jwt_expiration_hours` | `1` | Session lifetime for administrators, 1–24, at most `jwt_expiration_hours`. |
| `log_level` | `INFO` | Level of the `token_generator.*` loggers. Audit events are always kept at `INFO`. |
| `access_log` | `true` | One line per request (route template, status, duration, client); never query strings. |
| `max_body_bytes` | `65536` | Largest accepted request body, 1 KiB–1 MiB. |
| `body_timeout_seconds` | `10` | Deadline for receiving a request body (`408` after), up to 60. |
| `max_concurrent_requests` | `128` | Requests in progress per worker before answering `503`, 1–4096. |
| `readiness_timeout_seconds` | `2` | Deadline for each `/readyz` dependency check, up to 10. |

## `database`

| Key | Default | Description |
| --- | --- | --- |
| `url` | `sqlite+aiosqlite:///./tokens.db` | SQLAlchemy URL. Production: `postgresql+asyncpg://user:password@host:5432/db`; percent-encode reserved characters in the password. |
| `echo` | `false` | Log SQL statements (bound values are never logged). |
| `ssl_ca_file` | none | CA certificate that signed the PostgreSQL server certificate; enables verified TLS with host-name checking. |
| `auto_migrate` | `true` | Apply pending schema migrations at startup. If `false`, startup refuses an outdated schema; run `python -m app.migrate`. See [Upgrades](operations/upgrades.md). |
| `connect_timeout_seconds` | `5` | Connection deadline, up to 30. |
| `statement_timeout_seconds` | `5` | Per-statement deadline (server-side `statement_timeout`), up to 60. Migrations use 120 s. |
| `lock_timeout_seconds` | `2` | Lock-wait deadline, up to 30 and at most the statement timeout. |
| `idle_transaction_timeout_seconds` | `15` | Ends transactions left idle, up to 120 and at least the statement timeout. |

## `oauth`

The identity provider. Leave `client_id` empty to disable OAuth sign-in.

| Key | Default | Description |
| --- | --- | --- |
| `client_id`, `client_secret` | empty | Confidential client credentials. |
| `authorize_url`, `token_url`, `userinfo_url` | empty | Provider endpoints. For JSC Login: `https://login.jsc.fz-juelich.de/oauth2-as/oauth2-authz`, `…/oauth2/token`, `…/oauth2/userinfo`. |
| `redirect_uri` | empty | Must be registered exactly: `https://<host>/oauth/openid/callback`. |
| `scopes` | `[]` | Usually `openid`, `profile`, `email`. |
| `trust_provider_emails` | `false` | Treat the provider's email as verified even without `email_verified: true`. Only if the provider guarantees it. |
| `request_timeout_seconds` | `10` | Overall deadline for the token and user-info calls, up to 60. |
| `max_response_bytes` | `65536` | Largest accepted provider response. |
| `max_linked_logins` | `5` | Further logins a user may link to their account (see below), up to 20; `0` disables linking. |

Accounts are identified by the provider's subject (`sub`) only; the email is
profile data and never links or takes over another account. A person who
signs in through several identities (for example their institution and
ORCID) can link them on the dashboard: signed in to the account, they sign in
again with the other identity, which proves they control both. A linked
login then opens the same account; the profile follows the account's own
login.

## `login`

| Key | Default | Description |
| --- | --- | --- |
| `name` | `Login` | Name of the identity provider shown in the account settings, e.g. `JSC Login`. |
| `description` | `Authenticate to create and manage API tokens for your applications.` | Text on the start page. |

## `local`

Password accounts created by administrators (there is no self-registration).

| Key | Default | Description |
| --- | --- | --- |
| `enabled` | `false` | Enable the `/login/local` form. |
| `allow_registration` | `false` | Must stay `false`; public registration is not supported. |
| `max_concurrent_password_operations` | `4` | bcrypt operations at once per worker; more answer `503`. |
| `blocked_passwords` | a short list | Passwords refused when set or reset (compared case-insensitively). Extend it with your organisation's list. |

## `tokens`

| Key | Default | Description |
| --- | --- | --- |
| `default_expiration_days` | `90` | Lifetime when none is chosen; the dashboard's preset date. |
| `max_expiration_days` | `365` | Longest allowed lifetime, 1–365. |
| `token_length_bytes` | `32` | Random bytes per token (hex-encoded), 16–127. |
| `token_prefix` | `blablador` | Text before the `-`; helps secret scanners and people recognise the token. |
| `max_tokens_per_user` | `100` | Tokens one account may hold, in any state, application tokens included. |
| `max_applications_per_user` | `20` | Applications one account may register. |
| `last_used_update_seconds` | `60` | How often a token's *last used* time is written at most. |

## `rate_limits`

Limits use the [limits](https://limits.readthedocs.io/) syntax, such as
`120/minute` or `10/second`.

| Key | Default | Description |
| --- | --- | --- |
| `storage_uri` | `memory://` | Counter storage. Production: `rediss://:<password>@<host>:6379/0?ssl_ca_certs=<ca file>&ssl_cert_reqs=required&ssl_check_hostname=true`. |
| `storage_timeout_seconds` | `0.5` | Redis connect/read deadline. |
| `preauth` | `240/minute` | Admission budget for every request except token validation, per client address (IPv6: per /64). |
| `pages` | `120/minute` | Pages and the sign-in redirect, per address. |
| `oauth_callback` | `60/minute` | OAuth callback, per address. |
| `local_login` | `10/minute` | Password sign-in attempts per address. |
| `local_login_account` | `5/minute` | Password sign-in attempts per account. Fails closed when Redis is unavailable. |
| `local_login_account_sustained` | `30/hour` | A second, longer per-account window, so slow guessing spread over many addresses is also bounded. Fails closed like the above. |
| `tokens_read` | `60/minute` | Token listing, per user. |
| `tokens_write` | `30/minute` | Token changes, per user. |
| `session` | `30/minute` | Logout, per user. |
| `account_delete` | `5/minute` | Account deletion, per user. |
| `admin` | `120/minute` | Administration, per user. |
| `course_join` | `10/minute` | Joining a course through its link, per user. |
| `course_invite` | `10/minute` | Sending or resending course invitations, per teacher. |
| `key_request_start` | `10/minute` | Starting an app's key hand-off (`POST /api/v1/key-requests`), per address. |
| `key_request_poll` | `120/minute` | Polling a key hand-off, per address (each request also enforces its own 2-second interval). |
| `token_validation` | `600/minute` | Validation API, per address; also its admission budget. |
| `token_validation_exempt` | `[]` | Addresses or networks (for example the API gateway) exempt from validation limits. |

## `admin`

Bootstrap rules that make an account an administrator **when it is first
created**. Changing them later does not affect existing accounts; manage roles
in the admin panel. See [Administration](operations/administration.md).

| Key | Default | Description |
| --- | --- | --- |
| `admin_subjects` | `[]` | OAuth subjects. Preferred: a subject cannot be chosen by the user. |
| `admin_emails` | `[]` | Emails, honoured only when the provider marks the email verified (or `oauth.trust_provider_emails`). |

## `admin_panel`

Page sizes in the admin panel.

| Key | Default | Description |
| --- | --- | --- |
| `token_page_size` | `100` | Tokens per page in the **Tokens** tab, 10–500. |
| `token_search_page_size` | `50` | Matches per page in the token search, 10–500. |

## `roles`

Roles administrators define on the admin panel's **Roles** tab, beyond the
built-in `admin` and `teacher`.

| Key | Default | Description |
| --- | --- | --- |
| `max_roles` | `50` | How many roles may be defined, 1–1000. One user can hold at most this many defined roles; the built-in `admin` and `teacher` are not counted. |

## `model_access`

A defined role may limit which models the API gateway shows its holders
(Roles tab): only those matching its patterns, or all but those. Users hold a
role when it is given to them, or when their email's domain or a parent of it
is one of the role's domains. A model is shown when every such role the user
holds permits it. The gateway fetches the policy from
[`GET /api/v1/gateway/model-access`](api.md#gateway).

| Key | Default | Description |
| --- | --- | --- |
| `gateway_token` | `""` | Secret the gateway sends as `Authorization: Bearer` to fetch the policy, at least 32 characters. Empty disables the endpoint (`404`). Set it through `MODEL_ACCESS_GATEWAY_TOKEN` (Helm: `modelAccessGatewayTokenSecret`). |
| `max_patterns` | `100` | Model patterns one role may have, 1–1000. |
| `max_domains` | `200` | Email domains one role may have, 1–10000. |

## `rate_categories`

Rate categories tell the API gateway how to throttle a user or an
application. They are kept
in the database and edited on the admin panel's **Rates** tab: the
categories (`external`, `internal`, `elevated`, `punished`, `banned` and
`superuser` to start with; `superuser` has no limits and is meant for the
Blablador web frontend), the internal email domains (`fz-juelich.de`, `ptj.de` and
`helmholtz.de` to start with), the banned email domains (`tp.edu.pl` to start
with), and the category set by hand for a user or an application. A user with none set is
`banned` when their email's domain is a banned domain or a subdomain of one,
or matches a banned regular expression (for example
`^.*\.(?:ru|by|ir|kp)$`, matched against the whole domain, ignoring case),
`internal` when it is exactly an internal domain, and `external` otherwise.
An application's tokens follow their creator's category unless a category is
set for the application by hand.
Banned users can still sign in and create tokens; refusing their requests is
up to the gateway. `internal`, `external` and `banned` cannot be renamed or
deleted. Token validation reports the user's category as
`user.rate_category` and an application token's effective category as
`application.rate_category`; the gateway's limits per category are configured in
the gateway, not here.

| Key | Default | Description |
| --- | --- | --- |
| `max_categories` | `50` | How many categories may exist, 2–1000. |
| `max_internal_domains` | `200` | How many internal domains may be listed, 1–10000. |
| `max_banned_domains` | `200` | How many banned domains and patterns may be listed, 1–10000. |

## `smtp`

Outgoing mail. The service emails the administrators (accounts with the admin
role, plus `admin.admin_emails`) when an application loses its last owner;
the admin panel shows a warning either way. Mail is sent in the background
and a failure is only logged. With the Helm chart's network policy, allow
egress to the mail server in `networkPolicy.app.egress.extraRules`.

| Key | Default | Description |
| --- | --- | --- |
| `enabled` | `false` | Send mail. Requires `host` and `from_address`. |
| `host` | `""` | Mail server. |
| `port` | `587` | Mail server port: usually 587 with `starttls`, 465 with `use_tls`. |
| `username` | `""` | Login; empty for none. In production a login requires `starttls` or `use_tls`. |
| `password` | `""` | Password; prefer the `SMTP_PASSWORD` environment variable. |
| `from_address` | `""` | Sender address. |
| `starttls` | `true` | Upgrade the connection with STARTTLS. |
| `use_tls` | `false` | Use TLS from the start (port 465). Exclusive with `starttls`. |
| `timeout_seconds` | `10.0` | Connection and command timeout. On shutdown the service also waits up to this long for mail still being sent. |

## `notifications`

Mail about tokens that expire soon. Sent by the daily `notify-expiring-tokens`
CronJob (`expiryReminders` in the chart), which runs
`python -m app.manage notify-expiring-tokens`; the web process schedules
nothing. Requires `smtp.enabled`, otherwise the command refuses to run.

| Key | Default | Description |
| --- | --- | --- |
| `expiry_reminders` | `false` | Send expiry warnings. Nothing is sent while this is false. |
| `warning_days` | `[30, 7, 1]` | Days before expiry. One mail per threshold, tightest reached last; a token 20 days out reports 30, one 12 hours out reports 1. |
| `batch_size` | `200` | Tokens handled per run. The remainder wait for the next run, so a backlog never delays the Job past its deadline. |
| `new_user_admin_mail` | `true` | Mail the administrators (admin accounts and `admin.admin_emails`) whenever an account is created, by a first JSC sign-in or by an administrator; course participants are not reported. The mail warns when another account already uses the same email. Sent by the web process; requires `smtp.enabled`. |

Application tokens are mailed to the application's owners who have signed in,
plus their creator while that account exists. A token with no reachable
recipient is skipped and logged; it is not sent to the administrators instead.
The tightest warning already sent is stored on the token
(`expiry_notified_days`), which is what keeps a daily run from mailing the same
token every day. Renewing a token — or rotating it with a new expiry — starts a
new warning cycle: the stored threshold is cleared, so the reminders are sent
again as the new expiry approaches. Rotating a token without changing its
expiry keeps the state and sends nothing.

## `courses`

Courses let a teacher hand out short-lived tokens to a class. An administrator
marks an account as a teacher (Users tab of the admin panel); the teacher
creates a course with a date range and a number of seats and gets a join link.
Each student signs in, opens the link and gets one course token,
`<token_prefix>-course-<hex>`, valid from the first day (00:00 UTC) until the
end of the last day. See the [user guide](user-guide.md#courses).

| Key | Default | Description |
| --- | --- | --- |
| `enabled` | `false` | Offer courses. While false the course pages and API answer 404. |
| `max_days` | `100` | Longest course, first to last day inclusive. |
| `max_seats` | `60` | Most seats a course may have. A claimed seat is never given back. |
| `max_active_per_teacher` | `1` | Courses a teacher may run (scheduled or running, not closed) at once. |
| `max_days_ahead` | `180` | How far ahead a course may start. |
| `join_code_bytes` | `24` | Random bytes in a join link's code. |
| `retention_days` | `30` | Days after a course ends before `course-maintenance` deletes its tokens. Courses and seats are kept as a record. |
| `invitation_subject` | `Blablador access for the course {course}` | Default subject of mailed invitations; teachers may edit it. `{course}` becomes the course name, and a subject without the name gets `[course name]` in front, so every invitation names its course. |
| `invitation_body` | (built-in text) | Default message of mailed invitations; teachers may edit it. The personal link, the course dates and a footer naming the teacher are always appended, and replies go to the teacher. |
| `invitation_footer` | (built-in text) | Appended to every invitation after the teacher's text; teachers cannot change it. Placeholders: `{course}`, `{start}` and `{end}` (first and last day), `{link}`, `{app_name}`, `{teacher_name}`, `{teacher_email}`. Must contain `{link}`; other placeholders are refused. |
| `invitation_max_body_chars` | `4000` | Longest message a teacher may write. |
| `admin_can_view_invitation_links` | `false` | For testing: keep each unused invitation's link so administrators can open it (admin Courses tab, Invitations). Otherwise links are stored only as hashes. Keep off in production. |
| `max_invitation_sends` | `3` | How often one invitation may be sent (resends and reissues included). `0` means no limit, for testing; `rate_limits.course_invite` still limits how fast a teacher sends. |
| `require_quota_approval` | `true` | Students get tokens (join link or invitation) only after an administrator approved the course's quota. Teachers request a limit per student and per course; administrators approve it as requested or changed, or reject it with a note. When false, the request applies at once. Courses created before quotas count as approved, without limits. |
| `allow_teacher_requests` | `true` | Signed-in users without the teacher role see "Request teacher role" on their dashboard and describe the course they want to run. The request is listed in the admin Users tab, where "Approve" grants the role until the course ends and approves the course, and "Deny" closes it; the requester is mailed either way. |
| `teacher_role_grace_days` | `2` | Days after its course ends before a teacher role is removed by `course-maintenance` (daily), which mails the teacher. Every teacher role is for a course, from an approved request or "Make Teacher"; teachers from before this have their role end set from their latest course (or this many days from the first run). |
| `notify_by_mail` | `true` | With `smtp.enabled`, mail the administrators (admin accounts and `admin.admin_emails`) about teacher-role requests, new courses and quota requests, and mail the user when the teacher role is granted or the course quota is approved or rejected (with the note). |
| `max_student_limit` | `10000000` | Largest token limit per student a teacher may request or an administrator grant. |
| `max_course_limit` | `1000000000` | Largest token limit per course. |
| `default_rate_k` | `0.5` | Rate-limit multiplier for students, strictly between 0 and 1, reported to the gateway as `policy.rateK`. Administrators may set another value per course when approving. |
| `terms_version` | `"1"` | Version of the teacher terms, stored with each course. Change it together with `terms_text`. |
| `terms_text` | (built-in text) | Terms a teacher must accept to create a course. |

Teachers can also have the service mail invitations (requires `smtp.enabled`).
Each address gets its own single-use link that holds a seat until it is used or
cancelled, so a course never has more invitations than seats. The link is not
tied to the address: students may sign in with any account.

Course tokens do not count towards `tokens.max_tokens_per_user`, cannot be
renewed or rotated. Closing a course (by its
teacher, an administrator, removing the teacher role or deleting the teacher's
account) revokes all its tokens and disables its link. The chart's
`coursePurge` CronJob runs `python -m app.manage course-maintenance` daily: it
deletes those tokens and ends teacher roles once their course ended
`teacher_role_grace_days` ago. Enable it whenever there are teachers, or their
roles do not end (with Compose, see
[scheduled jobs](deployment/docker-compose.md#scheduled-jobs)).

Every teacher role is for a course. A teacher-role request names the course to
run (name, dates, seats and quota). Approving it grants the role until
`teacher_role_grace_days` after the course ends and approves the course, with
the requested quota or limits the administrator changes; denying it closes the
course. "Make Teacher" likewise needs a course, which the administrator
describes; the teacher role cannot be added through Edit Roles. The teacher
then creates the join link or invites students from the dashboard. While the
role lasts, further courses must end by that course's last day. The teacher is
mailed each decision and when the role ends.

## `blablador`

| Key | Default | Description |
| --- | --- | --- |
| `api_url` | `https://ptj.blablador.fz-juelich.de` | Reserved; not used by this release. |
| `test_url` | `""` | What the "Try it" command on token pages calls: `curl <test_url> -H "Authorization: Bearer <token>"`. Empty means this service's own `<app.api_url>/api/v1/user`, which checks the token and names its owner. Set it to an endpoint of the Blablador API only if that endpoint rejects invalid tokens. Must be an `http(s)` URL without spaces, quotes, `$` or backticks, so the command is safe to paste. |
| `models` | `[]` | Reserved; not used by this release. |
