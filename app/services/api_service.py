#!/usr/bin/env python
# app/services/api_service.py

"""
Project Name: ACM-Meeting-Records
Project Author(s): Joseph Lefkovitz (github.com/lefkovitz)
Last Modified: 12/14/2026

File Purpose: API service for the project.
"""

import re
from pathlib import Path

# Local application imports.
from app.extensions import db
from app.models import Attachments, Attendees, Meetings, Minutes


def get_attendee_dicts(meeting_id: int) -> list[dict]:
    """Return attendee data for a meeting as dictionaries."""
    attendees = Attendees.query.filter_by(meeting=meeting_id).order_by(Attendees.id).all()
    return [attendee.to_dict() for attendee in attendees]


def get_minutes_dicts(meeting_id: int) -> list[dict]:
    """Return minutes data for a meeting as dictionaries."""
    minutes = Minutes.query.filter_by(meeting=meeting_id).order_by(Minutes.id).all()
    return [minute.to_dict() for minute in minutes]


def get_meeting_state_title(meeting_id: int) -> str | None:
    """Return the display title for a meeting state, if the meeting exists."""
    meeting = db.session.get(Meetings, meeting_id)
    if meeting is None:
        return None
    return meeting.state.title()


def get_attachment_dicts(meeting_id: int) -> list[dict]:
    """Return attachment data for a meeting as dictionaries."""
    attachments = Attachments.query.filter_by(meeting=meeting_id).order_by(Attachments.id).all()
    return [attachment.to_dict() for attachment in attachments]


def get_attachment(meeting_id: int, attachment_id: int) -> Attachments | None:
    """Return an attachment belonging to the given meeting."""
    return Attachments.query.filter_by(meeting=meeting_id, id=attachment_id).first()


def attachment_filename(filename: str) -> str:
    """Keep Unicode letters and the extension without retaining directories or punctuation."""
    name = Path(filename.replace("\\", "/")).name
    return re.sub(r"[^\w.-]+", "_", name).strip("._")


def attachment_file(attachment: Attachments, upload_folder: str) -> Path | None:
    """Resolve a stored attachment to a regular file in the configured upload directory."""
    filepath = Path(attachment.filepath)
    root = Path(upload_folder).resolve()
    if filepath.parent.resolve() != root or filepath.is_symlink() or not filepath.is_file():
        return None
    return root / filepath.name


def get_visible_meetings(user_is_admin: bool = False) -> list[Meetings]:
    """Return visible meetings in descending ID order."""
    query = Meetings.query
    if not user_is_admin:
        query = query.filter(Meetings.admin_only.is_not(True))
    return query.order_by(Meetings.id.desc()).all()


def get_visible_meeting(meeting_id: int, user_is_admin: bool = False) -> Meetings | None:
    """Return a visible meeting, treating hidden meetings as missing."""
    query = Meetings.query.filter(Meetings.id == meeting_id)
    if not user_is_admin:
        query = query.filter(Meetings.admin_only.is_not(True))
    return query.first()
