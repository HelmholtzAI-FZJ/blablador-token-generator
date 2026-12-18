# Administration

Administrators open **Admin Panel** from the dashboard. Their sessions last
one hour (`app.admin_jwt_expiration_hours`).

## Who is an administrator

Administrator rights are stored per account in the database.

- **Bootstrap.** When an OAuth account is created at its first sign-in, it
  becomes an administrator if its subject is listed in
  [`admin.admin_subjects`](../configuration.md#admin) (preferred), or its
  provider-verified email in `admin.admin_emails`.
- **Afterwards**, these lists have no effect: removing someone from them does
  not demote them, and adding someone does not promote an existing account.
  Use **Make Admin** / **Remove Admin** in the **Users** tab, or give the
  account a [role](#roles-tab) that grants administration. A change of
  administrator rights signs the account out everywhere.
- The **last administrator who can sign in** cannot be demoted or deleted.
  Only accounts with a sign-in method the deployment offers count: OAuth
  accounts while OAuth is configured, local accounts with a password while
  `local.enabled` is true.
- **Locked out?** If no administrator can sign in, an operator with access to
  the deployment can grant the role from the command line (the account must
  have signed in once):

```bash
kubectl exec deploy/tokens-blablador-token-generator -- \
    python -m app.manage grant-admin --subject <OAuth subject>
```

Keep at least two administrators who sign in through the identity provider
with multi-factor authentication.

## Local accounts

When `local.enabled` is true, administrators can create password accounts in
the **Users** tab, for service operators or people without an identity
provider account. Otherwise the panel offers no form, and the API and the
command line refuse local accounts (they could not sign in). There is no
self-registration. Passwords need at least 15 characters, at most 72 bytes,
and must not be on the block list.

- **Reset password** sets a new password and ends the account's sessions. It
  does not revoke API tokens; use **Revoke All Credentials** for that.
- The first local administrator of a deployment without OAuth is created with
  `kubectl exec -it deploy/<release>-blablador-token-generator -- python -m
  app.manage create-local-admin --email … --name …`. It prompts for the
  password without echoing it; `-it` gives it a terminal. (`--password-stdin`
  reads a piped password and refuses a terminal.)

OAuth accounts cannot have passwords.

The heading of each list shows how many items it has on all pages; after a
search, how many match.

## Tokens tab

Lists every token, newest first, 100 per page (`admin_panel.token_page_size`), with its owner. Administrators
can revoke or delete any token, and **Delete Revoked** removes all revoked
tokens at once.

**Search** matches, case-insensitively, part of the token name, the
application name, or the name or email of the owner (or, for an application
token, its creator), so all tokens of one user or one application can be
listed at once. Matches are shown newest first, 50 per page
(`admin_panel.token_search_page_size`).

It also finds the owner of a token value someone reports (for example one
found in a public repository): paste the value; it is hashed and compared,
sent in the request body and never logged. Then revoke it and inform the
owner.

## Users tab

| Action | Effect |
| --- | --- |
| **Edit Roles** | Choose every role the account holds, built-in (`admin`, `teacher`) and defined. Sessions end if administrator rights change; active courses close if teaching is removed. `teacher` can be removed here but not added: use **Make Teacher**. |
| **Make Teacher** | Describe a course (name, dates, seats, quota and rateK); it is created for the account, already approved, and the account is a teacher until `courses.teacher_role_grace_days` (2) days after the course ends. The teacher and all administrators are mailed. |
| **Remove Teacher** | Removes the teacher role at once; the teacher's running courses close and their tokens are revoked. |
| **Review request** | Shown for a **Teacher requested** account (and in the Courses tab for its course). Opens the requested course; change the quota if needed and **Approve**: the account is a teacher until 2 days after the course ends, the course is approved, and the requester is mailed. Or **Deny**, with an optional reason that is mailed to the requester; the course is closed. |
| **Make Admin** / **Remove Admin** | Changes the built-in `admin` role; the account's sessions end. |
| **Reset Password** | Local accounts only; sessions end. |
| **Revoke All Credentials** | Revokes every token of the account and ends its sessions. The person can sign in again and create new tokens. |
| **Delete** | Deletes the account and its tokens and records a deletion. The account cannot sign in again until restored. |
| **Restore Deleted Account** | Give the email a deleted OAuth account had when it was deleted; it may sign in again, as a new, empty account. If several deleted accounts had that email, all are restored. |

The OAuth subject shown under each OAuth account identifies it; the email
does not: the identity provider may report an unverified address, and two
accounts can show the same one. Confirmation dialogs therefore name the
account's name, email and subject. The subject is also what `admin_subjects`
expects. **Restore** goes by email, which you know without having recorded
anything: deletion records keep keyed hashes of the subject and the email, and
the email is matched against the hash. (The API also restores by exact
subject.) The audit log refers to deletions and subject restorations by a
short keyed reference (`identity=oauth:…`), and to restorations by email by
`identity=email:…`.

Deleting an account here does not affect the person's identity provider
account, and the identity provider disabling a person does not delete their
account here. Connect both in your leaver process; see
[Incident response](incidents.md#someone-leaves-the-organisation).

## Roles tab

Beyond the built-in `admin` and `teacher` roles, administrators can define
their own, such as `operator` or `maintainer`, and give them to accounts with
**Edit Roles** on the Users tab. Each role can grant:

- **administration**: the admin panel and API, exactly like `admin`;
- **teaching**: running courses, exactly like `teacher`;
- or nothing, as a label.

Names are 1–32 lowercase letters, digits, `-` or `_`, starting with a letter.
At most [`roles.max_roles`](../configuration.md#roles) roles can be defined, and
one account can hold at most that many defined roles; the built-in `admin` and
`teacher` are not counted. The built-in roles cannot be renamed, changed or
deleted.

Changing what a role grants, or deleting it, applies to everyone holding it:
their sessions end when administrator rights change, and their active courses
close when they no longer may teach. A change that would leave no
administrator who can sign in is refused. Administrators reached through a
role also receive administrator mail. Course users cannot hold roles.

### Models a role shows

A role can also limit which models the API gateway shows its holders, for
licensing or partner agreements:

- **All models** (the default): no restriction.
- **Only models matching the patterns**: for instance `eve*` for a partner
  that may only use EVE.
- **All models except those matching the patterns**: for instance
  `*-research-*` for companies, which may not use research-licensed models.

Patterns are model names, one per line, with `*` for any characters and `?`
for one; case is ignored. Besides accounts given the role with **Edit Roles**,
everyone whose email is at one of the role's **email domains**, or a subdomain
of it, holds it at the gateway, course students and people signing in through
other identity providers included. Application tokens follow their owner. A
user holding several such roles sees only the models every one of them
permits. Hidden models disappear from the gateway's `/v1/models` and requests
for them are answered `404 model_not_found`. The gateway fetches the policy
about every 30 seconds (see [`model_access`](../configuration.md#model_access)).

## Courses tab

Every course, newest last day first. **Review quota** (a pending course) and
**Change quota** (an approved one) open the same dialog as **Review request**:
set the tokens per student, per course and rateK, then approve; a pending
quota can also be rejected, with a reason the teacher sees. A course waiting
for its teacher-role request shows **Review request**, which approves or
denies the request itself.

## Email tab

Each administrator chooses which kinds of administrator mail they receive;
all are on until unticked:

| Kind | Sent when |
| --- | --- |
| New accounts | An account is created, by a first sign-in or by an administrator (`notifications.new_user_admin_mail`). |
| Teacher role requests | A user asks for the teacher role (`courses.notify_by_mail`). |
| Teachers made by another administrator | An administrator uses **Make Teacher** (`courses.notify_by_mail`). |
| New courses and course quota requests | A teacher creates a course or asks for a quota (`courses.notify_by_mail`). |
| Applications left without an owner | The last owner of an application leaves or is deleted. |

The choice belongs to the account and stops the mail to its email address,
also when that address is listed in `admin.admin_emails`. An address in
`admin.admin_emails` without an account always receives every kind. The
configuration switches above still turn a kind off for everyone. Mail to
users (decisions on their requests, expiry reminders) is not affected.

## Teacher roles end with their course

Every teacher role is given for one course, by approving a request or with
**Make Teacher**, and ends `courses.teacher_role_grace_days` (2) days after
that course's last day. The daily `python -m app.manage course-maintenance`
job removes ended roles and mails the teachers; it must be scheduled (the
chart's `coursePurge` CronJob, or cron with
[Compose](../deployment/docker-compose.md#scheduled-jobs)). While the role
lasts, the teacher may create further courses ending by that day. The Users
tab shows **Teacher until** for each teacher. Teachers from before this
release get an end on the job's first run: two days after their latest
course, or two days from then if they have none.

A defined role that grants teaching does not end; give it only to people who
teach permanently.
