"""Kinds of mail sent to the administrators. Each administrator chooses
which kinds they receive (admin panel, Email tab); all are on by default."""
NEW_USER = "new_user"
TEACHER_REQUESTS = "teacher_requests"
TEACHERS_ASSIGNED = "teachers_assigned"
COURSE_QUOTAS = "course_quotas"
ORPHANED_APPLICATIONS = "orphaned_applications"

CATEGORIES: dict[str, str] = {
    NEW_USER: "New accounts",
    TEACHER_REQUESTS: "Teacher role requests",
    TEACHERS_ASSIGNED: "Teachers made by another administrator",
    COURSE_QUOTAS: "New courses and course quota requests",
    ORPHANED_APPLICATIONS: "Applications left without an owner",
}
