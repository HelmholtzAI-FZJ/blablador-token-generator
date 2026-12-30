import uuid
from datetime import datetime
from sqlalchemy import BigInteger, String, DateTime, Boolean, Float, CheckConstraint, Column, ForeignKey, Index, Integer, Table, Text, UniqueConstraint, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from typing import Optional

from app.timeutil import utcnow


class Base(DeclarativeBase):
    pass


user_roles = Table(
    "user_roles",
    Base.metadata,
    Column("user_id", String(36), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    Column("role_id", String(36), ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True, index=True),
)


class RateCategory(Base):
    """How the API gateway throttles a user (external, internal, elevated,
    punished, banned, ...). A user without one set by hand is banned,
    internal or external by their email domain (see BannedDomain, InternalDomain)."""

    __tablename__ = "rate_categories"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    name: Mapped[str] = mapped_column(String(32), unique=True)
    description: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class InternalDomain(Base):
    """An email domain whose users are internal unless set otherwise."""

    __tablename__ = "internal_domains"

    domain: Mapped[str] = mapped_column(String(253), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class BannedDomain(Base):
    """An email domain whose users, and those of its subdomains, are banned
    unless set otherwise, or a regular expression matched against the domain."""

    __tablename__ = "banned_domains"

    domain: Mapped[str] = mapped_column(String(253), primary_key=True)
    is_pattern: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Role(Base):
    """A role an administrator defined, such as operator or maintainer.

    The built-in admin and teacher roles are the users' is_admin and
    is_teacher flags; a defined role may grant the same permissions.
    """

    __tablename__ = "roles"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    name: Mapped[str] = mapped_column(String(32), unique=True)
    description: Mapped[str | None] = mapped_column(String(255), nullable=True)
    grants_admin: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    grants_teaching: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    # Which models the API gateway shows its holders: "all", "allow" (only
    # those matching model_patterns) or "deny" (all but those matching).
    model_access: Mapped[str] = mapped_column(String(8), default="all", server_default=text("'all'"))
    # Glob patterns, one per line.
    model_patterns: Mapped[str] = mapped_column(Text, default="", server_default=text("''"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    users: Mapped[list["User"]] = relationship(
        "User", secondary=user_roles, back_populates="roles", passive_deletes=True, lazy="raise"
    )


class RoleDomain(Base):
    """An email domain whose users, and those of its subdomains, hold a
    role at the API gateway without it being given to them one by one."""

    __tablename__ = "role_domains"

    role_id: Mapped[str] = mapped_column(String(36), ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True)
    domain: Mapped[str] = mapped_column(String(253), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        # Local accounts log in by email, so their emails are unique. OAuth
        # accounts are identified by subject; their email is profile data an
        # identity provider may not have verified, so it must not be unique.
        Index(
            "uq_users_local_email", "email", unique=True,
            sqlite_where=text("unity_id IS NULL"),
            postgresql_where=text("unity_id IS NULL"),
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    unity_id: Mapped[str | None] = mapped_column(String(255), unique=True, index=True, nullable=True)
    email: Mapped[str] = mapped_column(String(255), index=True)
    name: Mapped[str] = mapped_column(String(255))
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False)
    # Whether the email was verified when last signing in; only then may it
    # claim application invitations sent to that address.
    email_verified: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    # Embedded in session JWTs; bumping it invalidates all existing sessions.
    session_epoch: Mapped[int] = mapped_column(Integer, default=0)
    # Granted by an admin: may run courses.
    is_teacher: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    # When the user asked for the teacher role; cleared once decided.
    teacher_requested_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    # When a teacher role granted from a request ends; None while the role
    # is not held or does not end.
    teacher_until: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, index=True)
    # Created by using a mailed course invitation: owns course tokens, cannot
    # sign in, and never gets a password or a role. Replaced by the real
    # account when someone signs in with this address verified.
    is_course_user: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    # Set by an administrator; None means internal or external by email domain.
    rate_category_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("rate_categories.id", ondelete="SET NULL"), index=True, nullable=True
    )
    rate_category: Mapped[Optional["RateCategory"]] = relationship(lazy="raise")

    tokens: Mapped[list["Token"]] = relationship(
        "Token", back_populates="user", cascade="all, delete-orphan", foreign_keys="Token.user_id"
    )
    memberships: Mapped[list["ApplicationMember"]] = relationship(
        "ApplicationMember", back_populates="user", passive_deletes=True
    )
    roles: Mapped[list["Role"]] = relationship(
        "Role", secondary=user_roles, back_populates="users", passive_deletes=True, lazy="raise",
        order_by="Role.name",
    )
    linked_logins: Mapped[list["LinkedLogin"]] = relationship(
        "LinkedLogin", back_populates="user", passive_deletes=True, lazy="raise",
        order_by="LinkedLogin.created_at",
    )


class AdminMailOptOut(Base):
    """A kind of administrator mail (app.admin_mail) this account does not
    want; every other kind is sent."""

    __tablename__ = "admin_mail_opt_outs"

    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    category: Mapped[str] = mapped_column(String(40), primary_key=True)


class LinkedLogin(Base):
    """A further identity-provider subject that signs in to the account.

    Added only by the account holder, who proves control of both: signed in
    to the account, they complete a fresh sign-in with the other identity.
    An email address never links identities.
    """

    __tablename__ = "linked_logins"
    __table_args__ = (UniqueConstraint("subject", name="uq_linked_logins_subject"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    subject: Mapped[str] = mapped_column(String(255))
    # The identity's email when linked, to tell the logins apart.
    email: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    user: Mapped["User"] = relationship("User", back_populates="linked_logins")


class Application(Base):
    """A service or program that authenticates with its own tokens.

    Owners manage its people and may delete it; members manage its tokens.
    An application whose last owner left is orphaned until an admin takes
    it over.
    """

    __tablename__ = "applications"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    name: Mapped[str] = mapped_column(String(255))
    description: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    orphaned_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, index=True)
    # Set by an administrator; None means its tokens follow their creator.
    rate_category_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("rate_categories.id", ondelete="SET NULL"), index=True, nullable=True
    )
    rate_category: Mapped[Optional["RateCategory"]] = relationship(lazy="raise")

    members: Mapped[list["ApplicationMember"]] = relationship(
        "ApplicationMember", back_populates="application", cascade="all, delete-orphan"
    )
    tokens: Mapped[list["Token"]] = relationship(
        "Token", back_populates="application", cascade="all, delete-orphan"
    )


ROLE_OWNER = "owner"
ROLE_MEMBER = "member"


class ApplicationMember(Base):
    """A person's role in an application.

    Added by email; user_id stays empty (an invitation) until someone with
    that verified email signs in.
    """

    __tablename__ = "application_members"
    __table_args__ = (
        UniqueConstraint("application_id", "email", name="uq_application_members_email"),
        UniqueConstraint("application_id", "user_id", name="uq_application_members_user"),
        CheckConstraint("role IN ('owner', 'member')", name="ck_application_members_role"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    application_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("applications.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=True
    )
    email: Mapped[str] = mapped_column(String(255), index=True)
    role: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    application: Mapped["Application"] = relationship("Application", back_populates="members")
    user: Mapped[Optional["User"]] = relationship("User", back_populates="memberships")


class Course(Base):
    """A time-boxed course. Students who sign in and open its join link get
    one course token each, valid from starts_at until ends_at.

    The join code is stored as a keyed hash; seats_claimed only grows, so a
    seat a student gave up or lost cannot be claimed again.
    """

    __tablename__ = "courses"
    __table_args__ = (
        CheckConstraint("seats_claimed >= 0 AND seats_claimed <= max_seats", name="ck_courses_seats"),
        CheckConstraint("ends_at > starts_at", name="ck_courses_dates"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    name: Mapped[str] = mapped_column(String(255))
    # Required for new courses; courses from before 1.8 have none.
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    teacher_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), index=True, nullable=True
    )
    starts_at: Mapped[datetime] = mapped_column(DateTime)
    ends_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    max_seats: Mapped[int] = mapped_column(Integer)
    seats_claimed: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    join_code_hash: Mapped[str | None] = mapped_column(String(64), unique=True, nullable=True)
    terms_version: Mapped[str] = mapped_column(String(32))
    terms_accepted_at: Mapped[datetime] = mapped_column(DateTime)
    suspended_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    suspended_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    # Usage quota: the teacher requests limits, an admin approves them
    # (possibly changed) or rejects them. Students get tokens only once
    # approved. Courses from before quotas count as approved, without limits.
    quota_status: Mapped[str] = mapped_column(String(16), default="pending", server_default=text("'approved'"))
    requested_student_limit: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    requested_course_limit: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    quota_requested_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    student_limit: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    course_limit: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    # Multiplies the gateway's rate limits for the course's students, in (0, 1).
    rate_k: Mapped[float | None] = mapped_column(Float, nullable=True)
    quota_reviewed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    quota_reviewed_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL", name="fk_courses_quota_reviewed_by_id"),
        nullable=True
    )
    quota_review_note: Mapped[str | None] = mapped_column(String(500), nullable=True)

    teacher: Mapped[Optional["User"]] = relationship("User", foreign_keys=[teacher_id])
    seats: Mapped[list["CourseSeat"]] = relationship(
        "CourseSeat", back_populates="course", cascade="all, delete-orphan"
    )


class CourseSeat(Base):
    """A student's claim on a course: at most one per student."""

    __tablename__ = "course_seats"
    __table_args__ = (
        UniqueConstraint("course_id", "user_id", name="uq_course_seats_user"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    course_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("courses.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    claimed_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    course: Mapped["Course"] = relationship("Course", back_populates="seats")
    user: Mapped["User"] = relationship("User")


class CourseInvitation(Base):
    """A single-use join link mailed to one address. It holds a seat until
    claimed or cancelled; anyone signed in may claim it, since students
    often sign in with another address than the one their teacher has."""

    __tablename__ = "course_invitations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    course_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("courses.id", ondelete="CASCADE"), index=True
    )
    email: Mapped[str] = mapped_column(String(255))
    # Null once claimed or cancelled, so the link cannot be used again.
    code_hash: Mapped[str | None] = mapped_column(String(64), unique=True, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    sent_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    send_count: Mapped[int] = mapped_column(Integer, default=1, server_default=text("1"))
    delivery_failed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    claimed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    claimed_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    cancelled_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    # The link itself, kept only while open and only with
    # courses.admin_can_view_invitation_links (for testing).
    link: Mapped[str | None] = mapped_column(String(512), nullable=True)

    claimed_by: Mapped[Optional["User"]] = relationship("User")


TOKEN_OWNER_CHECK = (
    "(CASE WHEN user_id IS NULL THEN 0 ELSE 1 END)"
    " + (CASE WHEN application_id IS NULL THEN 0 ELSE 1 END)"
    " + (CASE WHEN course_invitation_id IS NULL THEN 0 ELSE 1 END) = 1"
)


class Token(Base):
    """A personal token (user_id), an application token (application_id),
    or a course token mailed to an invited address (course_invitation_id).
    A course token taken through the shared link is a personal token of the
    signed-in student with course_id set."""

    __tablename__ = "tokens"
    __table_args__ = (
        CheckConstraint(TOKEN_OWNER_CHECK, name="ck_tokens_owner"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=True
    )
    application_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("applications.id", ondelete="CASCADE"), index=True, nullable=True
    )
    course_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("courses.id", ondelete="CASCADE", name="fk_tokens_course_id"),
        index=True, nullable=True
    )
    course_invitation_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("course_invitations.id", ondelete="CASCADE", name="fk_tokens_course_invitation_id"),
        index=True, nullable=True
    )
    # Who created an application token; it outlives their membership.
    created_by_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL", name="fk_tokens_created_by_id"),
        index=True, nullable=True
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(255))
    description: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    last_used_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    revoked_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    # The tightest expiry warning already mailed (threshold in days) and when,
    # so a daily run warns once per threshold instead of every day.
    expiry_notified_days: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    expiry_notified_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    # Validations of a course token, for spotting a shared or leaked one.
    use_count: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))

    user: Mapped[Optional["User"]] = relationship("User", back_populates="tokens", foreign_keys=[user_id])
    application: Mapped[Optional["Application"]] = relationship("Application", back_populates="tokens")
    created_by: Mapped[Optional["User"]] = relationship("User", foreign_keys=[created_by_id])
    course: Mapped[Optional["Course"]] = relationship("Course")
    course_invitation: Mapped[Optional["CourseInvitation"]] = relationship("CourseInvitation")

    @property
    def reported_user(self) -> Optional["User"]:
        """The person validation reports: the owner, or an application
        token's creator while their account exists."""
        return self.user or self.created_by


class RevokedJWT(Base):
    """Tracks revoked session JWTs (the access_token cookie).

    When a user logs out, their JWT jti is added here so the token
    can't be replayed even if stolen.  Entries are purged (on the next
    logout) once the JWT's natural expiry has passed.
    """

    __tablename__ = "revoked_jwts"

    jti: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    revoked_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime, index=True)


class DeletedUser(Base):
    """Tombstone for deleted users.

    OAuth login recreates users from provider data, so a plain row
    deletion would silently resurrect the account on next login.
    This table records deletion so re-login is blocked until an
    admin explicitly re-creates the user. It holds keyed hashes of the
    subject and email only (see app/tombstones.py).
    """

    __tablename__ = "deleted_users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    unity_id_hash: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)
    email_hash: Mapped[str] = mapped_column(String(64), index=True)
    deleted_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class KeyRequest(Base):
    """An app asking for an API key (the key hand-off, like OAuth's device
    flow). The app holds the request id and polls with it; only its SHA-256
    is stored. The user approves by the short user_code. The new token's
    value is kept encrypted only until the app collects it."""

    __tablename__ = "key_requests"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    request_hash: Mapped[str] = mapped_column(String(64), unique=True)
    user_code: Mapped[str] = mapped_column(String(8), unique=True)
    name: Mapped[str] = mapped_column(String(255))
    description: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    days: Mapped[int] = mapped_column(Integer)
    return_url: Mapped[str | None] = mapped_column(String(200), nullable=True)
    # pending, approved, denied or collected.
    status: Mapped[str] = mapped_column(String(16), default="pending")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    last_polled_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    decided_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=True
    )
    token_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("tokens.id", ondelete="SET NULL"), index=True, nullable=True
    )
    sealed_token: Mapped[str | None] = mapped_column(String(512), nullable=True)
