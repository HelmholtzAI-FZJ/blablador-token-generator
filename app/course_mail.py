"""Mail about teacher roles and courses: requests go to the administrators,
decisions to the person who asked. Sent after the change is committed, in
the background; a failed send is logged and never fails the request."""
import logging
from datetime import datetime, timedelta

from app import admin_mail
from app.config import get_config
from app.courses import QUOTA_APPROVED
from app.mailer import run_later, send_mail_later
from app.memberships import admin_recipients
from app.models import Course, User

logger = logging.getLogger("token_generator.audit")


def _enabled() -> bool:
    config = get_config()
    return config.smtp.enabled and config.courses.notify_by_mail


def _url(path: str) -> str:
    return f"{get_config().app.api_url.rstrip('/')}{path}"


def _limit(value: int | None) -> str:
    return "no limit" if value is None else f"{value:,} tokens"


def _dates(course: Course) -> str:
    last = (course.ends_at - timedelta(days=1)).date().isoformat()
    return f"{course.starts_at.date().isoformat()} to {last} (UTC)"


def _about(course: Course) -> str:
    text = f"{course.description}\n\n" if course.description else ""
    return text + (f"Course page: {course.url}\n" if course.url else "")


def _sign(body: str) -> str:
    return f"{body}Kind regards,\n{get_config().app.name}\n"


async def _notify_admins(category: str, subject: str, body: str) -> None:
    """Look up the admin recipients and mail them. Runs in a task with its own
    session, so a lookup or send failure is logged and never fails the request."""
    if not _enabled():
        return
    from app import database
    try:
        async with database.async_session_maker() as db:
            recipients = await admin_recipients(db, category)
    except Exception:
        logger.error("action=course_mail_recipients_failed", exc_info=True)
        return
    send_mail_later(recipients, f"{get_config().app.name}: {subject}", _sign(body))


def _to_user(user: User | None, subject: str, body: str) -> None:
    if _enabled() and user is not None and user.email:
        send_mail_later([user.email], f"{get_config().app.name}: {subject}", _sign(body))


def _day(moment: datetime) -> str:
    return f"{moment.date().isoformat()} (UTC)"


def teacher_role_requested(user: User, course: Course) -> None:
    run_later(_notify_admins(
        admin_mail.TEACHER_REQUESTS,
        "teacher role requested",
        f"{user.name} <{user.email}> asks for the teacher role, to run the course \"{course.name}\".\n\n"
        f"{_about(course)}Dates: {_dates(course)}\nSeats: {course.max_seats}\n"
        f"Requested per student: {_limit(course.requested_student_limit)}\n"
        f"Requested per course: {_limit(course.requested_course_limit)}\n\n"
        f"Approve or deny it in the admin panel, Users tab:\n{_url('/admin/tokens')}\n\n",
    ))


def teacher_role_given(user: User, course: Course, until: datetime, *, requested: bool) -> None:
    what = ("approved your request for the teacher role and your course" if requested
            else "gave you the teacher role for the course")
    _to_user(
        user, "teacher role approved" if requested else "you can now run courses",
        f"Dear {user.name},\n\nAn administrator {what} "
        f"\"{course.name}\" ({_dates(course)}).\n\n"
        f"Per student: {_limit(course.student_limit)}\nPer course: {_limit(course.course_limit)}\n\n"
        f"Create the course's join link, or invite your students, in the \"My courses\" tab of your "
        f"dashboard:\n{_url('/dashboard')}\n\n"
        f"The teacher role lasts while the course does: it ends on {_day(until)}.\n\n",
    )


def teacher_assigned(user: User, course: Course, admin: User, until: datetime) -> None:
    """Tell the administrators that one of them made someone a teacher."""
    run_later(_notify_admins(
        admin_mail.TEACHERS_ASSIGNED,
        f"new course \"{course.name}\"",
        f"{admin.name} <{admin.email}> made {user.name} <{user.email}> a teacher "
        f"for the course \"{course.name}\".\n\n"
        f"Dates: {_dates(course)}\nSeats: {course.max_seats}\n"
        f"Per student: {_limit(course.student_limit)}\nPer course: {_limit(course.course_limit)}\n"
        f"Teacher role ends: {_day(until)}\n\n"
        f"Review it in the admin panel, Courses tab:\n{_url('/admin/tokens')}\n\n",
    ))


def teacher_request_denied(user: User, course: Course | None, note: str | None) -> None:
    what = f" to run the course \"{course.name}\"" if course is not None else ""
    reason = f"Note: {note}\n\n" if note else ""
    _to_user(
        user, "teacher role not approved",
        f"Dear {user.name},\n\nAn administrator did not approve your request for the teacher role{what}.\n\n"
        f"{reason}You can make a new request on your dashboard:\n{_url('/dashboard')}\n\n",
    )


def teacher_role_ended(user: User) -> None:
    _to_user(
        user, "teacher role ended",
        f"Dear {user.name},\n\nYour course has ended, and so has the teacher role you were given for it.\n\n"
        f"To run another course, request the teacher role again:\n{_url('/dashboard')}\n\n",
    )


def teacher_role_granted(user: User) -> None:
    # The role only does anything while courses are on; say nothing otherwise.
    if not get_config().courses.enabled:
        return
    _to_user(
        user, "you can now run courses",
        f"Dear {user.name},\n\nAn administrator gave you the teacher role. "
        f"You can now create courses in the \"My courses\" tab of your dashboard:\n{_url('/dashboard')}\n\n",
    )


def course_quota_requested(course: Course, teacher: User, *, new: bool) -> None:
    pending = course.quota_status != QUOTA_APPROVED
    what = "new course" if new else "course quota request"
    action = ("Students get tokens only once you approve its quota; approve or reject it"
              if pending else "Its quota applied at once (no approval needed); review it")
    run_later(_notify_admins(
        admin_mail.COURSE_QUOTAS,
        f"{what} \"{course.name}\"",
        f"{teacher.name} <{teacher.email}> "
        f"{'created the course' if new else 'asks for a quota for the course'} \"{course.name}\".\n\n"
        f"{_about(course)}Dates: {_dates(course)}\nSeats: {course.max_seats}\n"
        f"Requested per student: {_limit(course.requested_student_limit)}\n"
        f"Requested per course: {_limit(course.requested_course_limit)}\n\n"
        f"{action} in the admin panel, Courses tab:\n{_url('/admin/tokens')}\n\n",
    ))


def course_quota_approved(course: Course, teacher: User | None) -> None:
    _to_user(
        teacher, f"course \"{course.name}\" approved",
        f"Dear {teacher.name if teacher else ''},\n\nAn administrator approved the quota of your course "
        f"\"{course.name}\" ({_dates(course)}).\n\n"
        f"Per student: {_limit(course.student_limit)}\nPer course: {_limit(course.course_limit)}\n\n"
        f"Students can now get their tokens with the join link or an invitation. "
        f"Manage the course on your dashboard:\n{_url('/dashboard')}\n\n",
    )


def course_quota_rejected(course: Course, teacher: User | None) -> None:
    _to_user(
        teacher, f"course \"{course.name}\" not approved",
        f"Dear {teacher.name if teacher else ''},\n\nAn administrator did not approve the quota of your course "
        f"\"{course.name}\".\n\nNote: {course.quota_review_note}\n\n"
        f"You can request a quota again on your dashboard:\n{_url('/dashboard')}\n\n",
    )
