#!/usr/bin/env python
# tests/blueprints/test_api_v1_mfa.py

"""
Project Name: ACM-Meeting-Records
Project Author(s): Ethan Lally (github.com/ethanlally)
Last Modified: 12/14/2026

File Purpose: API contracts for managing the current account's MFA methods.
"""

from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pyotp
import pytest
from flask_jwt_extended import create_access_token

from app.extensions import db
from app.models import RecoveryCodes, Users

PROFILE = "/api/v1/accounts/me"
MFA = PROFILE + "/mfa"
TOTP = MFA + "/totp"
SETUP = TOTP + "/setup"
RECOVERY = MFA + "/recovery-codes"


def account_headers(username):
    """Create an active member and return their access-token header."""
    user = Users(username=username, role="user", activated=True, password="unused")
    db.session.add(user)
    db.session.commit()
    return {"Authorization": f"Bearer {create_access_token(identity=str(user.id))}"}


@pytest.fixture
def member(app, monkeypatch):
    # Keep generation and verification in the same TOTP time step.
    monkeypatch.setattr(pyotp.TOTP, "timecode", lambda self, for_time: 60_000_000)
    app.config.update(WTF_CSRF_ENABLED=True, JWT_SECRET_KEY="mfa-api-test-secret-at-least-32-bytes")
    return app.test_client(use_cookies=False), account_headers("member")


def confirmation(setup):
    """Build the confirmation request using the URI supplied to an authenticator."""
    code = pyotp.parse_uri(setup["provisioning_uri"]).now()
    return {"setup_token": setup["setup_token"], "code": code}


def test_totp_setup_and_removal(member):
    client, headers = member
    # Codes left behind by a legacy reset must be replaced on enrollment.
    user = Users.query.filter_by(username="member").one()
    db.session.add(RecoveryCodes(user_id=user.id, code_hash="stale"))
    db.session.commit()
    setup = client.post(SETUP, headers=headers)
    assert setup.status_code == 200
    assert setup.cache_control.no_store
    assert "Set-Cookie" not in setup.headers
    setup_header = {"Authorization": f"Bearer {setup.json['setup_token']}"}
    assert client.get(PROFILE, headers=setup_header).status_code == 401
    assert client.get(PROFILE, headers=headers).json["totp_active"] is False

    enabled = client.put(TOTP, headers=headers, json=confirmation(setup.json))
    assert enabled.status_code == 200
    assert enabled.cache_control.no_store
    assert len(set(enabled.json["recovery_codes"])) == 10
    profile = client.get(PROFILE, headers=headers).json
    assert profile["totp_active"] and profile["mfa_active"]
    assert client.post(SETUP, headers=headers).status_code == 409
    assert client.put(TOTP, headers=headers, json=confirmation(setup.json)).status_code == 409

    assert client.delete(TOTP, headers=headers).status_code == 204
    profile = client.get(PROFILE, headers=headers).json
    assert profile["mfa_active"] and not profile["totp_active"]
    assert profile["recovery_codes_remaining"] == 10


def test_recovery_code_management(member):
    client, headers = member
    created = client.post(RECOVERY, headers=headers)
    assert created.status_code == 200
    assert created.cache_control.no_store
    first_codes = set(created.json["recovery_codes"])
    assert len(first_codes) == 10
    profile = client.get(PROFILE, headers=headers).json
    assert profile["mfa_active"] and not profile["totp_active"]

    setup = client.post(SETUP, headers=headers)
    enabled = client.put(TOTP, headers=headers, json=confirmation(setup.json))
    assert enabled.status_code == 200
    assert enabled.json == {"recovery_codes": []}
    rotated = client.post(RECOVERY, headers=headers)
    new_codes = set(rotated.json["recovery_codes"])
    assert len(new_codes) == 10 and new_codes.isdisjoint(first_codes)

    assert client.delete(MFA, headers=headers).status_code == 204
    profile = client.get(PROFILE, headers=headers).json
    assert not profile["mfa_active"] and not profile["totp_active"]
    assert profile["recovery_codes_remaining"] == 0


def test_totp_confirmation_requires_matching_setup_and_code(member):
    client, headers = member
    other = account_headers("second-member")
    body = confirmation(client.post(SETUP, headers=headers).json)
    wrong_code = f"{(int(body['code']) + 1) % 1000000:06d}"
    for auth, request_body in (
        (other, body),
        (headers, {**body, "code": wrong_code}),
        (headers, {**body, "setup_token": "invalid"}),
    ):
        response = client.put(TOTP, headers=auth, json=request_body)
        assert response.status_code == 422
        assert response.mimetype == "application/problem+json"
        assert client.get(PROFILE, headers=auth).json["mfa_active"] is False


def test_restarting_or_resetting_mfa_invalidates_pending_setup(member):
    client, headers = member
    first = confirmation(client.post(SETUP, headers=headers).json)
    second = confirmation(client.post(SETUP, headers=headers).json)
    assert client.put(TOTP, headers=headers, json=first).status_code == 422
    assert client.delete(MFA, headers=headers).status_code == 204
    assert client.put(TOTP, headers=headers, json=second).status_code == 422
    assert client.get(PROFILE, headers=headers).json["totp_active"] is False


def test_setup_token_expires_after_five_minutes(member):
    client, headers = member
    setup = client.post(SETUP, headers=headers).json
    body = confirmation(setup)
    with patch("jwt.api_jwt.datetime") as clock:
        clock.now.return_value = datetime.now(timezone.utc) + timedelta(minutes=5, seconds=1)
        response = client.put(TOTP, headers=headers, json=body)
    assert response.status_code == 422
    assert response.mimetype == "application/problem+json"
    assert "expired" in response.json["detail"]
    assert client.get(PROFILE, headers=headers).json["mfa_active"] is False


def test_removing_totp_with_no_recovery_codes(member):
    client, headers = member
    user = Users.query.filter_by(username="member").one()
    user.generate_totp_secret()
    user.totp_active = user.mfa_active = True
    db.session.commit()

    response = client.delete(TOTP, headers=headers)
    assert response.status_code == 409
    assert response.mimetype == "application/problem+json"
    profile = client.get(PROFILE, headers=headers).json
    assert profile["totp_active"] and profile["mfa_active"]
    assert profile["recovery_codes_remaining"] == 0


def test_mfa_operations_require_access_token(app):
    client = app.test_client()
    for method, url, body in (
        ("POST", SETUP, None), ("PUT", TOTP, {"setup_token": "pending", "code": "000000"}),
        ("DELETE", TOTP, None), ("POST", RECOVERY, None), ("DELETE", MFA, None),
    ):
        response = client.open(url, method=method, json=body)
        assert response.status_code == 401
        assert response.mimetype == "application/problem+json"
