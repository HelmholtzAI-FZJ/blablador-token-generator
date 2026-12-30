# API reference

All responses are JSON. Errors have the form `{"detail": "<reason>"}`;
request-validation errors (`422`) carry a list of `{"loc", "msg", "type"}`
objects instead. Timestamps are ISO 8601 in UTC with an explicit `+00:00`
offset.

There are three groups of endpoints:

| Group | Authentication | Used by |
| --- | --- | --- |
| [Validation](#validate-a-token) `/api/v1/auth/validate` | the API token itself (`Authorization: Bearer`) | API gateways and services |
| [Current user](#current-user) `/api/v1/user` | the API token itself (`Authorization: Bearer`) | clients checking whose token they hold |
| [Token management](#token-management) `/tokens…`, `/applications…` | browser session cookie **and** CSRF header | the dashboard |
| [Administration](#administration) `/api/admin/…` | administrator session cookie **and** CSRF header | the admin panel |

An API token cannot be used to manage tokens or accounts.

## Validate a token

```http
POST /api/v1/auth/validate
Authorization: Bearer blablador-6f1c…
```

`GET /api/v1/auth/validate` behaves the same, for gateways that can only send
`GET` subrequests (such as nginx `auth_request`). The scheme name is
case-insensitive; no request body is needed and no CSRF token is involved.

=== "Valid token (200)"

    ```json
    {
      "valid": true,
      "user_id": "0b9a2c1e-5f8d-4c55-9a4e-2c8f0f5b7e11",
      "email": null,
      "expires_at": "2027-01-14T21:25:02.399003+00:00",
      "error": null,
      "token_type": "application",
      "user": {"id": "0b9a2c1e-5f8d-4c55-9a4e-2c8f0f5b7e11", "email": "a.user@example.org", "name": "A. User",
               "course_user": false, "roles": ["teacher", "operator"],
               "can_administer": false, "can_teach": true,
               "rate_category": "internal", "rate_automatic": true},
      "application": {"id": "7d4e0a52-2b1f-4f3a-8c61-0e9d3b6a2f40", "name": "Nightly evaluation",
                      "rate_category": "internal", "rate_automatic": true}
    }
    ```

    `user_id` is the account's stable internal identifier. `email` repeats
    `user.email` at the top level so the response matches the shape gateways
    already parse from other identity providers; it is `null` for application
    tokens, which authenticate an application rather than a person. `expires_at`
    is `null` only for tokens created before expiry became mandatory.
    `token_type` is `personal`, `application` or `course`; `user` is the
    token's owner (for an application token, the member who created it, or
    `null` with `user_id` once their account is deleted) and `application` is
    `null` for personal tokens. `user.roles` lists every role the user holds:
    the built-in `admin` and `teacher` first, then roles defined in the admin
    panel, by name (empty when none). `user.can_administer` and
    `user.can_teach` say whether any of those roles lets the user administer
    or run courses; check these rather than role names, since a defined role
    can grant either. `user.rate_category` is how the API gateway should
    throttle the user: a category an administrator set on the Rates tab
    (`rate_automatic: false`), or `banned`/`internal`/`external` by the email's domain
    (`rate_automatic: true`; see [`rate_categories`](configuration.md#rate_categories)).
    For an application token, `application.rate_category` is how the gateway
    should throttle the application's tokens: the category an administrator set
    for the application (`rate_automatic: false`), or the creator's category when
    none is set (`rate_automatic: true`). `user.rate_category` still describes the
    creator; the application's category can differ from it.

    A course token (`blablador-course-…`) adds `course` with its `id`,
    `name`, `starts_at`, `ends_at` and `student_id`. A token mailed to an
    invited address belongs to that address's **course user**, an account
    that cannot sign in: `user.course_user` is `true` and `email` and
    `course.student_email` give the address. Once that student signs in with
    JSC and the same verified address, the token moves to their account and
    reports them like any course token (`user_id` and `student_id` change). Gateways should key per-student limits on
    `course.student_id` and per-course limits on `course.id`. A course token
    also carries what an administrator approved for the course:
    `policy.rateK`, a factor strictly between 0 and 1 by which to multiply
    the gateway's rate limits for its students, and `quota.student_limit`
    and `quota.course_limit` in tokens (`null`: no limit). For example:
    `"policy": {"rateK": 0.9}, "quota": {"student_limit": 100000, "course_limit": 2000000}`.
    `course`, `policy` and `quota` are `null` for every other token.

=== "Invalid token (401)"

    ```http
    HTTP/1.1 401 Unauthorized
    WWW-Authenticate: Bearer error="invalid_token", error_description="Token not found or revoked"

    {
      "valid": false,
      "error": "invalid_token",
      "reason": "unknown_or_revoked",
      "error_description": "Token not found or revoked",
      "detail": "Token not found or revoked"
    }
    ```

    The answer follows RFC 6750. `reason` is one of `missing_token` (then
    `error` is `invalid_request` and the challenge is a bare `Bearer`),
    `malformed` (not shaped like a token of this service, typically copied
    incompletely or with extra characters), `unknown_or_revoked`, `expired`,
    `account_deleted`, `course_not_started`, `course_ended` and
    `course_closed`. `error_description` explains it for people; `detail`
    repeats it for clients written against earlier releases.

| Status | Meaning | Gateway should |
| --- | --- | --- |
| `200` with `"valid": true` | Token is valid now | allow |
| `401` | Unknown, revoked, expired or missing token, or deleted account | deny |
| `429` | Rate limit reached (`Retry-After` header) | deny or retry later |
| `413`, `408` | Request body too large or too slow | fix the client |
| `503`, `500` | Service unavailable | **deny** (fail closed), retry with back-off |

Guidance for gateways:

- **Fail closed.** Treat everything except a `200` with `"valid": true` as a
  rejection.
- **Cache briefly, if at all.** A revoked token keeps working for as long as a
  gateway caches the positive answer. Keep any cache to seconds and purge it
  during incident response.
- **Exempt the gateway from IP rate limits.** Validation is limited per client
  address (600 per minute by default). List the gateway's source addresses in
  [`rate_limits.token_validation_exempt`](configuration.md#rate_limits).
- **Never log the token.** Log `user_id` instead.

Example with Python:

```python
import httpx

def token_owner(token: str) -> str | None:
    response = httpx.post(
        "https://tokens.example.org/api/v1/auth/validate",
        headers={"Authorization": f"Bearer {token}"},
        timeout=5,
    )
    if response.status_code == 200 and response.json().get("valid") is True:
        return response.json()["user_id"]
    return None  # fail closed
```

## Current user

```http
GET /api/v1/user
Authorization: Bearer blablador-6f1c…
```

Returns `email` (at the top level, as in the validation response; `null`
for application tokens), `user` (`id`, `email`, `name`, `course_user`, `roles`, `can_administer`, `can_teach`, `rate_category`, `rate_automatic`; `null` for application tokens, which answer for the application, not its creator),
`token_type`, `application` (including its effective `rate_category` and `rate_automatic`) and `course`, as in the validation response, or `401` for a missing, revoked or expired token. Validation (`/api/v1/auth/validate`) still reports the application token's creator in `user_id` and `user`.

## Token management

These endpoints serve the dashboard. They need the session cookie set at sign-in
and, for anything but `GET`, an `X-CSRF-Token` header equal to the CSRF cookie
(the value is also in the page's `<meta name="csrf-token">`). Without a session
they answer `401`.

| Method and path | Body | Result |
| --- | --- | --- |
| `GET /tokens` | | Your tokens and those of your applications: `id`, `name`, `description`, `created_at`, `expires_at`, `last_used_at`, `revoked`, `application_id` |
| `POST /tokens` | `{"name": "...", "expires_in_days": 90}` or `{"name": "...", "expires_at": "<ISO 8601>"}`; optional `"description"` (up to 1000 characters, no control or invisible formatting characters; blank means none) | The new token **including its value** (`token`), shown only now |
| `POST /tokens/{id}/renew` | optional `expires_in_days` or `expires_at` | New expiry; the value is unchanged. Without a body the original lifetime is applied again |
| `POST /tokens/{id}/rotate` | optional `expires_in_days` or `expires_at` | A new value (`token`); the old value stops working. Keeps the expiry unless given |
| `DELETE /tokens/{id}` | | Revokes the token |
| `DELETE /tokens/{id}/permanent` | | Deletes the token |
| `POST /tokens/revoke-all` | `?include_applications=true` (optional) | Revokes all your personal tokens and ends all your sessions; with `include_applications`, also every token of your applications (shared with their other members). Returns `tokens_revoked` and `application_tokens_active` (application tokens still working) |
| `POST /account/delete` | | Deletes your account and its tokens; it cannot sign in again until an administrator restores it |
| `POST /logout` | | Ends the session (`503` if the revocation could not be stored) |

### Prefilled token link

`GET /tokens/new?name=<text>&description=<text>&days=<n>` opens the dashboard
with the **Create New Token** form filled in, so an app can send people
straight to it:

```text
https://token.blablador.fz-juelich.de/tokens/new?name=Blablador%20app&description=On%20my%20laptop&days=365
```

All parameters are optional and URL-encoded. `name` is cut to 255 characters
and `description` to 1000, both with control and invisible formatting
characters removed; `days` (the expiry, counted from today) is clamped to
1..`tokens.max_expiration_days`, and anything that is not a whole number means
`tokens.default_expiration_days`. Other parameters are ignored.

The link creates nothing: it answers `303` to `/dashboard` with the values,
where the user still presses **Create Token** (the usual CSRF-protected
`POST /tokens`). Signed out, it answers `303` to the sign-in page and keeps the
values in a 15-minute, HttpOnly `token_prefill` cookie; after OAuth or local
sign-in the dashboard opens filled in (a pending course join link goes first).
It always redirects to this service's own `/dashboard`. Rate limit: pages.

### Key hand-off for apps

An app can get a new personal key without the user copying and pasting it,
modelled on the OAuth device flow (RFC 8628): the app starts a request, the
user approves it in the browser with one click, and the app collects the key
by polling. The two API calls need no session and no CSRF token; the secret
`request_id` is the only credential. For a walkthrough with client code, see
[Getting a key into your app](app-integration.md).

**Start.** `POST /api/v1/key-requests`

```json
{"name": "Blablador for Mac (Studio)", "description": "API key for Blablador for Mac, made 2026-12-01", "days": 365, "return_url": "blablador://key"}
```

`name` is required (control and invisible characters removed, trimmed, cut to
255; `422` if nothing is left), `description` optional (cut to 1000), `days`
an optional whole number clamped to 1..`tokens.max_expiration_days`
(default `tokens.default_expiration_days`). `return_url` is optional and kept
only when it uses the `blablador:` scheme (letters, digits and `/._~-` only);
anything else is ignored. Answer `201`:

```json
{"request_id": "<43 URL-safe characters>", "user_code": "WDJB-MJHT", "approve_url": "https://token.blablador.fz-juelich.de/key-requests/WDJB-MJHT", "expires_in": 600, "interval": 2}
```

The service stores only the SHA-256 of `request_id`. `user_code` has eight
characters from `23456789ABCDEFGHJKMNPQRSTUVWXYZ` (no 0/O, 1/I/L); the app
shows it, and so does the approval page, so the user can check they match.
Requests expire after 10 minutes.

**Approve.** `approve_url` (`GET /key-requests/{user_code}`, any case, with or
without the hyphen) needs a signed-in user; signed out, the code waits in a
15-minute HttpOnly `key_request` cookie and the page opens again after sign-in.
It shows the app's name, the code, the description and the expiry date, with
**Approve** and **Deny** (plain forms, `POST /key-requests/{user_code}/approve`
and `/deny`, each checking its `csrf_token` field). Approving creates a normal
personal token exactly as the dashboard does (token limit, expiry rules,
audit log) and keeps its value, encrypted with AES-GCM under a key derived
from `app.secret_key`, only until the app collects it. The page then offers
**Back to the app** when a `return_url` was given; that link never carries a
secret.

If the user already has active personal tokens with exactly the same name
(the apps put the device in the name, so this means the same device set up
again), the page lists them with a checkbox, ticked by default, to revoke
them; they are revoked (audit-logged, `reason=replaced_by_key_request`) after
the new token is created. The prefilled dashboard link shows the same notice,
as information only.

**Collect.** `POST /api/v1/key-requests/poll` with
`{"request_id": "..."}`, at most every `interval` seconds:

| Answer | Meaning |
| --- | --- |
| `200 {"status": "pending"}` | Not answered yet |
| `200 {"status": "approved", "token": "blablador-...", "name": "...", "expires_at": "...+00:00"}` | Exactly once; the stored value is deleted as it is handed out |
| `200 {"status": "denied"}` | The user pressed Deny |
| `200 {"status": "expired"}` | Expired, already collected, or unknown |
| `429` with `Retry-After: 2` | Polled faster than `interval` (or the address's poll budget is used up) |

A key approved but not collected before the request expires is revoked and
its encrypted value wiped. Requests are deleted a day after they expire.
Rate limits per address: `rate_limits.key_request_start` (10/minute) and
`rate_limits.key_request_poll` (120/minute); approving and denying count as
token changes.

### Applications

An application (a service, a CI job, a bot) has its own tokens, shared by the
people who run it, so validation reports the application rather than only a
person. The dashboard's Applications section manages them; choose the
application under "Belongs to" when creating a token.

People have one of two roles:

- **Owners** add and remove people, change roles and may delete the
  application. Whoever creates an application is its first owner.
- **Members** create, renew, rotate, revoke and delete its tokens, with the
  `/tokens/{id}` endpoints above, and may leave.

Owners add people by email. The answer is the same whether or not the
address has an account, and the list of people shows only the addresses and
roles the owners entered: owners do not learn who has an account. An address
without a verified account (yet) joins when someone signs in with it
verified (`email_verified` from the identity provider, or a local account).

An application token belongs to the application: it keeps working when its
creator leaves the application or their account is deleted. Its rate category
follows its creator's unless an administrator sets one for the application on
the admin panel's Applications tab. Each application
holds at most [`tokens.max_tokens_per_user`](configuration.md#tokens) tokens.

The last owner cannot step down to member, but may leave. The application
then passes to the administrators: the admin panel shows a warning, and they
are emailed if [`smtp`](configuration.md#smtp) is configured. The same happens
when the last owner's account is deleted.

| Method and path | Body | Result |
| --- | --- | --- |
| `GET /applications` | | Your applications: `id`, `name`, `description`, `created_at`, `role` |
| `POST /applications` | `{"name": "...", "description": "..."}` (description optional) | The new application; you may own at most `tokens.max_applications_per_user` |
| `DELETE /applications/{id}` | | Owners: deletes the application and its tokens; returns `tokens_deleted` |
| `GET /applications/{id}/tokens` | | The application's tokens |
| `POST /applications/{id}/tokens` | as `POST /tokens` | The new application token **including its value** |
| `GET /applications/{id}/members` | | People: `id`, `email`, `role`, `you` |
| `POST /applications/{id}/members` | `{"email": "...", "role": "member"}` | Owners: adds an address, or changes the role of one already added |
| `PATCH /applications/{id}/members/{member_id}` | `{"role": "owner"}` | Owners: changes a role |
| `DELETE /applications/{id}/members/{member_id}` | `?revoke_tokens=true` (optional) | Owners remove anyone; anyone may remove themselves (leave). With `revoke_tokens`, also revokes the application tokens that person created or last rotated, whose values they may still hold. Returns `orphaned` (whether the last owner left) and `tokens_revoked` |

Non-members get `404`; members attempting an owner's action get `403`.

`expires_in_days` is 1–365 and `expires_at` must lie in the future, within
[`tokens.max_expiration_days`](configuration.md#tokens). Supplying both is an
error. Without either, new tokens get `tokens.default_expiration_days`.

## Courses

Requires `courses.enabled`; otherwise these answer `404`. Session cookie plus
`X-CSRF-Token`, as above. Teachers manage their own courses; anyone signed in
may join one with its link.

| Method and path | Body | Result |
| --- | --- | --- |
| `POST /courses` | `{"name", "description", "url", "starts_on", "ends_on", "max_seats", "accept_terms": true, "student_limit", "course_limit"}` | Teachers only. Creates a course (`description` is required, up to 2000 characters, line breaks allowed, shown to students on the join page; `url` is an optional `http(s)://` link to the course's web page; dates are `YYYY-MM-DD`, inclusive, UTC) and returns it with its `join_url`, shown only here. The limits (tokens; optional, omitted means no limit) are the quota requested from the administrators. `400` if it would end after the teacher role does (`teacher_until` minus `courses.teacher_role_grace_days`) |
| `POST /courses/teacher-request` | `{"name", "description", "url", "starts_on", "ends_on", "max_seats", "accept_terms": true, "student_limit", "course_limit"}` | Asks the administrators for the teacher role to run this course (needs `courses.allow_teacher_requests`); the course is checked like `POST /courses` and held as `quota_status: "teacher_request"`, which nobody can join. Asking again while the request is open changes nothing and sends no mail. Returns `teacher_requested_at` and `course`; `409` if you already are a teacher, `403` for a course user |
| `GET /courses` | | Your courses: `id`, `name`, `description`, `url`, `starts_at`, `ends_at`, `max_seats`, `seats_claimed`, `active`, `suspended_at`, `suspended_reason`, `quota_status` (`pending`, `approved`, `rejected`, `teacher_request`), `quota_approved`, `requested_student_limit`, `requested_course_limit`, `student_limit`, `course_limit`, `rate_k`, `quota_review_note` |
| `PUT /courses/{id}/quota` | `{"student_limit", "course_limit"}` | Requests the quota again while it is not approved (after a rejection, say); `409` once approved. Students get tokens and invitations can be sent only once it is approved (with `courses.require_quota_approval`) |
| `GET /courses/{id}` | | One of your courses |
| `GET /courses/{id}/seats` | | Everyone with a seat, with `token_status` (`active`, `revoked`, `expired`, `deleted`), `last_used_at`, `use_count`, `course_user` and `joined_via` (`link` or `invitation`) |
| `POST /courses/{id}/join-link` | | Replaces the join link; claimed seats stay claimed |
| `POST /courses/{id}/close` | | Revokes every token of the course and disables its link, for good |
| `PATCH /courses/{id}` | `{"max_seats"}` | Changes a running course's seats: at most `courses.max_seats`, never below the seats used or held by open invitations |
| `DELETE /courses/{id}` | | Deletes a closed or ended course with its tokens, students and invitations; `400` while it runs |
| `POST /courses/{id}/seats/{seat_id}/revoke` | | Revokes one student's token; they cannot join again |
| `POST /courses/{id}/invitations` | `{"emails": [...], "subject", "body"}` | Teachers only; needs mail. Mails each new address a single-use link (one seat each). `400` if there are not enough free seats. Returns `invited` and `skipped` (already invited) |
| `GET /courses/{id}/invitations` | | Invitations: `email`, `status` (`open`, `claimed`, `cancelled`, or `deleted` when the student's account was deleted afterwards; it can be reissued), `sent_at`, `send_count`, `delivery_failed`, `claimed_by_name` (after the student signed in), `token_status`, `last_used_at`, `use_count`. Never the token or the link |
| `POST /courses/{id}/invitations/{invitation_id}/revoke` | | Revokes the token an invitation gave; the seat stays used |
| `POST /courses/{id}/invitations/{invitation_id}/reissue` | `{"subject", "body"}` | For a lost token: revokes it and mails a new one-time link, without using another seat. Counts towards `courses.max_invitation_sends` |
| `POST /courses/{id}/invitations/{invitation_id}/resend` | `{"subject", "body"}` | Mails a new link; the old one stops working. At most `courses.max_invitation_sends` sends |
| `DELETE /courses/{id}/invitations/{invitation_id}` | | Cancels an open invitation; its seat is free again |
| `POST /courses/invite/{code}` | | No sign-in. Shows the token of a mailed invitation once (`token`, `token_id`, `expires_at`, `course`); the link then stops working |
| `POST /courses/join/{code}` | | Joins the course: returns `token` (shown once), `token_id`, `expires_at` and `course`. `404` for an unknown link, `410` for a closed, ended or full course, `409` if you already joined |

## Administration

Administrator session plus `X-CSRF-Token`, as above. Lists are paged with
`page` (from 1) and `page_size` (1–100, default 20). The `X-Total-Count`
response header of the token, application, course, user and rate-override
lists is the number of items on all pages, after any search or filter.

| Method and path | Body | Result |
| --- | --- | --- |
| `GET /api/admin/tokens` | | All tokens with owner (or application token creator) name and email, and `application_id`/`application_name` for application tokens |
| `GET /api/admin/applications` | | Every application (orphaned first): `id`, `name`, `description`, `created_at`, `orphaned_at`, `owners` (emails), `members`, `tokens`, `active_tokens`, `rate_category` (set by hand; `null` follows the creator). Optional `q` matches part of the name or a member's email |
| `GET /api/admin/applications/orphaned` | | Applications whose last owner left: `id`, `name`, `description`, `orphaned_at`, `members`, `tokens` |
| `POST /api/admin/applications/{id}/take-over` | | Makes you an owner of an orphaned application |
| `PUT /api/admin/applications/{id}/rate-category` | `{"category": "elevated"}` or `{"category": null}` | Sets the category for the application's tokens, or makes them follow their creator's category again |
| `DELETE /api/admin/applications/{id}` | | Deletes an orphaned application and its tokens |
| `DELETE /api/admin/tokens/{id}` | | Revokes a token |
| `DELETE /api/admin/tokens/{id}/permanent` | | Deletes a token |
| `DELETE /api/admin/tokens/revoked` | | Deletes all revoked tokens |
| `GET /api/admin/courses` | | All courses with teacher, dates, seats, state, the terms version the teacher accepted and the quota (requested and approved); `?quota_status=pending` lists the requests waiting |
| `POST /api/admin/courses/{id}/quota/approve` | `{"student_limit", "course_limit", "rate_k"}` | Approves a course's quota (`409` for a course awaiting its teacher-role request: approve the request instead); a field left out takes the teacher's request (`rate_k`: the course's or `courses.default_rate_k`), `null` means no limit. Also changes an approved quota |
| `POST /api/admin/courses/{id}/quota/reject` | `{"note"}` | Rejects a pending request with a note the teacher sees; they may ask again |
| `POST /api/admin/courses/{id}/suspend` | | Revokes every token of a course and disables its link |
| `GET /api/admin/courses/{id}/seats` | | Everyone with a seat in a course, as teachers see it |
| `GET /api/admin/courses/{id}/invitations` | | A course's invitations as teachers see them, plus `link` for unused ones when `courses.admin_can_view_invitation_links` is on (testing) |
| `DELETE /api/admin/courses/{id}` | | Deletes any course, running or not, with its tokens, students and invitations |
| `GET /api/admin/users` | | Optional `q` matches part of the email, name or OAuth subject, ignoring case. Accounts: `id`, `email`, `name`, `is_admin`, `is_teacher` (the built-in roles), `teacher_requested_at` (when the user asked for the teacher role; cleared when it is approved or denied), `teacher_request_course` (the requested course: `id`, `name`, `description`, `url`, `starts_at`, `ends_at`, `max_seats`, `requested_student_limit`, `requested_course_limit`, `role_ends_at`), `teacher_until` (when the teacher role ends), `roles` (every role held, built-in first), `can_administer` and `can_teach` (from a built-in or defined role), `is_course_user` (created by a course invitation; cannot sign in, and cannot be given a password or a role), `created_at`, `unity_id` (OAuth subject), `has_password`, `rate_category` and `rate_automatic` (as in token validation) |
| `POST /api/admin/users` | `{"email", "name", "password", "is_admin"}` | Creates a **local** password account |
| `PATCH /api/admin/users/{id}` | any of `name`, `password` (local accounts only), `is_admin`, `is_teacher` (only `false`), `teacher_requested` (only `false`) | Updates the account; a password or admin role change ends its sessions; `is_teacher: false` removes the role and closes the teacher's active courses. `teacher_requested: false` denies an open request like `.../teacher-request/deny` without a note. `is_teacher: true` is refused (`400`): the role is given for a course |
| `POST /api/admin/users/{id}/teacher` | `{"name", "description", "url", "starts_on", "ends_on", "max_seats", "student_limit", "course_limit", "rate_k"}` | **Make Teacher**: creates the course for the user, approved with these limits, and gives the teacher role until `courses.teacher_role_grace_days` after it ends. Mails the user and the administrators. `409` if already a teacher or a request is open |
| `POST /api/admin/users/{id}/teacher-request/approve` | optional `{"student_limit", "course_limit", "rate_k"}` | Approves an open request: gives the teacher role until `courses.teacher_role_grace_days` after the requested course ends and approves the course; a limit left out takes the request, `null` means no limit. Mails the user. `409` without an open request, or for a request that names no course (from before courses were required) |
| `POST /api/admin/users/{id}/teacher-request/deny` | optional `{"note"}` | Denies an open request and closes its course; mails the user, with the note |
| `PUT /api/admin/users/{id}/roles` | `{"roles": ["admin", "operator", ...]}` | Replaces every role the account holds, built-in and defined; same effects as `PATCH` on a change of administration or teaching. Adding `teacher` to an account without it is refused (`400`): use `POST .../teacher` |
| `GET /api/admin/roles` | | The built-in roles (`admin`, `teacher`; `id` is the name), then the defined ones: `id`, `name`, `description`, `grants_admin`, `grants_teaching`, `builtin`, `user_count`, `model_access` (`all`, `allow` or `deny`), `model_patterns`, `domains`, `created_at` |
| `POST /api/admin/roles` | `{"name", "description", "grants_admin", "grants_teaching", "model_access", "model_patterns", "domains"}` | Defines a role; names are lowercase slugs, at most `roles.max_roles` roles. `model_access` `allow` shows the role's holders only the models matching `model_patterns` (globs with `*` and `?`, case ignored; at least one), `deny` all but those, `all` (default) every model. Users at the `domains`, or below them, hold the role at the gateway |
| `PATCH /api/admin/roles/{id}` | any of `name`, `description`, `grants_admin`, `grants_teaching`, `model_access`, `model_patterns`, `domains` | Changes a defined role; applies to everyone holding it |
| `DELETE /api/admin/roles/{id}` | | Deletes a defined role and takes it from everyone holding it |
| `GET /api/admin/rate-categories` | | Rate categories: `id`, `name`, `description`, `automatic` (`internal`, `external` and `banned`, which cannot be renamed or deleted), `user_count` and `application_count` (set by hand), `created_at` |
| `POST /api/admin/rate-categories` | `{"name", "description"}` | Creates a category; names are lowercase slugs, at most `rate_categories.max_categories`. `409` if the name exists |
| `PATCH /api/admin/rate-categories/{id}` | `{"name", "description"}` | Renames or describes a category; its users and applications follow the new name |
| `DELETE /api/admin/rate-categories/{id}` | | Deletes a category; its users go back to automatic and its applications follow their creators. Returns `users_reset` and `applications_reset` |
| `GET /api/admin/internal-domains` | | `{"domains": [...]}`: users on exactly these email domains are `internal` unless set otherwise |
| `PUT /api/admin/internal-domains` | `{"domains": [...]}` | Replaces the list (case and a leading `@` are ignored); `400` for anything that is not a domain name |
| `GET /api/admin/banned-domains` | | `{"domains": [...]}`: users on these email domains and their subdomains are `banned` unless set otherwise, also when the domain is internal. Entries that are not plain domain names are regular expressions matched against the whole email domain, ignoring case |
| `PUT /api/admin/banned-domains` | `{"domains": [...]}` | Replaces the list. Plain domains are normalized as for the internal domains; a regular expression must be valid Python `re` syntax of at most 253 characters and contain a regex metacharacter, for example `^.*\\.(?:ru|by|ir|kp)$`; `400` otherwise |
| `GET /api/admin/rate-overrides` | | Users whose category was set by hand: `id`, `email`, `name`, `rate_category`, `rate_automatic` |
| `PUT /api/admin/users/{id}/rate-category` | `{"category": "elevated"}` or `{"category": null}` | Sets the user's category, or returns them to automatic |
| `DELETE /api/admin/users/{id}` | | Deletes the account and its tokens and blocks it from signing in again |
| `POST /api/admin/users/{id}/revoke-credentials` | | Revokes all of the account's tokens and ends its sessions |
| `POST /api/admin/users/restore-oauth` | `{"email": "<email when deleted>"}` or `{"subject": "<exact OAuth subject>"}` | Lets deleted OAuth accounts sign in again (as new, empty accounts). By email it lifts every deleted OAuth account that had the address and answers 404 if none did; `deletions_lifted` gives the number |

The last remaining administrator cannot be demoted or deleted. New and reset
passwords need at least 15 characters, at most 72 bytes, and must not be on
the configured block list.

## Health

| Path | Purpose | Response |
| --- | --- | --- |
| `GET /healthz` | Liveness: the process answers | Always `200 {"status": "ok"}` |
| `GET /readyz` | Readiness: the database answers | `200 {"status": "ready", "rate_limit_storage": "ok"}`; `"degraded"` when Redis is unreachable or full (limits then apply per process); `503 {"status": "unavailable"}` when the database is unreachable |

## Rate limits

Limits are counted in Redis, so they hold across workers and replicas. Every
request first passes a per-address admission budget (`rate_limits.preauth`,
240 per minute; token validation has its own, `rate_limits.token_validation`);
routes then apply their own limits. Exceeding a limit answers `429` with
`Retry-After`. IPv6 clients are counted per /64 network, since one host
usually controls a whole /64. All values are
[configurable](configuration.md#rate_limits).

| Budget | Default | Counted per |
| --- | --- | --- |
| Any request except token validation (admission) | 240/minute | client address |
| Pages, sign-in redirect | 120/minute | client address |
| OAuth callback | 60/minute | client address |
| Local password sign-in | 10/minute, and 5/minute and 30/hour per account | client address / account |
| Token reads | 60/minute | user |
| Token changes | 30/minute | user |
| Starting an app's key request | 10/minute | client address |
| Polling a key request | 120/minute (and one poll per 2 seconds per request) | client address |
| Logout | 30/minute | user |
| Account deletion | 5/minute | user |
| Administration | 120/minute | user |
| Token validation | 600/minute | client address (exempt addresses unlimited) |

Many people can share one address (campus NAT, VPN, a course). If they hit the
per-address limits, raise `preauth` and `pages` rather than disabling limits.

## Gateway

`GET /api/v1/gateway/model-access`, with `Authorization: Bearer
<model_access.gateway_token>`, returns which models the API gateway shows
whom (see [`model_access`](configuration.md#model_access)). `404` while no
gateway token is configured, `401` for a wrong one.

```json
{
  "version": 1,
  "roles": {
    "esa": {"mode": "allow", "models": ["eve*"]},
    "company": {"mode": "deny", "models": ["*-research-*"]}
  },
  "domains": {"esa.int": ["esa"], "acme.com": ["company"]},
  "users": {"someone@example.com": ["company"]},
  "rates": {"users": {"boss@fz-juelich.de": "elevated"}, "applications": {"7d4e0a52-2b1f-4f3a-8c61-0e9d3b6a2f40": "elevated"},
            "banned_domains": ["tp.edu.pl"], "banned_domain_patterns": ["^.*\\.(?:ru|by|ir|kp)$"],
            "internal_domains": ["fz-juelich.de"]}
}
```

`rates.applications` maps an application id to the category set for it by hand;
applications not listed follow their creators' category. `rates.banned_domains`
lists literal domains (with their subdomains); `rates.banned_domain_patterns`
lists regular expressions matched against the whole email domain, ignoring case.

Only roles that restrict models are listed. A user holds the roles listed
for their lowercased email and for their email's domain and each parent
domain; a model is shown when every one of them permits it: `allow` when a
pattern matches the model name, `deny` when none does. Patterns are globs
(`*`, `?`) matched against the lowercased model name.
