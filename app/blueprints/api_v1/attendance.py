#!/usr/bin/env python
# app/blueprints/api_v1/attendance.py

"""
Project Name: ACM-Meeting-Records
Project Author(s): Ethan Lally (github.com/ethanlally)
Last Modified: 11/17/2026

File Purpose: Meeting attendance routes for the versioned API.
"""

from flask import abort, jsonify
from flask_jwt_extended import jwt_required
from flask_openapi3 import Tag

from app import jwt_admin_required
from app.services.admin_service import AdminResultStatus, add_attendee, remove_attendee
from app.services.api_service import get_attendee_dicts, get_visible_meeting
from app.services.main_service import MainResultStatus, check_in_to_meeting
from . import create_api_blueprint
from .auth import get_current_account, is_current_account_admin
from .errors import PROBLEM_MEDIA_TYPE, ProblemDetails
from .schemas import (
    AttendeeCreateRequest,
    AttendeeListResponse,
    AttendeePath,
    AttendeeResponse,
    MeetingCheckInRequest,
    MeetingPath,
)

attendance_bp = create_api_blueprint("attendance", __name__, url_prefix="/meetings")
attendance_tag = Tag(name="Attendance")
attendance_access_responses = {
    401: {
        "description": "A valid access token for an active account is required.",
        "content": {PROBLEM_MEDIA_TYPE: {"schema": ProblemDetails.model_json_schema()}},
    },
    403: {
        "description": "Administrator access is required, or the meeting code is incorrect.",
        "content": {PROBLEM_MEDIA_TYPE: {"schema": ProblemDetails.model_json_schema()}},
    },
    404: {
        "description": "Meeting, account, or attendee not found.",
        "content": {PROBLEM_MEDIA_TYPE: {"schema": ProblemDetails.model_json_schema()}},
    },
}
attendance_create_responses = {
    201: AttendeeResponse,
    **attendance_access_responses,
    409: {
        "description": "The meeting is inactive or the account is already checked in.",
        "content": {PROBLEM_MEDIA_TYPE: {"schema": ProblemDetails.model_json_schema()}},
    },
}


@attendance_bp.get(
    "/<meeting_id>/attendees",
    tags=[attendance_tag],
    security=[{}, {"Bearer": []}],
    responses={
        200: AttendeeListResponse,
        401: attendance_access_responses[401],
        404: attendance_access_responses[404],
    },
)
@jwt_required(optional=True, locations=["headers"])
def api_attendees(path: MeetingPath):
    """List attendees using the same visibility rules as the meeting."""
    if get_visible_meeting(path.meeting_id, is_current_account_admin()) is None:
        abort(404, description="Meeting not found.")
    response = AttendeeListResponse.model_validate(get_attendee_dicts(path.meeting_id))
    return jsonify(response.model_dump(mode="json")), 200, {"Cache-Control": "no-store"}


@attendance_bp.post(
    "/<meeting_id>/check-in",
    tags=[attendance_tag],
    security=[{"Bearer": []}],
    responses=attendance_create_responses,
)
@jwt_required(locations=["headers"])
def api_check_in(path: MeetingPath, body: MeetingCheckInRequest):
    """Record the authenticated account's attendance with a valid join code."""
    user = get_current_account()
    user_is_admin = user.role == "admin"
    if get_visible_meeting(path.meeting_id, user_is_admin) is None:
        abort(404, description="Meeting not found.")
    result = check_in_to_meeting(
        path.meeting_id, user.username, user_is_admin, user.activated, body.code,
    )
    if MainResultStatus.MEETING_NOT_FOUND in result.statuses:
        abort(404, description="Meeting not found.")
    if MainResultStatus.MEETING_INACTIVE in result.statuses:
        abort(409, description="Meeting is not active.")
    if MainResultStatus.ATTENDEE_EXISTS in result.statuses:
        abort(409, description="Account is already checked in.")
    if MainResultStatus.INVALID_MEETING_CODE in result.statuses:
        abort(403, description="Meeting code is incorrect.")
    if MainResultStatus.ADMIN_ONLY_RESTRICTED in result.statuses:
        abort(404, description="Meeting not found.")
    response = AttendeeResponse.model_validate(result.attendee)
    return jsonify(response.model_dump(mode="json")), 201


@attendance_bp.post(
    "/<meeting_id>/attendees",
    tags=[attendance_tag],
    security=[{"Bearer": []}],
    responses=attendance_create_responses,
)
@jwt_admin_required
def api_add_attendee(path: MeetingPath, body: AttendeeCreateRequest):
    """Add an existing account to a meeting's attendance."""
    result = add_attendee(path.meeting_id, body.username)
    if AdminResultStatus.MEETING_NOT_FOUND in result.statuses:
        abort(404, description="Meeting not found.")
    if AdminResultStatus.USER_NOT_FOUND in result.statuses:
        abort(404, description="Account not found.")
    if AdminResultStatus.ATTENDEE_EXISTS in result.statuses:
        abort(409, description="Account is already checked in.")
    response = AttendeeResponse.model_validate(result.attendee)
    return jsonify(response.model_dump(mode="json")), 201


@attendance_bp.delete(
    "/<meeting_id>/attendees/<attendee_id>",
    tags=[attendance_tag],
    security=[{"Bearer": []}],
    responses={204: {"description": "Attendee removed."}, **attendance_access_responses},
)
@jwt_admin_required
def api_remove_attendee(path: AttendeePath):
    """Remove an attendance record belonging to the specified meeting."""
    result = remove_attendee(path.meeting_id, path.attendee_id)
    if AdminResultStatus.MEETING_NOT_FOUND in result.statuses:
        abort(404, description="Meeting not found.")
    if AdminResultStatus.ATTENDEE_NOT_FOUND in result.statuses:
        abort(404, description="Attendee not found.")
    return "", 204
