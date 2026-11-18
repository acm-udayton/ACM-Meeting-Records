#!/usr/bin/env python
# app/blueprints/api_v1/attachments.py

"""
Project Name: ACM-Meeting-Records
Project Author(s): Ethan Lally (github.com/ethanlally)
Last Modified: 11/18/2026

File Purpose: Meeting attachment routes for the versioned API.
"""

from flask import abort, current_app, jsonify, send_file
from flask_jwt_extended import jwt_required
from flask_openapi3 import Tag
from werkzeug.utils import secure_filename

from app import jwt_admin_required
from app.services.admin_service import AdminResultStatus, add_attachment, remove_attachment
from app.services.api_service import (
    attachment_file, get_attachment, get_attachment_dicts, get_visible_meeting,
)
from . import create_api_blueprint
from .auth import is_current_account_admin
from .errors import problem_response
from .schemas import (
    AttachmentListResponse, AttachmentPath, AttachmentResponse, AttachmentUploadRequest, MeetingPath,
)

attachments_bp = create_api_blueprint("attachments", __name__, url_prefix="/meetings")
attachment_tag = Tag(name="Attachments")
auth_error = problem_response("A valid access token for an active account is required.")
admin_error = problem_response("Administrator access is required.")
meeting_missing = problem_response("Meeting not found.")
attachment_missing = problem_response("Meeting or attachment not found.")


@attachments_bp.get(
    "/<meeting_id>/attachments",
    tags=[attachment_tag], security=[{}, {"Bearer": []}],
    responses={200: AttachmentListResponse, 401: auth_error, 404: meeting_missing},
)
@jwt_required(optional=True, locations=["headers"])
def api_attachments(path: MeetingPath):
    """List attachments for a visible meeting."""
    if get_visible_meeting(path.meeting_id, is_current_account_admin()) is None:
        abort(404, description="Meeting not found.")
    response = AttachmentListResponse.model_validate(get_attachment_dicts(path.meeting_id))
    return jsonify(response.model_dump(mode="json")), 200, {"Cache-Control": "no-store"}


@attachments_bp.post(
    "/<meeting_id>/attachments",
    tags=[attachment_tag], security=[{"Bearer": []}],
    responses={
        201: AttachmentResponse, 401: auth_error, 403: admin_error, 404: meeting_missing,
        409: problem_response("An attachment with that filename already exists."),
        422: problem_response("A supported file with a valid filename is required."),
    },
)
@jwt_admin_required
def api_upload_attachment(path: MeetingPath, form: AttachmentUploadRequest):
    """Upload a meeting attachment using a multipart file field."""
    result = add_attachment(path.meeting_id, form.file, current_app.config["UPLOAD_FOLDER"])
    status = result.statuses[0]
    if status == AdminResultStatus.MEETING_NOT_FOUND:
        abort(404, description="Meeting not found.")
    if status == AdminResultStatus.ATTACHMENT_EXISTS:
        abort(409, description="An attachment with that filename already exists.")
    if status == AdminResultStatus.NO_FILE_SELECTED:
        abort(422, description="Select a file to upload.")
    if status == AdminResultStatus.INVALID_FILENAME:
        abort(422, description="File name is too long.")
    if status == AdminResultStatus.INVALID_FILE_TYPE:
        abort(422, description="File type is not allowed.")
    response = AttachmentResponse.model_validate(result.attachment)
    return jsonify(response.model_dump(mode="json")), 201


@attachments_bp.get(
    "/<meeting_id>/attachments/<attachment_id>/download",
    tags=[attachment_tag], security=[{}, {"Bearer": []}],
    responses={
        200: {"description": "Attachment file.", "content": {
            "application/octet-stream": {"schema": {"type": "string", "format": "binary"}},
        }},
        401: auth_error, 404: attachment_missing,
    },
)
@jwt_required(optional=True, locations=["headers"])
def api_download_attachment(path: AttachmentPath):
    """Download a file belonging to a visible meeting."""
    if get_visible_meeting(path.meeting_id, is_current_account_admin()) is None:
        abort(404, description="Meeting not found.")
    attachment = get_attachment(path.meeting_id, path.attachment_id)
    if attachment is None:
        abort(404, description="Attachment not found.")
    filepath = attachment_file(attachment, current_app.config["UPLOAD_FOLDER"])
    if filepath is None:
        abort(404, description="Attachment not found.")
    try:
        response = send_file(filepath, as_attachment=True, mimetype="application/octet-stream",
                             download_name=secure_filename(attachment.filename) or "attachment")
    except FileNotFoundError:
        abort(404, description="Attachment not found.")
    response.headers["Cache-Control"] = "no-store"
    return response


@attachments_bp.delete(
    "/<meeting_id>/attachments/<attachment_id>",
    tags=[attachment_tag], security=[{"Bearer": []}],
    responses={204: {"description": "Attachment removed."},
               401: auth_error, 403: admin_error, 404: attachment_missing},
)
@jwt_admin_required
def api_remove_attachment(path: AttachmentPath):
    """Remove the specified attachment from its meeting."""
    result = remove_attachment(path.meeting_id, path.attachment_id)
    if AdminResultStatus.MEETING_NOT_FOUND in result.statuses:
        abort(404, description="Meeting not found.")
    if AdminResultStatus.ATTACHMENT_NOT_FOUND in result.statuses:
        abort(404, description="Attachment not found.")
    return "", 204
