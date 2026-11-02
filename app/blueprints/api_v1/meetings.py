#!/usr/bin/env python
# app/blueprints/api_v1/meetings.py

"""
Project Name: ACM-Meeting-Records
Project Author(s): Ethan Lally (github.com/ethanlally)
Last Modified: 11/2/2026

File Purpose: Meeting routes for the versioned API.
"""

# Third-party imports.
from flask import abort, jsonify
from flask_openapi3 import Tag

# Local application imports.
from app.services.api_service import get_public_meeting, get_public_meetings
from . import create_api_blueprint
from .errors import PROBLEM_MEDIA_TYPE, ProblemDetails
from .schemas import MeetingListResponse, MeetingPath, MeetingResponse

meetings_bp = create_api_blueprint("meetings", __name__, url_prefix="/meetings")
meeting_tag = Tag(name="Meetings")


@meetings_bp.get("", tags=[meeting_tag], responses={200: MeetingListResponse})
def api_meetings():
    """Get the public meeting list."""
    meetings = get_public_meetings()
    response = MeetingListResponse.model_validate(meetings)
    return jsonify(response.model_dump(mode="json")), 200


@meetings_bp.get(
    "/<meeting_id>",
    tags=[meeting_tag],
    responses={
        200: MeetingResponse,
        404: {
            "description": "Meeting not found.",
            "content": {PROBLEM_MEDIA_TYPE: {"schema": ProblemDetails.model_json_schema()}},
        },
    },
)
def api_meeting(path: MeetingPath):
    """Get a public meeting by ID."""
    meeting = get_public_meeting(path.meeting_id)
    if meeting is None:
        abort(404, description="Meeting not found.")
    response = MeetingResponse.model_validate(meeting)
    return jsonify(response.model_dump(mode="json")), 200
