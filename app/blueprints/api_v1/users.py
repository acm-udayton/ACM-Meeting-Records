#!/usr/bin/env python
# app/blueprints/api_v1/users.py

"""
Project Name: ACM-Meeting-Records
Project Author(s): Ethan Lally (github.com/ethanlally)
Last Modified: 12/14/2026

File Purpose: User administration routes for the versioned API.
"""

from datetime import datetime, time

from flask import abort, jsonify
from flask_jwt_extended import get_jwt_identity
from flask_openapi3 import Tag

from app import jwt_admin_required
from app.services.admin_service import (
    AdminOperationResult, AdminResultStatus, demote_user, disable_user_account, disable_user_mfa,
    enable_user_account, get_users_list_data, promote_user, reset_password,
)
from . import create_api_blueprint
from .errors import problem_response
from .schemas import (
    AccountResponse, PasswordRequest, UserActivationRequest, UserListQuery, UserListResponse,
    UserPath, UserRoleRequest,
)

users_bp = create_api_blueprint(
    "users", __name__, url_prefix="/users",
    abp_tags=[Tag(name="User Administration")], abp_security=[{"Bearer": []}],
    abp_responses={
        401: problem_response("A valid access token for an active account is required."),
        403: problem_response("Administrator access is required."),
    },
)
user_missing = problem_response("User not found.")


def _check_user_result(result: AdminOperationResult):
    """Translate admin service failures into versioned API responses."""
    if AdminResultStatus.USER_NOT_FOUND in result.statuses:
        abort(404, description="User not found.")
    if AdminResultStatus.CANNOT_DEMOTE_SELF in result.statuses:
        abort(409, description="You cannot demote your own account.")
    if AdminResultStatus.CANNOT_DISABLE_SELF in result.statuses:
        abort(409, description="You cannot disable your own account.")


@users_bp.get("", responses={200: UserListResponse})
@jwt_admin_required
def api_list_users(query: UserListQuery):
    """List registered users with all-time attendance and dashboard statistics."""
    since = datetime.combine(query.since, time.min) if query.since is not None else None
    response = UserListResponse.model_validate(get_users_list_data(since))
    return jsonify(response.model_dump(mode="json"))


@users_bp.put("/<user_id>/role", responses={
    200: AccountResponse, 404: user_missing, 409: problem_response("You cannot demote yourself."),
})
@jwt_admin_required
def api_set_user_role(path: UserPath, body: UserRoleRequest):
    """Set the user's role to admin or user."""
    if body.role == "admin":
        result = promote_user(path.user_id)
    else:
        result = demote_user(path.user_id, int(get_jwt_identity()))
    _check_user_result(result)
    return jsonify(AccountResponse.model_validate(result.user).model_dump())


@users_bp.put("/<user_id>/activation", responses={
    200: AccountResponse, 404: user_missing, 409: problem_response("You cannot disable yourself."),
})
@jwt_admin_required
def api_set_user_activation(path: UserPath, body: UserActivationRequest):
    """Enable or disable sign-in for the target account."""
    if body.activated:
        result = enable_user_account(path.user_id)
    else:
        result = disable_user_account(path.user_id, int(get_jwt_identity()))
    _check_user_result(result)
    return jsonify(AccountResponse.model_validate(result.user).model_dump())


@users_bp.put("/<user_id>/password", responses={
    204: {"description": "Password reset."}, 404: user_missing,
})
@jwt_admin_required
def api_reset_user_password(path: UserPath, body: PasswordRequest):
    """Replace the target user's password."""
    _check_user_result(reset_password(path.user_id, body.password))
    return "", 204


@users_bp.delete("/<user_id>/mfa", responses={
    204: {"description": "MFA disabled and recovery codes cleared."}, 404: user_missing,
})
@jwt_admin_required
def api_reset_user_mfa(path: UserPath):
    """Disable the user's MFA methods and invalidate their recovery codes."""
    _check_user_result(disable_user_mfa(path.user_id))
    return "", 204
