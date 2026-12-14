#!/usr/bin/env python
# app/blueprints/api_v1/routes.py

"""
Project Name: ACM-Meeting-Records
Project Author(s): Ethan Lally (github.com/ethanlally)
Last Modified: 12/3/2026

File Purpose: Register feature blueprints for the versioned API.
"""

# Third-party imports.
from flask_jwt_extended.exceptions import JWTExtendedException
from jwt.exceptions import PyJWTError

# Local application imports.
from . import create_api_blueprint
from .accounts import accounts_bp
from .attachments import attachments_bp
from .attendance import attendance_bp
from .errors import API_V1_PREFIX, authentication_error_response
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
