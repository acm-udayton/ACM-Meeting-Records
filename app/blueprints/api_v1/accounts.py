#!/usr/bin/env python
# app/blueprints/api_v1/accounts.py

"""
Project Name: ACM-Meeting-Records
Project Author(s): Ethan Lally (github.com/ethanlally)
Last Modified: 11/9/2026

File Purpose: Account routes for the versioned API.
"""

# Third-party imports.
from flask import abort, jsonify, request
from flask_jwt_extended import get_jwt_identity, jwt_required
from flask_jwt_extended.exceptions import NoAuthorizationError
from flask_openapi3 import Tag

# Local application imports.
from app.extensions import db
from app.models import Users
from app.services.auth_service import (
    AuthResultStatus,
    change_password,
    get_account_view_data,
    register_user,
    update_account,
    verify_recaptcha,
)
from . import create_api_blueprint
from .errors import PROBLEM_MEDIA_TYPE, ProblemDetails
from .schemas import (
    AccountProfileResponse,
    AccountRegistrationRequest,
    AccountResponse,
    AccountUpdateRequest,
    PasswordChangeRequest,
)

accounts_bp = create_api_blueprint("accounts", __name__, url_prefix="/accounts")
account_tag = Tag(name="Accounts")
account_auth_response = {
    "description": "A valid access token for an active account is required.",
    "content": {PROBLEM_MEDIA_TYPE: {"schema": ProblemDetails.model_json_schema()}},
}


@accounts_bp.post(
    "",
    tags=[account_tag],
    responses={
        201: AccountResponse,
        409: {
            "description": "Username already registered.",
            "content": {PROBLEM_MEDIA_TYPE: {"schema": ProblemDetails.model_json_schema()}},
        },
        503: {
            "description": "CAPTCHA verification is unavailable.",
            "content": {PROBLEM_MEDIA_TYPE: {"schema": ProblemDetails.model_json_schema()}},
        },
    },
)
def api_register_account(body: AccountRegistrationRequest):
    """Register a user account pending administrator approval."""
    try:
        captcha_valid = verify_recaptcha(body.recaptcha_token, request.remote_addr)
    except ConnectionError:
        abort(503, description="CAPTCHA verification is unavailable.")
    if not captcha_valid:
        abort(422, description="CAPTCHA verification failed.")

    result = register_user(body.username, body.password, request.remote_addr)
    if AuthResultStatus.DUPLICATE_USERNAME in result.statuses:
        abort(409, description="Username already registered.")
    response = AccountResponse.model_validate(result.user)
    return jsonify(response.model_dump(mode="json")), 201


def _current_account() -> Users:
    """Resolve the verified JWT identity against the current account state."""
    try:
        user_id = int(get_jwt_identity())
    except (TypeError, ValueError) as error:
        raise NoAuthorizationError("Invalid account identity.") from error
    user = db.session.get(Users, user_id)
    if user is None or not user.activated:
        raise NoAuthorizationError("Account is unavailable.")
    return user


def _profile_response(user: Users):
    """Serialize the shared account view data."""
    details = get_account_view_data(user.id)
    response = AccountProfileResponse(
        **AccountResponse.model_validate(user).model_dump(),
        start_semester=details.start_semester,
        grad_semester=details.grad_semester,
        mfa_active=bool(user.mfa_active),
        totp_active=bool(user.totp_active),
        recovery_codes_remaining=details.num_codes,
    )
    return jsonify(response.model_dump(mode="json"))


@accounts_bp.get(
    "/me",
    tags=[account_tag],
    security=[{"Bearer": []}],
    responses={200: AccountProfileResponse, 401: account_auth_response},
)
@jwt_required(locations=["headers"])
def api_get_account():
    """Return the authenticated account's profile and MFA status."""
    return _profile_response(_current_account())


@accounts_bp.patch(
    "/me",
    tags=[account_tag],
    security=[{"Bearer": []}],
    responses={200: AccountProfileResponse, 401: account_auth_response},
)
@jwt_required(locations=["headers"])
def api_update_account(body: AccountUpdateRequest):
    """Update supplied semester fields, preserving any omitted fields."""
    user = _current_account()
    changes = {key: value or None for key, value in body.model_dump(exclude_unset=True).items()}
    result = update_account(
        user.id,
        changes.get("start_semester", user.joined),
        changes.get("grad_semester", user.graduated),
        None,
        user.username,
        request.remote_addr,
    )
    return _profile_response(result.user)


@accounts_bp.put(
    "/me/password",
    tags=[account_tag],
    security=[{"Bearer": []}],
    responses={
        204: {"description": "Password changed."},
        401: account_auth_response,
        403: {
            "description": "Current password is incorrect.",
            "content": {PROBLEM_MEDIA_TYPE: {"schema": ProblemDetails.model_json_schema()}},
        },
    },
)
@jwt_required(locations=["headers"])
def api_change_password(body: PasswordChangeRequest):
    """Change the authenticated account's password after verifying the current one."""
    result = change_password(_current_account(), body.current_password, body.password)
    if AuthResultStatus.INVALID_PASSWORD in result.statuses:
        abort(403, description="Current password is incorrect.")
    return "", 204
