#!/usr/bin/env python
# app/blueprints/api_v1/routes.py

"""
Project Name: ACM-Meeting-Records
Project Author(s): Ethan Lally (github.com/ethanlally)
Last Modified: 11/3/2026

File Purpose: Register feature blueprints for the versioned API.
"""

# Local application imports.
from . import create_api_blueprint
from .accounts import accounts_bp
from .errors import API_V1_PREFIX
from .meetings import meetings_bp

api_v1_bp = create_api_blueprint("api_v1", __name__, url_prefix=API_V1_PREFIX)
api_v1_bp.register_api(meetings_bp)
api_v1_bp.register_api(accounts_bp)
