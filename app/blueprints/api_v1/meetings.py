#!/usr/bin/env python
# app/blueprints/api_v1/meetings.py

"""
Project Name: ACM-Meeting-Records
Project Author(s): Ethan Lally (github.com/ethanlally)
Last Modified: 11/17/2026

File Purpose: Meeting routes for the versioned API.
"""

# Third-party imports.
from flask import abort, jsonify
from flask_jwt_extended import get_jwt, jwt_required
from flask_openapi3 import Tag

# Local application imports.
from app import jwt_admin_required
from app.services.admin_service import (
    AdminOperationResult,
    AdminResultStatus,
    create_meeting,
    delete_meeting,
    end_meeting,
    reset_meeting_code,
    start_meeting,
    update_meeting_times,
)
from app.services.api_service import get_meeting, get_visible_meeting, get_visible_meetings
from . import create_api_blueprint
from .auth import is_current_account_admin
from .errors import PROBLEM_MEDIA_TYPE, ProblemDetails
from .schemas import (
    MeetingCreateRequest,
    MeetingListResponse,
    MeetingPath,
    MeetingResponse,
    MeetingTimesUpdateRequest,
    MeetingUpdateResponse,
)

meetings_bp = create_api_blueprint("meetings", __name__, url_prefix="/meetings")
meeting_tag = Tag(name="Meetings")
meeting_admin_responses = {
    401: {
        "description": "A valid access token for an active account is required.",
        "content": {PROBLEM_MEDIA_TYPE: {"schema": ProblemDetails.model_json_schema()}},
    },
    403: {
        "description": "Administrator access is required.",
        "content": {PROBLEM_MEDIA_TYPE: {"schema": ProblemDetails.model_json_schema()}},
    },
}

meeting_operation_responses = {
    200: MeetingUpdateResponse,
    **meeting_admin_responses,
    404: {
        "description": "Meeting not found.",
        "content": {PROBLEM_MEDIA_TYPE: {"schema": ProblemDetails.model_json_schema()}},
    },
    409: {
        "description": "The meeting's current state or start time prevents this operation.",
        "content": {PROBLEM_MEDIA_TYPE: {"schema": ProblemDetails.model_json_schema()}},
    },
}


def _meeting_update_response(result: AdminOperationResult):
    """Translate meeting update outcomes and return any newly generated join code."""
    if AdminResultStatus.MEETING_NOT_FOUND in result.statuses:
        abort(404, description="Meeting not found.")
    if AdminResultStatus.INVALID_MEETING_DATA in result.statuses:
        abort(422, description="Meeting times cannot be in the future or end before they start.")
    if AdminResultStatus.MEETING_STATE_INVALID in result.statuses:
        abort(409, description="The meeting's current state does not allow this operation.")
    if AdminResultStatus.MEETING_STARTED_FUTURE in result.statuses:
        abort(409, description="A meeting cannot end before its start time.")

    response = MeetingUpdateResponse(
        **MeetingResponse.model_validate(result.meeting).model_dump(),
        meeting_code=result.meeting_code,
    )
    http_response = jsonify(response.model_dump(mode="json"))
    http_response.headers["Cache-Control"] = "no-store"
    return http_response, 200


@meetings_bp.get(
    "",
    tags=[meeting_tag],
    security=[{}, {"Bearer": []}],
    responses={200: MeetingListResponse, 401: meeting_admin_responses[401]},
)
@jwt_required(optional=True, locations=["headers"])
def api_meetings():
    """Get public meetings, including private meetings for authenticated administrators."""
    meetings = get_visible_meetings(is_current_account_admin())
    response = MeetingListResponse.model_validate(meetings)
    return jsonify(response.model_dump(mode="json")), 200, {"Cache-Control": "no-store"}


@meetings_bp.get(
    "/<meeting_id>",
    tags=[meeting_tag],
    security=[{}, {"Bearer": []}],
    responses={
        200: MeetingResponse,
        401: meeting_admin_responses[401],
        404: {
            "description": "Meeting not found.",
            "content": {PROBLEM_MEDIA_TYPE: {"schema": ProblemDetails.model_json_schema()}},
        },
    },
)
@jwt_required(optional=True, locations=["headers"])
def api_meeting(path: MeetingPath):
    """Get a visible meeting by ID; private meetings require an administrator token."""
    meeting = get_visible_meeting(path.meeting_id, is_current_account_admin())
    if meeting is None:
        abort(404, description="Meeting not found.")
    response = MeetingResponse.model_validate(meeting)
    return jsonify(response.model_dump(mode="json")), 200, {"Cache-Control": "no-store"}


@meetings_bp.post(
    "",
    tags=[meeting_tag],
    security=[{"Bearer": []}],
    responses={201: MeetingResponse, **meeting_admin_responses},
)
@jwt_admin_required
def api_create_meeting(body: MeetingCreateRequest):
    """Create a meeting in the not-started state."""
    result = create_meeting(
        body.title, body.description, body.admin_only, get_jwt()["username"],
    )
    if AdminResultStatus.INVALID_MEETING_DATA in result.statuses:
        abort(422, description="Title and description must not be blank.")
    response = MeetingResponse.model_validate(result.meeting)
    return jsonify(response.model_dump(mode="json")), 201


@meetings_bp.patch(
    "/<meeting_id>",
    tags=[meeting_tag],
    security=[{"Bearer": []}],
    responses={
        200: MeetingUpdateResponse,
        **meeting_admin_responses,
        404: {
            "description": "Meeting not found.",
            "content": {PROBLEM_MEDIA_TYPE: {"schema": ProblemDetails.model_json_schema()}},
        },
    },
)
@jwt_admin_required
def api_update_meeting_times(path: MeetingPath, body: MeetingTimesUpdateRequest):
    """Correct meeting times and return a new join code if the meeting is reopened."""
    meeting = get_meeting(path.meeting_id)
    if meeting is None:
        abort(404, description="Meeting not found.")

    changes = body.model_dump(exclude_unset=True)
    event_start = changes.get("event_start", meeting.event_start)
    event_end = changes.get("event_end", meeting.event_end)
    if event_start is None and "event_start" not in changes and event_end is not None:
        abort(422, description="An end time requires a start time.")
    result = update_meeting_times(path.meeting_id, event_start, event_end)
    return _meeting_update_response(result)


@meetings_bp.post(
    "/<meeting_id>/start",
    tags=[meeting_tag],
    security=[{"Bearer": []}],
    responses=meeting_operation_responses,
)
@jwt_admin_required
def api_start_meeting(path: MeetingPath):
    """Start a meeting, record the administrator's attendance, and return its join code."""
    result = start_meeting(path.meeting_id, get_jwt()["username"])
    return _meeting_update_response(result)


@meetings_bp.post(
    "/<meeting_id>/end",
    tags=[meeting_tag],
    security=[{"Bearer": []}],
    responses=meeting_operation_responses,
)
@jwt_admin_required
def api_end_meeting(path: MeetingPath):
    """End an active meeting."""
    return _meeting_update_response(end_meeting(path.meeting_id))


@meetings_bp.post(
    "/<meeting_id>/code",
    tags=[meeting_tag],
    security=[{"Bearer": []}],
    responses=meeting_operation_responses,
)
@jwt_admin_required
def api_reset_meeting_code(path: MeetingPath):
    """Generate and return a replacement join code for an active meeting."""
    return _meeting_update_response(reset_meeting_code(path.meeting_id))


@meetings_bp.delete(
    "/<meeting_id>",
    tags=[meeting_tag],
    security=[{"Bearer": []}],
    responses={
        204: {"description": "Meeting deleted."},
        **meeting_admin_responses,
        404: {
            "description": "Meeting not found.",
            "content": {PROBLEM_MEDIA_TYPE: {"schema": ProblemDetails.model_json_schema()}},
        },
    },
)
@jwt_admin_required
def api_delete_meeting(path: MeetingPath):
    """Delete a meeting and its attendance, minutes, and attachments."""
    result = delete_meeting(path.meeting_id)
    if AdminResultStatus.MEETING_NOT_FOUND in result.statuses:
        abort(404, description="Meeting not found.")
    return "", 204
