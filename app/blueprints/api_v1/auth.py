#!/usr/bin/env python
# app/blueprints/api_v1/auth.py

"""
Project Name: ACM-Meeting-Records
Project Author(s): Ethan Lally (github.com/ethanlally)
Last Modified: 11/23/2026

File Purpose: Resolve current JWT accounts for the versioned API.
"""

from flask_jwt_extended import get_jwt_identity
from flask_jwt_extended.exceptions import NoAuthorizationError

from app.extensions import db
from app.models import Users


def get_current_account(*, for_update: bool = False) -> Users:
    """Resolve the verified JWT identity against the current account state."""
    try:
        user_id = int(get_jwt_identity())
    except (TypeError, ValueError) as error:
        raise NoAuthorizationError("Invalid account identity.") from error
    user = db.session.get(Users, user_id, with_for_update=for_update, populate_existing=for_update)
    if user is None or not user.activated:
        raise NoAuthorizationError("Account is unavailable.")
    return user


def is_current_account_admin() -> bool:
    """Check current permissions after required or optional JWT verification."""
    return get_jwt_identity() is not None and get_current_account().role == "admin"
