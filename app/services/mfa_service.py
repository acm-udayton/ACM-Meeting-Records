#!/usr/bin/env python
# app/services/mfa_service.py

"""
Project Name: ACM-Meeting-Records
Project Author(s): Joseph Lefkovitz (github.com/lefkovitz)
Last Modified: 12/14/2026

File Purpose: MFA service for the project.
"""

import base64
from dataclasses import dataclass
from datetime import timedelta
from enum import Enum
from io import BytesIO

from flask import current_app
from flask_jwt_extended import create_access_token, decode_token
from flask_jwt_extended.exceptions import JWTExtendedException
from jwt.exceptions import PyJWTError

import pyotp
import qrcode

# Local application imports.
from app.extensions import db
from app.models import RecoveryCodes, Users
from app.utils import sha_hash


class MfaResultStatus(str, Enum):
    """Granular outcomes for MFA operations."""

    SUCCESS = "success"
    USER_NOT_FOUND = "user_not_found"
    INVALID_TOTP = "invalid_totp"
    INVALID_SETUP_TOKEN = "invalid_setup_token"
    RECOVERY_CODES_REQUIRED = "recovery_codes_required"
    INVALID_RECOVERY_CODE = "invalid_recovery_code"
    MFA_NOT_ENABLED = "mfa_not_enabled"
    TOTP_ALREADY_ENABLED = "totp_already_enabled"


@dataclass(slots=True)
class MfaLoginResult:
    """MFA login outcome plus the matched user, if any."""

    statuses: tuple[MfaResultStatus, ...]
    user: Users | None = None

    @property
    def is_success(self) -> bool:
        return MfaResultStatus.SUCCESS in self.statuses


@dataclass(slots=True)
class MfaOperationResult:
    """Generic MFA mutation outcome plus the affected user, if any."""

    statuses: tuple[MfaResultStatus, ...]
    user: Users | None = None

    @property
    def is_success(self) -> bool:
        return MfaResultStatus.SUCCESS in self.statuses


# ==========================================
# Helper Utilities
# ==========================================

def generate_qr_code(data: str) -> str:
    """Generate a base64-encoded PNG QR code image string."""
    img = qrcode.make(data)
    stream = BytesIO()
    img.save(stream, format="PNG")
    return base64.b64encode(stream.getvalue()).decode("utf-8")


def user_has_recovery_codes(user: Users) -> bool:
    """Check if the user has active recovery codes remaining."""
    return RecoveryCodes.query.filter(RecoveryCodes.user_id == user.id).count() > 0


# ==========================================
# Authentication & Login Verification
# ==========================================

def verify_mfa_totp_code(user: Users | None, token: str) -> MfaLoginResult:
    """Verify a TOTP token during the login flow."""
    if not user:
        return MfaLoginResult(statuses=(MfaResultStatus.USER_NOT_FOUND,))

    if not user.totp_active or not user.totp_secret:
        return MfaLoginResult(
            statuses=(MfaResultStatus.MFA_NOT_ENABLED,), user=user
        )

    totp = pyotp.TOTP(user.totp_secret)
    if totp.verify(token, valid_window=1):  # Allow for slight time drift
        return MfaLoginResult(statuses=(MfaResultStatus.SUCCESS,), user=user)

    return MfaLoginResult(statuses=(MfaResultStatus.INVALID_TOTP,), user=user)


def verify_mfa_recovery_code(user: Users | None, code: str) -> MfaLoginResult:
    """Verify and consume a recovery code during the login flow."""
    if not user:
        return MfaLoginResult(statuses=(MfaResultStatus.USER_NOT_FOUND,))

    recovery_codes = RecoveryCodes.query.filter(
        RecoveryCodes.user_id == user.id
    ).all()

    for entry in recovery_codes:
        if entry.check_code(code):
            db.session.delete(entry)
            db.session.commit()
            return MfaLoginResult(
                statuses=(MfaResultStatus.SUCCESS,), user=user
            )

    return MfaLoginResult(
        statuses=(MfaResultStatus.INVALID_RECOVERY_CODE,), user=user
    )


# ==========================================
# Setup & Management Actions
# ==========================================

def _provisioning_uri(user: Users, secret: str) -> str:
    """Build the URI used to enroll an authenticator for this account."""
    return pyotp.TOTP(secret).provisioning_uri(
        name=user.username, issuer_name=current_app.config.get("TOTP_ISSUER_NAME")
    )


def prepare_totp_setup(user: Users, secret: str) -> tuple[MfaOperationResult, str | None, str | None]:
    """Build a setup URI and QR image for a pending secret without persisting it."""
    if user.totp_active:
        return (
            MfaOperationResult(
                statuses=(MfaResultStatus.TOTP_ALREADY_ENABLED,), user=user
            ),
            None,
            None,
        )

    uri = _provisioning_uri(user, secret)
    qr_code_b64 = generate_qr_code(uri)

    return (
        MfaOperationResult(statuses=(MfaResultStatus.SUCCESS,), user=user),
        uri,
        qr_code_b64,
    )


def begin_api_totp_setup(user: Users) -> tuple[MfaOperationResult, str | None, str | None]:
    """Start cookie-free API enrollment with a signed token valid for five minutes."""
    if user.totp_active:
        return MfaOperationResult((MfaResultStatus.TOTP_ALREADY_ENABLED,), user), None, None

    # A restart replaces the pending secret and a reset clears it. Login still requires
    # totp_active, which only changes after successful confirmation.
    user.generate_totp_secret()
    token = create_access_token(
        identity=str(user.id), expires_delta=timedelta(minutes=5),
        additional_claims={"type": "totp_setup", "secret_hash": sha_hash(user.totp_secret)},
    )
    uri = user.get_totp_uri()
    db.session.commit()
    return MfaOperationResult((MfaResultStatus.SUCCESS,), user), token, uri


def confirm_api_totp_setup(
    user: Users, setup_token: str, code: str
) -> tuple[MfaOperationResult, list[str]]:
    """Confirm a signed enrollment for this account using its authenticator code."""
    if user.totp_active:
        return MfaOperationResult((MfaResultStatus.TOTP_ALREADY_ENABLED,), user), []

    try:
        claims = decode_token(setup_token)
    except (PyJWTError, JWTExtendedException):
        claims = {}
    identity = claims.get(current_app.config["JWT_IDENTITY_CLAIM"])
    if (
        claims.get("type") != "totp_setup" or identity != str(user.id)
        or not user.totp_secret or claims.get("secret_hash") != sha_hash(user.totp_secret)
    ):
        return MfaOperationResult((MfaResultStatus.INVALID_SETUP_TOKEN,), user), []

    return verify_and_enable_totp(user, code, user.totp_secret)


def verify_and_enable_totp(
    user: Users, token: str, secret: str | None
) -> tuple[MfaOperationResult, list[str]]:
    """Activate TOTP and commit it with any newly issued recovery codes."""
    if user.totp_active:
        return MfaOperationResult((MfaResultStatus.TOTP_ALREADY_ENABLED,), user), []
    if not secret:
        return MfaOperationResult(
            statuses=(MfaResultStatus.MFA_NOT_ENABLED,), user=user
        ), []

    totp = pyotp.TOTP(secret)
    if not totp.verify(token):
        return MfaOperationResult(
            statuses=(MfaResultStatus.INVALID_TOTP,), user=user
        ), []

    # Older MFA resets could leave recovery codes on a disabled account.
    codes = []
    if not user.mfa_active or not user_has_recovery_codes(user):
        _, codes = reset_recovery_codes_for_user(user, commit=False)
    user.totp_secret = secret
    user.totp_active = True
    db.session.commit()
    return MfaOperationResult(statuses=(MfaResultStatus.SUCCESS,), user=user), codes


def reset_recovery_codes_for_user(
    user: Users, count: int = 10, *, commit: bool = True
) -> tuple[MfaOperationResult, list[str]]:
    """Delete old recovery codes, enable MFA, and generate new recovery codes."""
    # Clear old codes
    RecoveryCodes.query.filter(RecoveryCodes.user_id == user.id).delete()

    # Ensure MFA is active
    user.mfa_active = True

    new_code_strings: list[str] = []
    for _ in range(count):
        new_code = RecoveryCodes(user_id=user.id)
        code_value = new_code.generate_code()
        db.session.add(new_code)
        new_code_strings.append(code_value)

    if commit:
        db.session.commit()

    return (
        MfaOperationResult(statuses=(MfaResultStatus.SUCCESS,), user=user),
        new_code_strings,
    )


def disable_totp_for_user(user: Users) -> MfaOperationResult:
    """Keep a login method available when disabling TOTP alone."""
    if user.mfa_active and user.totp_active and not user_has_recovery_codes(user):
        return MfaOperationResult((MfaResultStatus.RECOVERY_CODES_REQUIRED,), user)

    user.totp_active = False
    user.totp_secret = None
    db.session.commit()

    return MfaOperationResult(statuses=(MfaResultStatus.SUCCESS,), user=user)


def disable_mfa_for_user(user: Users) -> MfaOperationResult:
    """Disable all MFA methods and delete all recovery codes."""
    user.mfa_active = False
    user.totp_active = False
    user.totp_secret = None
    RecoveryCodes.query.filter(RecoveryCodes.user_id == user.id).delete()
    db.session.commit()

    return MfaOperationResult(statuses=(MfaResultStatus.SUCCESS,), user=user)
