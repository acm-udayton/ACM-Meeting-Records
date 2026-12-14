#!/usr/bin/env python
# app/services/auth_service.py

"""
Project Name: ACM-Meeting-Records
Project Author(s): Joseph Lefkovitz (github.com/lefkovitz)
Last Modified: 12/14/2026

File Purpose: Authentication service for the project.
"""

# Standard library imports.
from dataclasses import dataclass
from enum import Enum
import json
from urllib import request as http
from urllib.parse import urlencode

# Third-party imports.
from flask import current_app
from sqlalchemy.exc import IntegrityError

# Local application imports.
from app.extensions import db
from app.models import RecoveryCodes, Users


class AuthResultStatus(str, Enum):
    """Granular outcomes for auth operations."""

    SUCCESS = "success"
    USER_NOT_FOUND = "user_not_found"
    ACCOUNT_NOT_ACTIVATED = "account_not_activated"
    INVALID_PASSWORD = "invalid_password"
    REQUIRE_TOTP_MFA = "require_totp_mfa"
    REQUIRE_RECOVERY_MFA = "require_recovery_mfa"
    DUPLICATE_USERNAME = "duplicate_username"


@dataclass(slots=True)
class AuthLoginResult:
    """Login outcome plus the matched user, if any."""

    statuses: tuple[AuthResultStatus, ...]
    user: Users | None = None


@dataclass(slots=True)
class AuthOperationResult:
    """Generic auth mutation outcome plus the affected user, if any."""

    statuses: tuple[AuthResultStatus, ...]
    user: Users | None = None


@dataclass(slots=True)
class AccountViewData:
    """Precomputed account view values."""

    num_codes: int
    start_semester: str | None
    grad_semester: str | None


def verify_recaptcha(token: str, remote_addr: str | None) -> bool:
    """Verify a signup CAPTCHA token, using the existing CAPTCHA configuration."""
    if current_app.testing or not current_app.config.get("RECAPTCHA_ENABLED", True):
        return True
    if not token:
        return False

    private_key = current_app.config.get("RECAPTCHA_PRIVATE_KEY")
    if not private_key:
        raise ConnectionError("CAPTCHA verification is not configured.")
    verify_server = current_app.config.get("RECAPTCHA_VERIFY_SERVER") or (
        "https://www.google.com/recaptcha/api/siteverify"
    )
    data = urlencode({"secret": private_key, "response": token, "remoteip": remote_addr})
    try:
        with http.urlopen(verify_server, data.encode("utf-8"), timeout=5) as response:
            result = json.load(response)
    except (OSError, ValueError) as error:
        raise ConnectionError("CAPTCHA verification is unavailable.") from error

    if not isinstance(result, dict) or not isinstance(result.get("success"), bool):
        raise ConnectionError("Invalid CAPTCHA verification response.")
    if "invalid-input-secret" in (result.get("error-codes") or []):
        raise ConnectionError("CAPTCHA verification is not configured correctly.")
    return result["success"]


def authenticate_user(username: str, password: str, remote_addr: str | None) -> AuthLoginResult:
    """Validate login credentials and return the matching outcome."""
    user = Users.query.filter(Users.username == username).first()
    if user is None:
        return AuthLoginResult(statuses=(AuthResultStatus.USER_NOT_FOUND,))

    statuses: list[AuthResultStatus] = []

    if user.activated is False:
        statuses.append(AuthResultStatus.ACCOUNT_NOT_ACTIVATED)

    if not user.check_password(password):
        current_app.logger.warning(
            "Login attempt as %s from IP %s - failed",
            username,
            remote_addr,
        )
        statuses.append(AuthResultStatus.INVALID_PASSWORD)

    if user.mfa_active and not statuses:
        return AuthLoginResult(
            statuses=(
                AuthResultStatus.REQUIRE_TOTP_MFA
                if user.totp_active
                else AuthResultStatus.REQUIRE_RECOVERY_MFA
            ,),
            user=user,
        )

    if not statuses:
        current_app.logger.info(
            "Login attempt as %s from IP %s - success",
            username,
            remote_addr,
        )
        statuses.append(AuthResultStatus.SUCCESS)

    return AuthLoginResult(statuses=tuple(statuses), user=user)


def register_user(username: str, password: str, remote_addr: str | None) -> AuthOperationResult:
    """Create a user account if the username is available."""
    new_user = Users(username=username, role="user")
    new_user.set_password(password)
    db.session.add(new_user)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        # The unique constraint also covers two signups arriving together.
        if Users.query.filter_by(username=username).first() is None:
            raise
        return AuthOperationResult(statuses=(AuthResultStatus.DUPLICATE_USERNAME,))

    current_app.logger.warning("New user %s from IP %s", username, remote_addr)
    return AuthOperationResult(statuses=(AuthResultStatus.SUCCESS,), user=new_user)


def get_account_view_data(user_id: int) -> AccountViewData:
    """Return the account values needed to render the profile page."""
    user = db.session.get(Users, user_id)
    num_codes = RecoveryCodes.query.filter(RecoveryCodes.user_id == user_id).count()
    return AccountViewData(
        num_codes=num_codes,
        start_semester=user.joined if user is not None else None,
        grad_semester=user.graduated if user is not None else None,
    )


def update_account(
    user_id: int,
    start_semester: str | None,
    grad_semester: str | None,
    password: str | None,
    username: str,
    remote_addr: str | None,
) -> AuthOperationResult:
    """Update the stored account data for a user."""
    update_user = db.session.get(Users, user_id)
    if update_user is None:
        current_app.logger.error(
            "Account update attempt - failure: %s from IP %s - user not found",
            username,
            remote_addr,
        )
        return AuthOperationResult(statuses=(AuthResultStatus.USER_NOT_FOUND,))

    current_app.logger.info(
        (
            "Account update attempt - success: %s from IP %s - "
            "start semester %s, end semester %s"
        ),
        username,
        remote_addr,
        start_semester,
        grad_semester,
    )

    if password:
        update_user.set_password(password)

    update_user.joined = start_semester
    update_user.graduated = grad_semester
    db.session.commit()
    return AuthOperationResult(statuses=(AuthResultStatus.SUCCESS,), user=update_user)


def change_password(user: Users, current_password: str, password: str) -> AuthOperationResult:
    """Change the password only after verifying the current password."""
    if not user.check_password(current_password):
        return AuthOperationResult(statuses=(AuthResultStatus.INVALID_PASSWORD,))

    user.set_password(password)
    db.session.commit()
    return AuthOperationResult(statuses=(AuthResultStatus.SUCCESS,), user=user)
