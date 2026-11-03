#!/usr/bin/env python
# app/blueprints/api_v1/accounts.py

"""
Project Name: ACM-Meeting-Records
Project Author(s): Ethan Lally (github.com/ethanlally)
Last Modified: 11/3/2026

File Purpose: Account routes for the versioned API.
"""

# Third-party imports.
from flask import abort, jsonify, request
from flask_openapi3 import Tag

# Local application imports.
from app import csrf
from app.services.auth_service import AuthResultStatus, register_user, verify_recaptcha
from . import create_api_blueprint
from .errors import PROBLEM_MEDIA_TYPE, ProblemDetails
from .schemas import AccountRegistrationRequest, AccountResponse

accounts_bp = create_api_blueprint("accounts", __name__, url_prefix="/accounts")
account_tag = Tag(name="Accounts")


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
@csrf.exempt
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
