#!/usr/bin/env python
# app/services/admin_service.py

"""
Project Name: ACM-Meeting-Records
Project Author(s): Joseph Lefkovitz (github.com/lefkovitz)
Last Modified: 12/14/2026

File Purpose: Admin service for the project.
"""

# Standard library imports.
import datetime
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from uuid import uuid4

# Third-party imports.
from flask import current_app
from sqlalchemy.exc import SQLAlchemyError

# Local application imports.
from app.extensions import db
from app.services.api_service import attachment_file, attachment_filename
from app.services.mfa_service import disable_mfa_for_user
from app.models import Attachments, Attendees, Meetings, Minutes, Users
from app.utils import dayton_now, generate_meeting_code, is_admin, is_not_admin, sha_hash


class AdminResultStatus(str, Enum):
    """Granular outcomes for admin operations."""

    SUCCESS = "success"
    INVALID_MEETING_DATA = "invalid_meeting_data"
    MEETING_NOT_FOUND = "meeting_not_found"
    MEETING_STATE_INVALID = "meeting_state_invalid"
    USER_NOT_FOUND = "user_not_found"
    ATTENDEE_EXISTS = "attendee_exists"
    ATTENDEE_NOT_FOUND = "attendee_not_found"
    MINUTES_ENTRY_NOT_FOUND = "minutes_entry_not_found"
    MINUTES_EDITORS_FULL = "minutes_editors_full"
    NO_FILE_SELECTED = "no_file_selected"
    INVALID_FILE_TYPE = "invalid_file_type"
    INVALID_FILENAME = "invalid_filename"
    ATTACHMENT_EXISTS = "attachment_exists"
    ATTACHMENT_NOT_FOUND = "attachment_not_found"
    ALREADY_ADMIN = "already_admin"
    ALREADY_USER = "already_user"
    CANNOT_DEMOTE_SELF = "cannot_demote_self"
    CANNOT_DISABLE_SELF = "cannot_disable_self"
    MFA_ALREADY_DISABLED = "mfa_already_disabled"
    ACCOUNT_ALREADY_DISABLED = "account_already_disabled"
    ACCOUNT_ALREADY_ENABLED = "account_already_enabled"
    MEETING_STARTED_FUTURE = "meeting_started_future"


@dataclass(slots=True)
class AdminOperationResult:
    """Outcome for admin operations that mutate state."""

    statuses: tuple[AdminResultStatus, ...]
    meeting: Meetings | None = None
    attendee: Attendees | None = None
    minutes_entry: Minutes | None = None
    attachment: Attachments | None = None
    meeting_code: str | None = None
    user: Users | None = None


@dataclass(slots=True)
class AdminDashboardViewData:
    """Data required to render the admin dashboard."""

    meeting: Meetings
    attendees: list[Attendees]
    minutes: list[Minutes]
    attachments: list[Attachments]


@dataclass(slots=True)
class UsersListViewData:
    """Data required to render the users admin page."""

    users: list[Users]
    total_meetings: int
    most_recent_meeting_date: datetime.datetime | None
    active_user_count: int
    since: str | None


def create_meeting(
    title: str,
    description: str,
    admin_only: bool,
    host_username: str,
) -> AdminOperationResult:
    """Create a meeting and persist it to the database."""
    if not title.strip() or not description.strip():
        return AdminOperationResult(statuses=(AdminResultStatus.INVALID_MEETING_DATA,))

    meeting = Meetings(
        state="not started",
        title=title,
        description=description,
        host=f"{host_username} - ACM at UDayton",
        code_hash=None,
        admin_only=admin_only,
    )
    db.session.add(meeting)
    db.session.commit()
    current_app.logger.info("Created meeting %s by %s", meeting.id, host_username)
    return AdminOperationResult(statuses=(AdminResultStatus.SUCCESS,), meeting=meeting)


def get_dashboard_data(meeting_id: int) -> AdminDashboardViewData | None:
    """Return the dashboard data for a meeting."""
    meeting = db.session.get(Meetings, meeting_id)
    if meeting is None:
        return None

    attendees = Attendees.query.filter_by(meeting=meeting_id).all()
    minutes = Minutes.query.filter_by(meeting=meeting_id).all()
    attachments = Attachments.query.filter_by(meeting=meeting_id).all()
    return AdminDashboardViewData(
        meeting=meeting,
        attendees=attendees,
        minutes=minutes,
        attachments=attachments,
    )


def update_meeting_times(
    meeting_id: int,
    changes: dict[str, datetime.datetime | None],
) -> AdminOperationResult:
    """Validate meeting times and update the meeting state and join code."""
    meeting = db.session.get(Meetings, meeting_id, with_for_update=True)
    if meeting is None:
        return AdminOperationResult(statuses=(AdminResultStatus.MEETING_NOT_FOUND,))

    event_start = changes.get("event_start", meeting.event_start)
    event_end = changes.get("event_end", meeting.event_end)
    if event_start is None and "event_start" not in changes and event_end is not None:
        return AdminOperationResult(statuses=(AdminResultStatus.INVALID_MEETING_DATA,))

    now = dayton_now()
    if event_start is not None and (
        event_start > now
        or (event_end is not None and (event_end > now or event_end < event_start))
    ):
        return AdminOperationResult(statuses=(AdminResultStatus.INVALID_MEETING_DATA,))

    previous_state = meeting.state
    meeting_code = None
    meeting.event_start = event_start
    if event_start is None:
        meeting.event_end = None
        meeting.state = "not started"
    else:
        meeting.event_end = event_end
        meeting.state = "ended" if event_end is not None else "active"
        if meeting.state == "active" and (
            previous_state != "active" or meeting.code_hash is None
        ):
            meeting_code = generate_meeting_code()
            meeting.code_hash = sha_hash(meeting_code)

    db.session.commit()
    return AdminOperationResult(
        statuses=(AdminResultStatus.SUCCESS,), meeting=meeting, meeting_code=meeting_code
    )


def start_meeting(meeting_id: int, username: str) -> AdminOperationResult:
    """Activate a meeting and generate a join code."""
    meeting = db.session.get(Meetings, meeting_id, with_for_update=True)
    if meeting is None:
        return AdminOperationResult(statuses=(AdminResultStatus.MEETING_NOT_FOUND,))

    if meeting.state != "not started":
        return AdminOperationResult(
            statuses=(AdminResultStatus.MEETING_STATE_INVALID,),
            meeting=meeting,
        )

    meeting_code = generate_meeting_code()
    meeting.code_hash = sha_hash(meeting_code)
    meeting.state = "active"
    meeting.event_start = dayton_now()

    # A restarted meeting or a manual check-in may already include this administrator.
    if Attendees.query.filter_by(meeting=meeting_id, username=username).first() is None:
        db.session.add(Attendees(username=username, meeting=meeting_id))
    db.session.commit()
    current_app.logger.info("Started meeting %s by %s", meeting.id, username)
    return AdminOperationResult(
        statuses=(AdminResultStatus.SUCCESS,),
        meeting=meeting,
        meeting_code=meeting_code,
    )


def reset_meeting_code(meeting_id: int) -> AdminOperationResult:
    """Generate a new join code for an active meeting."""
    meeting = db.session.get(Meetings, meeting_id, with_for_update=True)
    if meeting is None:
        return AdminOperationResult(statuses=(AdminResultStatus.MEETING_NOT_FOUND,))

    if meeting.state != "active":
        return AdminOperationResult(
            statuses=(AdminResultStatus.MEETING_STATE_INVALID,),
            meeting=meeting,
        )

    meeting_code = generate_meeting_code()
    meeting.code_hash = sha_hash(meeting_code)
    db.session.commit()
    return AdminOperationResult(
        statuses=(AdminResultStatus.SUCCESS,),
        meeting=meeting,
        meeting_code=meeting_code,
    )


def end_meeting(meeting_id: int) -> AdminOperationResult:
    """End an active meeting."""
    meeting = db.session.get(Meetings, meeting_id, with_for_update=True)
    if meeting is None:
        return AdminOperationResult(statuses=(AdminResultStatus.MEETING_NOT_FOUND,))

    if meeting.state != "active":
        return AdminOperationResult(
            statuses=(AdminResultStatus.MEETING_STATE_INVALID,),
            meeting=meeting,
        )

    event_end_time = dayton_now()
    if meeting.event_start is not None and event_end_time < meeting.event_start:
        return AdminOperationResult(statuses=(AdminResultStatus.MEETING_STARTED_FUTURE,))

    meeting.state = "ended"
    meeting.event_end = event_end_time
    db.session.commit()
    current_app.logger.info("Ended meeting %s", meeting.id)
    return AdminOperationResult(statuses=(AdminResultStatus.SUCCESS,), meeting=meeting)


def add_attendee(meeting_id: int, attendee_username: str) -> AdminOperationResult:
    """Add an attendee to a meeting if the user exists and is not already present."""
    meeting = db.session.get(Meetings, meeting_id, with_for_update=True)
    if meeting is None:
        return AdminOperationResult(statuses=(AdminResultStatus.MEETING_NOT_FOUND,))

    if Users.query.filter_by(username=attendee_username).first() is None:
        return AdminOperationResult(statuses=(AdminResultStatus.USER_NOT_FOUND,))

    if Attendees.query.filter_by(meeting=meeting_id, username=attendee_username).first() is not None:
        return AdminOperationResult(statuses=(AdminResultStatus.ATTENDEE_EXISTS,))

    attendee = Attendees(meeting=meeting_id, username=attendee_username)
    db.session.add(attendee)
    db.session.commit()
    return AdminOperationResult(statuses=(AdminResultStatus.SUCCESS,), attendee=attendee)


def remove_attendee(meeting_id: int, attendee_id: int) -> AdminOperationResult:
    """Remove an attendee from a meeting."""
    meeting = db.session.get(Meetings, meeting_id, with_for_update=True)
    if meeting is None:
        return AdminOperationResult(statuses=(AdminResultStatus.MEETING_NOT_FOUND,))

    attendee = Attendees.query.filter_by(id=attendee_id, meeting=meeting_id).first()
    if attendee is None:
        return AdminOperationResult(statuses=(AdminResultStatus.ATTENDEE_NOT_FOUND,))

    db.session.delete(attendee)
    db.session.commit()
    return AdminOperationResult(statuses=(AdminResultStatus.SUCCESS,), attendee=attendee)


def save_minutes(
    meeting_id: int,
    meeting_minutes: str,
    username: str,
    minutes_id: int | None = None,
) -> AdminOperationResult:
    """Create or update meeting minutes."""
    meeting = db.session.get(Meetings, meeting_id, with_for_update=True)
    if meeting is None:
        return AdminOperationResult(statuses=(AdminResultStatus.MEETING_NOT_FOUND,))

    if minutes_id is not None:
        minutes_entry = Minutes.query.filter_by(id=minutes_id, meeting=meeting_id).first()
        if minutes_entry is None:
            return AdminOperationResult(statuses=(AdminResultStatus.MINUTES_ENTRY_NOT_FOUND,))

        if username not in minutes_entry.username_by.split(", "):
            editors = f"{minutes_entry.username_by}, {username}"
            if len(editors) > Minutes.username_by.type.length:
                return AdminOperationResult(statuses=(AdminResultStatus.MINUTES_EDITORS_FULL,))
            minutes_entry.username_by = editors
        minutes_entry.notes = meeting_minutes
        db.session.commit()
        return AdminOperationResult(statuses=(AdminResultStatus.SUCCESS,), minutes_entry=minutes_entry)

    minutes_entry = Minutes(meeting=meeting_id, username_by=username, notes=meeting_minutes)
    db.session.add(minutes_entry)
    db.session.commit()
    return AdminOperationResult(statuses=(AdminResultStatus.SUCCESS,), minutes_entry=minutes_entry)


def add_attachment(meeting_id: int, uploaded_file, upload_folder: str) -> AdminOperationResult:
    """Persist an uploaded attachment to disk and database."""
    meeting = db.session.get(Meetings, meeting_id, with_for_update=True)
    if meeting is None:
        return AdminOperationResult(statuses=(AdminResultStatus.MEETING_NOT_FOUND,))

    if uploaded_file is None or not uploaded_file.filename:
        return AdminOperationResult(statuses=(AdminResultStatus.NO_FILE_SELECTED,))

    filename = attachment_filename(uploaded_file.filename)
    extensions = {".pptx", ".pdf", ".docx", ".txt", ".png", ".jpg", ".jpeg", ".gif"}
    if Path(filename).suffix.lower() not in extensions:
        return AdminOperationResult(statuses=(AdminResultStatus.INVALID_FILE_TYPE,))

    filepath = Path(upload_folder) / f"meeting-{meeting_id}-{filename}"
    if len(str(filepath)) > Attachments.filepath.type.length or len(filepath.name.encode()) > 255:
        return AdminOperationResult(statuses=(AdminResultStatus.INVALID_FILENAME,))
    if Attachments.query.filter_by(meeting=meeting_id, filename=filename).first() is not None:
        return AdminOperationResult(statuses=(AdminResultStatus.ATTACHMENT_EXISTS,))

    filepath.parent.mkdir(parents=True, exist_ok=True)
    try:
        destination = filepath.open("xb")
    except FileExistsError:
        # A failed cleanup can leave an unreferenced file at the original path.
        filepath = filepath.with_name(f"{uuid4().hex}{filepath.suffix}")
        if len(str(filepath)) > Attachments.filepath.type.length:
            return AdminOperationResult(statuses=(AdminResultStatus.INVALID_FILENAME,))
        destination = filepath.open("xb")

    attachment = Attachments(meeting=meeting_id, filename=filename, filepath=str(filepath))
    try:
        with destination:
            uploaded_file.save(destination)
        db.session.add(attachment)
        db.session.commit()
    except (OSError, SQLAlchemyError):
        db.session.rollback()
        filepath.unlink(missing_ok=True)
        raise
    return AdminOperationResult(statuses=(AdminResultStatus.SUCCESS,), attachment=attachment)


def _remove_unreferenced_file(attachment: Attachments):
    """After commit, remove a file unless another legacy attachment still references it."""
    filepath = attachment_file(attachment, current_app.config["UPLOAD_FOLDER"])
    if filepath is None or Attachments.query.filter_by(filepath=attachment.filepath).first():
        return

    try:
        filepath.unlink(missing_ok=True)
    except OSError:
        current_app.logger.exception("Could not remove deleted attachment %s", filepath)


def remove_attachment(meeting_id: int, attachment_id: int) -> AdminOperationResult:
    """Delete an attachment from storage and the database."""
    meeting = db.session.get(Meetings, meeting_id, with_for_update=True)
    if meeting is None:
        return AdminOperationResult(statuses=(AdminResultStatus.MEETING_NOT_FOUND,))

    attachment = Attachments.query.filter_by(id=attachment_id, meeting=meeting_id).first()
    if attachment is None:
        return AdminOperationResult(statuses=(AdminResultStatus.ATTACHMENT_NOT_FOUND,))

    db.session.delete(attachment)
    db.session.commit()
    _remove_unreferenced_file(attachment)
    return AdminOperationResult(statuses=(AdminResultStatus.SUCCESS,), attachment=attachment)


def delete_meeting(meeting_id: int) -> AdminOperationResult:
    """Delete a meeting and all related records."""
    meeting = db.session.get(Meetings, meeting_id, with_for_update=True)
    if meeting is None:
        return AdminOperationResult(statuses=(AdminResultStatus.MEETING_NOT_FOUND,))

    Attendees.query.filter_by(meeting=meeting_id).delete()
    Minutes.query.filter_by(meeting=meeting_id).delete()
    attachments = Attachments.query.filter_by(meeting=meeting_id).all()
    for attachment in attachments:
        db.session.delete(attachment)
    db.session.delete(meeting)
    db.session.commit()
    for attachment in attachments:
        _remove_unreferenced_file(attachment)
    return AdminOperationResult(statuses=(AdminResultStatus.SUCCESS,), meeting=meeting)


def get_users_list_data(since_date: datetime.datetime | None) -> UsersListViewData:
    """Prepare the data needed by the admin users overview page."""
    attendance = (
        db.session.query(
            Users, db.func.count(Attendees.meeting.distinct()), db.func.max(Meetings.event_start)
        )
        .outerjoin(Attendees, Attendees.username == Users.username)
        .outerjoin(Meetings, Meetings.id == Attendees.meeting)
        .group_by(Users.id)
        .order_by(Users.id)
    )
    all_users = []
    for user, count, last_checkin in attendance:
        user.meetings_attended = count
        user.last_checkin = last_checkin
        all_users.append(user)

    meetings_query = Meetings.query
    if since_date is not None:
        meetings_query = meetings_query.filter(Meetings.event_start >= since_date)

    most_recent_public_meeting = (
        Meetings.query.filter(Meetings.admin_only.is_not(True))
        .filter(Meetings.event_start.is_not(None))
        .order_by(Meetings.event_start.desc())
        .first()
    )
    return UsersListViewData(
        users=all_users,
        total_meetings=meetings_query.count(),
        most_recent_meeting_date=(
            most_recent_public_meeting.event_start if most_recent_public_meeting else None
        ),
        active_user_count=Users.query.filter_by(activated=True).count(),
        since=None,
    )


def reset_password(user_id: int, new_password: str) -> AdminOperationResult:
    """Reset a user's password."""
    user = db.session.get(Users, user_id)
    if user is None:
        return AdminOperationResult(statuses=(AdminResultStatus.USER_NOT_FOUND,))

    user.set_password(new_password)
    db.session.commit()
    return AdminOperationResult(statuses=(AdminResultStatus.SUCCESS,), user=user)


def promote_user(user_id: int) -> AdminOperationResult:
    """Promote a user to admin."""
    user = db.session.get(Users, user_id)
    if user is None:
        return AdminOperationResult(statuses=(AdminResultStatus.USER_NOT_FOUND,))
    if is_admin(user):
        return AdminOperationResult(statuses=(AdminResultStatus.ALREADY_ADMIN,), user=user)

    user.role = "admin"
    db.session.commit()
    return AdminOperationResult(statuses=(AdminResultStatus.SUCCESS,), user=user)


def demote_user(user_id: int, current_user_id: int) -> AdminOperationResult:
    """Demote a user to the regular role."""
    if user_id == current_user_id:
        return AdminOperationResult(statuses=(AdminResultStatus.CANNOT_DEMOTE_SELF,))

    user = db.session.get(Users, user_id)
    if user is None:
        return AdminOperationResult(statuses=(AdminResultStatus.USER_NOT_FOUND,))
    if is_not_admin(user):
        return AdminOperationResult(statuses=(AdminResultStatus.ALREADY_USER,), user=user)

    user.role = "user"
    db.session.commit()
    return AdminOperationResult(statuses=(AdminResultStatus.SUCCESS,), user=user)


def disable_user_mfa(user_id: int) -> AdminOperationResult:
    """Disable MFA and clear recovery codes, including those left by an earlier reset."""
    user = db.session.get(Users, user_id, with_for_update=True, populate_existing=True)
    if user is None:
        return AdminOperationResult(statuses=(AdminResultStatus.USER_NOT_FOUND,))

    status = (
        AdminResultStatus.SUCCESS if user.mfa_active else AdminResultStatus.MFA_ALREADY_DISABLED
    )
    disable_mfa_for_user(user)
    return AdminOperationResult(statuses=(status,), user=user)


def disable_user_account(user_id: int, current_user_id: int) -> AdminOperationResult:
    """Disable another user's account."""
    if user_id == current_user_id:
        return AdminOperationResult(statuses=(AdminResultStatus.CANNOT_DISABLE_SELF,))

    user = db.session.get(Users, user_id)
    if user is None:
        return AdminOperationResult(statuses=(AdminResultStatus.USER_NOT_FOUND,))
    if not user.activated:
        return AdminOperationResult(statuses=(AdminResultStatus.ACCOUNT_ALREADY_DISABLED,), user=user)

    user.activated = False
    db.session.commit()
    return AdminOperationResult(statuses=(AdminResultStatus.SUCCESS,), user=user)


def enable_user_account(user_id: int) -> AdminOperationResult:
    """Enable a user account."""
    user = db.session.get(Users, user_id)
    if user is None:
        return AdminOperationResult(statuses=(AdminResultStatus.USER_NOT_FOUND,))
    if user.activated:
        return AdminOperationResult(statuses=(AdminResultStatus.ACCOUNT_ALREADY_ENABLED,), user=user)

    user.activated = True
    db.session.commit()
    return AdminOperationResult(statuses=(AdminResultStatus.SUCCESS,), user=user)
