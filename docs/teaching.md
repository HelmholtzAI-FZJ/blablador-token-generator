# Teaching a course with Blablador

This page is for teachers who want their students to use Blablador during a
course: a workshop, a lecture series, a hackathon. It covers what to ask for,
how to get keys to your students and what to tell them. The
[user guide](user-guide.md#courses) describes each button in more detail.

!!! info "In short"
    1. Ask for the teacher role for your course on the dashboard.
    2. Wait for an administrator to approve it.
    3. Send your students a join link or mailed invitations.
    4. Give them the [student handout](#what-to-give-your-students) below.
    5. Keep an eye on the **Students** list during the course; close it at the
       end if you want the keys to stop early.

## Before you start

Plan a few weeks ahead. Approval is done by a person and may take a few days.

Decide on:

- **Dates.** The first and last day of the course. Student keys work from
  00:00 UTC on the first day until the end of the last day (UTC), and not
  outside that window. A course lasts at most 100 days and may start up to
  180 days ahead (the defaults; your service may differ).
- **Seats.** How many students, including a few spares for late arrivals.
  At most 60 by default. You can raise the number while the course runs, up
  to that maximum, but a seat once used is never given back.
- **Quota.** How many model tokens (the units Blablador counts text in, not
  API keys) one student may use, and how many the whole course may use.
  Leave a field empty for no limit. If unsure, estimate the exercises: a
  chat exchange is typically a few hundred to a few thousand tokens.
- **How students get their keys.** A shared join link (students sign in with
  JSC Login) or mailed personal invitations (students need no account). See
  [below](#3-hand-out-keys).

Student keys are throttled more than personal keys, so that one course cannot
crowd out everyone else. Ask the administrators if your course needs more.

You can run one course at a time, and your teacher role covers only the
course you asked for.

## 1. Request the teacher role

Sign in to the token service (for Jülich,
`https://token.blablador.fz-juelich.de`) with **Login with JSC Login**. On the
dashboard, find **Teaching a course?** and fill in:

- the course name,
- the first and last day,
- the number of seats,
- the quota per student and for the whole course,

then accept the terms and press **Request teacher role**.

If you do not see the form, courses are not enabled on this service: contact
the administrators.

## 2. Wait for approval

The administrators are told about your request. They approve it, possibly
with a changed quota, or deny it with a note. You get an email either way
(if mail is enabled; otherwise the course appears under **My courses** once
approved).

After approval your dashboard has a **Courses** card with your course in it,
and it shows when your teacher role ends: two days after the last day of
the course. For a later course, request the role again.

## 3. Hand out keys

Pick one of the two ways, or mix them.

=== "Join link"

    Press **New join link** and copy the link. It is shown once; pressing
    the button again makes a new link and the old one stops working.

    Share it only with your students (course page, mail to the class, slide in
    the first session). Each student:

    1. opens the link,
    2. signs in with JSC Login,
    3. presses **Join and get my token** and copies the key shown.

    Each student can join once. When all seats are taken the link stops
    working, so a link that leaks can be used at most as many times as you
    have seats.

    Best when students already have, or can easily get, a JSC Login account.

=== "Mailed invitations"

    Press **Add students**, paste the students' email addresses and adjust
    the message if you like. Each student gets a personal, single-use link
    that shows their key once. They do not need an account, and replies to
    the mail go to you.

    Each invitation holds a seat until it is used or you cancel it. Use
    **Add students** again for late arrivals. If a student loses their key,
    **Reissue** revokes it and mails a new link without using another seat.

    Best for external participants without a JSC account.

You never see your students' keys, and you cannot get them back for a
student. See [common questions](#common-questions) for lost keys.

## 4. During the course

**Students** lists who joined, the open invitations, and for each key when it
was last used and how often. A key used far more than the others may have
been shared: **Revoke** it. The student's seat stays used.

**Revoke all and close** ends the course immediately: every student key
stops working and the join link is disabled. You do not need it at the end
of a normal course, since the keys stop on their own after the last day.

## 5. After the course

Nothing has to be done. The keys stop working after the last day; they are
deleted automatically some time later (30 days by default). Your teacher role
ends two days after the course and you are mailed when it does.

**Delete** removes a closed or ended course together with its students' keys
and invitations right away, if you prefer not to keep the record.

## What to give your students

Copy, adapt and hand this out in the first session or with the course
material. Replace the parts in angle brackets.

```markdown
# Using Blablador in <course name>

Blablador is the large language model service of Helmholtz AI at
Forschungszentrum Jülich. In this course you get a personal API key for it.

## Get your key

<Join link:> Open <join link>, sign in with JSC Login and press
"Join and get my token".
<Invitation:> Open the link in the email you received from Blablador.

Copy the key right away: it is shown only once. It starts with
`blablador-course-` and works from <first day> until the end of <last day>.

## Use your key

Blablador speaks the OpenAI API. Point any OpenAI-compatible client at
https://api.blablador.fz-juelich.de/v1 and use your key as the
API key.

Set the key as an environment variable instead of writing it in your code:

    export OPENAI_API_KEY="blablador-course-..."
    export OPENAI_BASE_URL="https://api.blablador.fz-juelich.de/v1"

List the available models:

    curl "$OPENAI_BASE_URL/models" -H "Authorization: Bearer $OPENAI_API_KEY"

From Python (`pip install openai`):

    from openai import OpenAI
    client = OpenAI()  # reads OPENAI_API_KEY and OPENAI_BASE_URL
    reply = client.chat.completions.create(
        model="<model name from the list>",
        messages=[{"role": "user", "content": "Hello!"}],
    )
    print(reply.choices[0].message.content)

## Rules

- The key is personal. Do not share it, commit it to Git or paste it into
  chats. Shared keys are revoked.
- Your key has a usage limit for this course. If you hit it, tell <teacher>.
- If you lose your key, tell <teacher>.
- Do not send personal or confidential data to the models.
```

Check the API address and a model name yourself before handing it out: open
`<api address>/v1/models` with your own key (see [Use a token](user-guide.md#use-a-token)).

## Common questions

**A student's key does not work.** Before the first day and after the last
day (UTC) course keys are refused. Otherwise check the **Students** list:
the key may have been revoked, or the student hit their quota.

**A student lost their key.** With an invitation, press **Reissue**. With the
join link the student cannot join again; invite them by mail instead (this
uses another seat).

**More students turned up.** Press **Seats** to raise the number (up to the
maximum), then share the link again or use **Add students**.

**I need a second course at the same time, more seats or a longer course.**
Ask the administrators; these limits are set for the whole service.
