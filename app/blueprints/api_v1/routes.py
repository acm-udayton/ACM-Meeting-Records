#!/usr/bin/env python
# app/blueprints/api_v1/routes.py

"""
Project Name: ACM-Meeting-Records
Project Author(s): Ethan Lally (github.com/ethanlally)
Last Modified: 12/14/2026

File Purpose: Register feature blueprints for the versioned API.
"""

# Third-party imports.
from flask_jwt_extended.exceptions import JWTExtendedException
from flask_openapi3 import OpenAPI
from jwt.exceptions import PyJWTError

# Local application imports.
from . import create_api_blueprint
from .accounts import accounts_bp
from .attachments import attachments_bp
from .attendance import attendance_bp
from .errors import (
    API_V1_PREFIX, authentication_error_response, is_api_v1_request, validation_error_response,
)
from .meetings import meetings_bp
from .mfa import mfa_bp
from .minutes import minutes_bp
from .polls import polls_bp
from .users import users_bp

api_v1_bp = create_api_blueprint("api_v1", __name__, url_prefix=API_V1_PREFIX)
api_v1_bp.register_api(meetings_bp)
api_v1_bp.register_api(accounts_bp)
api_v1_bp.register_api(mfa_bp)
api_v1_bp.register_api(attendance_bp)
api_v1_bp.register_api(minutes_bp)
api_v1_bp.register_api(attachments_bp)
api_v1_bp.register_api(users_bp)
api_v1_bp.register_api(polls_bp)

api_v1_bp.register_error_handler(JWTExtendedException, authentication_error_response)
api_v1_bp.register_error_handler(PyJWTError, authentication_error_response)


@api_v1_bp.after_request
def prevent_api_caching(response):
    """Responses can contain private data or vary by the authenticated account."""
    response.cache_control.no_store = True
    return response


def register_api_v1(app: OpenAPI) -> None:
    """Register the v1 namespace and scope request validation to its URL boundary."""
    app.register_api(api_v1_bp)

    # Flask-OpenAPI3 has one validation callback for the whole application.
    original_callback = app.validation_error_callback

    def validation_callback(error):
        """Use Problem Details for v1 and preserve other APIs' validation behavior."""
        if is_api_v1_request():
            return validation_error_response(error)
        return original_callback(error)

    app.validation_error_callback = validation_callback
