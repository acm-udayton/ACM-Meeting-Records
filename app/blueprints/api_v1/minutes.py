#!/usr/bin/env python
# app/blueprints/api_v1/minutes.py

"""
Project Name: ACM-Meeting-Records
Project Author(s): Ethan Lally (github.com/ethanlally)
Last Modified: 12/14/2026

File Purpose: Meeting minutes routes for the versioned API.
"""

from flask import abort, jsonify
from flask_jwt_extended import jwt_required
from flask_openapi3 import Tag

from app import jwt_admin_required
from app.services.admin_service import AdminResultStatus, save_minutes
from app.services.api_service import get_minutes_dicts, get_visible_meeting
from . import create_api_blueprint
from .auth import get_current_account, is_current_account_admin
from .errors import problem_response
from .schemas import MeetingPath, MinutesListResponse, MinutesPath, MinutesRequest, MinutesResponse

minutes_bp = create_api_blueprint("minutes", __name__, url_prefix="/meetings")
minutes_tag = Tag(name="Minutes")
read_errors = {
    401: problem_response("A valid access token for an active account is required when supplied."),
    404: problem_response("Meeting not found."),
}
write_errors = {
    401: problem_response("A valid access token for an active account is required."),
    403: problem_response("Administrator access is required."),
    404: read_errors[404],
}


@minutes_bp.get(
    "/<meeting_id>/minutes",
    tags=[minutes_tag], security=[{}, {"Bearer": []}],
    responses={200: MinutesListResponse, **read_errors},
)
@jwt_required(optional=True, locations=["headers"])
def api_minutes(path: MeetingPath):
    """List minutes for a visible meeting."""
    if get_visible_meeting(path.meeting_id, is_current_account_admin()) is None:
        abort(404, description="Meeting not found.")
    response = MinutesListResponse.model_validate(get_minutes_dicts(path.meeting_id))
    return jsonify(response.model_dump(mode="json"))


def _save_minutes(meeting_id: int, notes: str, minutes_id: int | None = None):
    """Save the entry with the current administrator as its editor."""
    result = save_minutes(meeting_id, notes, get_current_account().username, minutes_id)
    if AdminResultStatus.MEETING_NOT_FOUND in result.statuses:
        abort(404, description="Meeting not found.")
    if AdminResultStatus.MINUTES_ENTRY_NOT_FOUND in result.statuses:
        abort(404, description="Minutes entry not found.")
    if AdminResultStatus.MINUTES_EDITORS_FULL in result.statuses:
        abort(409, description="The minutes editor list is full. Please start a new entry.")
    response = MinutesResponse.model_validate(result.minutes_entry)
    return jsonify(response.model_dump(mode="json")), 201 if minutes_id is None else 200


@minutes_bp.post(
    "/<meeting_id>/minutes",
    tags=[minutes_tag], security=[{"Bearer": []}], responses={201: MinutesResponse, **write_errors},
)
@jwt_admin_required
def api_create_minutes(path: MeetingPath, body: MinutesRequest):
    """Create a minutes entry for the meeting."""
    return _save_minutes(path.meeting_id, body.notes)


@minutes_bp.put(
    "/<meeting_id>/minutes/<minutes_id>",
    tags=[minutes_tag], security=[{"Bearer": []}],
    responses={
        **write_errors, 200: MinutesResponse,
        404: problem_response("Meeting or minutes entry not found."),
        409: problem_response("The minutes editor list is full."),
    },
)
@jwt_admin_required
def api_update_minutes(path: MinutesPath, body: MinutesRequest):
    """Replace the notes in an existing minutes entry."""
    return _save_minutes(path.meeting_id, body.notes, path.minutes_id)
