# User guide

## Sign in

Open the service and choose **Login with JSC Login**. You are sent to the
identity provider and back. The first sign-in creates your account; your name
and (verified) email address are taken from the identity provider.

If the page says your account has been disabled, an administrator deleted it.
Signing in again does not recreate it: ask an administrator to restore it.

## Create a token

On the dashboard, enter a name that tells you later where the token is used
(for example `laptop scripts` or `CI pipeline`), optionally a description,
pick an expiry date and choose **Create Token**. The description is shown
under the name in your token list.

The Blablador apps can open this form for you already filled in, with a link
such as
`https://token.blablador.fz-juelich.de/tokens/new?name=Blablador&description=Mac%20app&days=365`
(`name`, `description` and `days`, the days until it expires; all optional).
Sign in if asked; the dashboard then opens with the form filled in and a note
saying so. Check the details, press **Create Token** and copy the token into
the app. Nothing is created until you press the button.

Newer Blablador apps skip the copying: **Get a Blablador API key** in the app
opens a page here that says which app asks for a key and shows a code such as
`WDJB-MJHT`. Check that the app shows the same code, then press **Approve**
(or **Deny** if you did not just ask for one). The key goes straight to the
app and appears in your token list like any other; requests expire after 10
minutes. If you already have an active key with the same name, usually the
same device set up again, the page offers to revoke the old one (ticked by
default). The prefilled form mentions such keys too, but revokes nothing.

!!! warning "The token is shown once"
    Copy it immediately with **Copy** (or reveal it with **View**). The service
    stores only a keyed hash and cannot show the value again. If you lose it,
    rotate the token or create a new one.

Tokens look like `blablador-` followed by 64 hexadecimal characters. The
expiry date can be at most the configured maximum (365 days by default) in the
future.

## Use a token

Send the token as a bearer credential, the way OpenAI-compatible clients send
an API key:

```bash
curl https://api.blablador.fz-juelich.de/v1/models \
     -H "Authorization: Bearer $BLABLADOR_TOKEN"
```

Keep tokens out of source code, URLs, logs and chat messages; use your tool's
secret store or an environment variable.

## Manage your tokens

The table lists each token's name, creation time, last use (updated at most
once a minute), expiry and status. Times are shown in your browser's time zone.

| Action | What happens | Use it when |
| --- | --- | --- |
| **Renew** | Moves the expiry date; the token value stays the same. Also works for expired tokens. | A token you still control is about to expire. |
| **Rotate** | Replaces the value; the old value stops working immediately. The new value is shown once. | A token may have leaked, or as routine hygiene. |
| **Revoke** | The token stops working at once; it stays listed as *Revoked*. | You no longer need it, or it leaked. |
| **Delete** | Removes a revoked token from the list. | Cleaning up. |
| **Revoke All Tokens and Sessions** | Revokes every token you own and signs out all your browser sessions. | You suspect your account or a device is compromised. |

Rotating an expired token needs a new expiry date: renew it first, or create a
new token.

!!! tip "If a token leaked"
    Rotate or revoke it right away, then check **Last Used** for activity you
    do not recognise. Renewing does **not** help: it keeps the leaked value.

There is a limit on how many tokens one account can hold (100 by default,
counting revoked and expired ones). Delete revoked tokens you no longer need.

## Courses

New to teaching with Blablador? Start with [Teaching a course](teaching.md),
which also has a handout for your students.

To run a course, describe it under **Teaching a course?** on the dashboard:
its name, first and last day, seats and the quota you need, then accept the
terms and press **Request teacher role**. The form is shown when courses are
enabled (`courses.enabled` and `courses.allow_teacher_requests`). The
administrators see the request in the admin panel and, with mail enabled, are
told by email; they may change the quota. With mail you get an email when they
approve or deny it; otherwise the course appears under **My courses** once
approved.

The teacher role is for that course: it ends two days after the course's last
day, and you are mailed when it does. While you have it, further courses must
end by the last day of the course you asked for; the **Courses** card shows
when your role ends. For another course later, request the role again.

Once you are a teacher, the dashboard has a **Courses** card, with your
approved course already in it: press **New join link** to get its link.
When mail is enabled, the administrators are mailed about each new course,
and you are mailed when its quota is approved or rejected.

1. Enter the course name, a description (required; students see it on the
   join page), optionally a link to the course's web page, the first and last day, the number of seats and
   the quota you need (tokens per student and for the whole course; leave
   empty for no limit), and accept the terms. A course lasts at most 100 days
   and has at most 60 seats by default; you can run one course at a time.
   An administrator approves the quota, possibly changed, or rejects it with
   a note; after a rejection, **Request quota** asks again. Students can get
   tokens, and you can send invitations, only once it is approved.
2. Copy the **join link** and share it with your students only. It is shown
   once; **New join link** replaces it (the old one stops working).
3. Each student signs in, opens the link and presses **Join and get my token**.
   They get one token, `blablador-course-…`, that works from the first day
   until the end of the last day (UTC). Course tokens cannot be renewed or
   rotated, and a student cannot join a second time.
   Or press **Add students**: paste the students' addresses and adjust the
   message (every subject names the course). Use it again for students who
   come late, while seats are free; **Seats** raises a running course's
   seats, up to the configured maximum. The service mails each student a personal link that shows
   their token once; they need no account, and you never see the tokens.
   Each invitation holds a seat until it is used or you cancel it. For a
   student who lost their token, **Reissue** revokes it and mails a new link
   without using another seat. If a student later signs in with JSC and the
   same verified address, the token moves to their account.
4. **Students** lists who joined, and the invitations with their state, when each token was last used and how often.
   A token used far more than the others may have been shared: **Revoke** it.
   A revoked student's seat stays used.
5. **Revoke all and close** ends the course at once: every token stops working
   and the link is disabled.
6. **Delete** (once a course is closed or has ended) removes it with its
   students' tokens and invitations. Otherwise it is kept, and its tokens and
   invited addresses are removed `retention_days` after it ends.

Once all seats are claimed the link stops working, so a leaked link can be
used at most as many times as there are seats.

## Sign out

**Logout** ends the session on the server, so a copied session cookie stops
working too. Sessions also end on their own after at most 24 hours (one hour
for administrators).
