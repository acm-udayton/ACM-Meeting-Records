#!/usr/bin/env python
# app/blueprints/api_v1/polls.py

"""
Project Name: ACM-Meeting-Records
Project Author(s): Ethan Lally (github.com/ethanlally)
Last Modified: 12/13/2026

File Purpose: Poll management, ballot and result routes for the versioned API.
"""

from operator import attrgetter

from flask import abort, jsonify
from flask_jwt_extended import jwt_required
from flask_openapi3 import Tag

from app import jwt_admin_required
from app.models import Poll
from app.services.polls_service import (
    PollResultStatus, create_poll, delete_poll, get_poll_answers, get_poll_results,
    get_visible_poll, get_visible_polls, update_poll_answers,
)
from . import create_api_blueprint
from .auth import get_current_account, is_current_account_admin
from .errors import problem_response
from .poll_schemas import (
    PollAnswersResponse, PollAnswersUpdateRequest, PollCreateRequest, PollListResponse,
    PollPath, PollResponse, PollResultsResponse,
)

polls_bp = create_api_blueprint(
    "polls_v1", __name__, url_prefix="/polls",
    abp_tags=[Tag(name="Polls")], abp_security=[{"Bearer": []}],
    abp_responses={
        401: problem_response("A valid access token for an active account is required."),
    },
)
poll_missing = problem_response("Poll not found.")
admin_required = problem_response("Administrator access is required.")


@polls_bp.after_request
def prevent_poll_response_caching(response):
    """Poll results and saved answers depend on the authenticated account."""
    response.cache_control.no_store = True
    return response


def _visible_poll(poll_id: int, is_admin: bool) -> Poll:
    """Resolve a poll applying the same visibility rule to each read."""
    poll = get_visible_poll(poll_id, is_admin)
    if poll is None:
        abort(404, description="Poll not found.")
    return poll


def _ballot_response(poll: Poll):
    """Render questions and options in creation order even after their votes change."""
    ballot = PollResponse.model_validate(poll)
    ballot.questions.sort(key=attrgetter("id"))
    for question in ballot.questions:
        question.options.sort(key=attrgetter("id"))
    return jsonify(ballot.model_dump(mode="json"))


@polls_bp.get("", responses={200: PollListResponse})
@jwt_required(locations=["headers"])
def api_list_polls():
    """List open polls. Administrators can also see expired polls."""
    response = PollListResponse.model_validate(get_visible_polls(is_current_account_admin()))
    return jsonify(response.model_dump(mode="json"))


@polls_bp.get("/<poll_id>", responses={200: PollResponse, 404: poll_missing})
@jwt_required(locations=["headers"])
def api_get_poll(path: PollPath):
    """Get the ballot, including question settings and selectable options."""
    return _ballot_response(_visible_poll(path.poll_id, is_current_account_admin()))


@polls_bp.get("/<poll_id>/results", responses={200: PollResultsResponse, 404: poll_missing})
@jwt_required(locations=["headers"])
def api_poll_results(path: PollPath):
    """Get choice totals. Administrators can also read private totals and free-text responses."""
    is_admin = is_current_account_admin()
    poll = _visible_poll(path.poll_id, is_admin)
    response = PollResultsResponse.model_validate(get_poll_results(poll, is_admin))
    return jsonify(response.model_dump(mode="json"))


@polls_bp.get("/<poll_id>/responses/me", responses={200: PollAnswersResponse, 404: poll_missing})
@jwt_required(locations=["headers"])
def api_get_poll_answers(path: PollPath):
    """Get the signed-in user's saved choices and free-text answers for this poll."""
    user = get_current_account()
    poll = _visible_poll(path.poll_id, user.role == "admin")
    response = PollAnswersResponse.model_validate(get_poll_answers(poll, user.id))
    return jsonify(response.model_dump(mode="json"))


@polls_bp.patch("/<poll_id>/responses/me", responses={
    200: PollAnswersResponse, 404: poll_missing,
    409: problem_response("The poll has expired or a saved answer cannot be changed."),
    422: problem_response("Invalid answers for this poll."),
})
@jwt_required(locations=["headers"])
def api_update_poll_answers(path: PollPath, body: PollAnswersUpdateRequest):
    """Save the supplied answers together and return all of the user's saved answers."""
    user = get_current_account()
    result = update_poll_answers(path.poll_id, user.id, body.model_dump()["answers"])
    status = result.statuses[0]
    if status == PollResultStatus.POLL_EXPIRED and user.role == "admin":
        abort(409, description="The poll has expired.")
    if status in (PollResultStatus.POLL_NOT_FOUND, PollResultStatus.POLL_EXPIRED):
        abort(404, description="Poll not found.")
    if status == PollResultStatus.INVALID_ANSWER:
        abort(422, description="Invalid answers for this poll.")
    if status == PollResultStatus.IMMUTABLE_ANSWER:
        abort(409, description="A saved answer cannot be changed.")

    response = PollAnswersResponse.model_validate(get_poll_answers(result.poll, user.id))
    return jsonify(response.model_dump(mode="json"))


@polls_bp.post("", responses={
    201: PollResponse, 403: admin_required,
    422: problem_response("Invalid poll definition or expiration."),
})
@jwt_admin_required
def api_create_poll(body: PollCreateRequest):
    """Create a poll, its questions and their choices in one request."""
    expires = body.poll_expires.replace(tzinfo=None) if body.poll_expires else None
    questions = [question.model_dump() for question in body.questions]
    result = create_poll(body.title, expires, questions)
    if PollResultStatus.INVALID_POLL_EXPIRATION in result.statuses:
        abort(422, description="Poll expiration must be in the future.")
    return _ballot_response(result.poll), 201


@polls_bp.delete("/<poll_id>", responses={
    204: {"description": "Poll deleted."}, 403: admin_required, 404: poll_missing,
})
@jwt_admin_required
def api_delete_poll(path: PollPath):
    """Delete a poll together with its questions and responses."""
    result = delete_poll(path.poll_id)
    if PollResultStatus.POLL_NOT_FOUND in result.statuses:
        abort(404, description="Poll not found.")
    return "", 204
