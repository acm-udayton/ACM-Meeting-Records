#!/usr/bin/env python
# app/blueprints/api_v1/mfa.py

"""
Project Name: ACM-Meeting-Records
Project Author(s): Ethan Lally (github.com/ethanlally)
Last Modified: 11/23/2026

File Purpose: Manage MFA methods for the authenticated API account.
"""

from flask import abort, jsonify
from flask_jwt_extended import jwt_required
from flask_openapi3 import Tag

from app.services.mfa_service import (
    MfaResultStatus,
    begin_api_totp_setup,
    confirm_api_totp_setup,
    disable_mfa_for_user,
    disable_totp_for_user,
    reset_recovery_codes_for_user,
)
from . import create_api_blueprint
from .auth import get_current_account
from .errors import problem_response
from .schemas import RecoveryCodesResponse, TotpConfirmationRequest, TotpSetupResponse

mfa_bp = create_api_blueprint(
    "account_mfa", __name__, url_prefix="/accounts/me/mfa",
    abp_tags=[Tag(name="Account MFA")], abp_security=[{"Bearer": []}],
    abp_responses={
        401: problem_response("A valid access token for an active account is required."),
    },
)
totp_enabled = problem_response("TOTP is already enabled.")


@mfa_bp.after_request
def prevent_mfa_response_caching(response):
    """Keep enrollment details and recovery codes out of caches."""
    response.cache_control.no_store = True
    return response


@mfa_bp.post("/totp/setup", responses={200: TotpSetupResponse, 409: totp_enabled})
@jwt_required(locations=["headers"])
def api_begin_totp_setup():
    """Start TOTP enrollment with a five-minute setup token."""
    result, token, uri = begin_api_totp_setup(get_current_account())
    if MfaResultStatus.TOTP_ALREADY_ENABLED in result.statuses:
        abort(409, description="TOTP is already enabled.")
    response = TotpSetupResponse(setup_token=token, provisioning_uri=uri)
    return jsonify(response.model_dump())


@mfa_bp.put("/totp", responses={
    200: RecoveryCodesResponse, 409: totp_enabled,
    422: problem_response("The setup token or authenticator code is invalid."),
})
@jwt_required(locations=["headers"])
def api_confirm_totp_setup(body: TotpConfirmationRequest):
    """Enable TOTP and return initial recovery codes if the account needs them."""
    result, codes = confirm_api_totp_setup(
        get_current_account(for_update=True), body.setup_token, body.code,
    )
    if MfaResultStatus.TOTP_ALREADY_ENABLED in result.statuses:
        abort(409, description="TOTP is already enabled.")
    if MfaResultStatus.INVALID_SETUP_TOKEN in result.statuses:
        abort(422, description="TOTP setup is invalid or expired. Start setup again.")
    if MfaResultStatus.INVALID_TOTP in result.statuses:
        abort(422, description="Invalid authenticator code.")
    response = RecoveryCodesResponse(recovery_codes=codes)
    return jsonify(response.model_dump())


@mfa_bp.delete("/totp", responses={
    204: {"description": "TOTP disabled."},
    409: problem_response("Recovery codes are required to keep MFA enabled without TOTP."),
})
@jwt_required(locations=["headers"])
def api_disable_totp():
    """Disable TOTP and keep recovery codes available for login."""
    result = disable_totp_for_user(get_current_account(for_update=True), require_recovery=True)
    if MfaResultStatus.RECOVERY_CODES_REQUIRED in result.statuses:
        abort(409, description="Generate recovery codes first or disable all MFA.")
    return "", 204


@mfa_bp.post("/recovery-codes", responses={200: RecoveryCodesResponse})
@jwt_required(locations=["headers"])
def api_reset_recovery_codes():
    """Replace the account's recovery codes and enable recovery-code login."""
    _, codes = reset_recovery_codes_for_user(get_current_account(for_update=True))
    response = RecoveryCodesResponse(recovery_codes=codes)
    return jsonify(response.model_dump())


@mfa_bp.delete("", responses={204: {"description": "All MFA methods disabled."}})
@jwt_required(locations=["headers"])
def api_disable_mfa():
    """Disable active MFA methods and invalidate the account's recovery codes."""
    disable_mfa_for_user(get_current_account(for_update=True))
    return "", 204
