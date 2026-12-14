#!/usr/bin/env python
# tests/blueprints/test_api_v1_profile.py

"""
Project Name: ACM-Meeting-Records
Project Author(s): Ethan Lally (github.com/ethanlally)
Last Modified: 12/14/2026

File Purpose: Pytest for the versioned API profile and password endpoints.
"""

from datetime import timedelta

import pytest
from flask_jwt_extended import create_access_token, create_refresh_token

from app.extensions import db
from app.models import RecoveryCodes, Users

PROFILE = "/api/v1/accounts/me"
PASSWORD = {
    "current_password": "old-password",
    "password": "new-password",
    "confirm_password": "new-password",
}


@pytest.fixture
def account(app):
    """Create an active account and its access-token header."""
    app.config["JWT_SECRET_KEY"] = "profile-test-key-that-is-longer-than-32-bytes"
    user = Users(username="member@example.com", role="user", activated=True,
                 joined="FA 2024", graduated="SP 2028", totp_secret="private-totp-secret")
    user.set_password("old-password")
    db.session.add(user)
    db.session.commit()
    token = create_access_token(identity=str(user.id))
    return user, {"Authorization": f"Bearer {token}"}


def test_api_profile(app, account):
    """Return the current account's profile and MFA status without secrets."""
    user, headers = account
    db.session.add(RecoveryCodes(user_id=user.id, code_hash="private-recovery-hash"))
    db.session.commit()
    response = app.test_client().get(PROFILE, headers=headers)
    assert response.status_code == 200
    assert response.cache_control.no_store
    assert response.json == {
        "id": user.id, "username": user.username, "role": "user", "activated": True,
        "start_semester": "FA 2024", "grad_semester": "SP 2028",
        "mfa_active": False, "totp_active": False, "recovery_codes_remaining": 1,
    }
    assert "Set-Cookie" not in response.headers


def test_api_profile_patch(app, account):
    """Preserve omitted fields and allow explicit clearing without browser CSRF."""
    app.config["WTF_CSRF_ENABLED"] = True
    _, headers = account
    client = app.test_client()
    response = client.patch(PROFILE, headers=headers, json={"start_semester": "SP 2025"})
    assert response.status_code == 200
    assert response.json["start_semester"] == "SP 2025"
    assert response.json["grad_semester"] == "SP 2028"
    response = client.patch(PROFILE, headers=headers,
                            json={"start_semester": "", "grad_semester": None})
    assert response.status_code == 200
    profile = client.get(PROFILE, headers=headers).json
    assert profile["start_semester"] is None
    assert profile["grad_semester"] is None


@pytest.mark.parametrize("method, suffix, body, field", [
    ("PATCH", "", {"start_semester": "summer 2025"}, "/start_semester"),
    ("PATCH", "", {"role": "admin"}, "/role"),
    ("PUT", "/password", {**PASSWORD, "confirm_password": "different"}, "/confirm_password"),
])
def test_api_profile_validation(app, account, method, suffix, body, field):
    """Reject invalid fields with API validation errors and no profile mutation."""
    _, headers = account
    client = app.test_client()
    response = client.open(PROFILE + suffix, method=method, headers=headers, json=body)
    assert response.status_code == 422
    assert response.mimetype == "application/problem+json"
    assert field in response.json["errors"]
    assert "new-password" not in response.get_data(as_text=True)
    profile = client.get(PROFILE, headers=headers).json
    assert profile["role"] == "user"
    assert profile["start_semester"] == "FA 2024"


@pytest.mark.parametrize("method, suffix, kind", [
    ("GET", "", "missing"), ("PATCH", "", "missing"),
    ("PUT", "/password", "missing"), ("GET", "", "malformed"),
    ("GET", "", "refresh"), ("GET", "", "mfa"), ("GET", "", "expired"),
])
def test_api_profile_requires_access_token(app, account, method, suffix, kind):
    """All profile endpoints require an access token and return JSON auth errors."""
    user, _ = account
    headers = {}
    if kind != "missing":
        token = "malformed-token"
        if kind == "refresh":
            token = create_refresh_token(identity=str(user.id))
        elif kind == "mfa":
            token = create_access_token(identity=str(user.id), additional_claims={"type": "mfa"})
        elif kind == "expired":
            token = create_access_token(identity=str(user.id), expires_delta=timedelta(seconds=-1))
        headers["Authorization"] = f"Bearer {token}"
    response = app.test_client().open(PROFILE + suffix, method=method, headers=headers,
                                      json=PASSWORD if suffix else {})
    assert response.status_code == 401
    assert response.mimetype == "application/problem+json"
    assert response.json["status"] == 401
    assert response.headers["WWW-Authenticate"].startswith("Bearer")


@pytest.mark.parametrize("state", ["disabled", "deleted"])
def test_api_profile_rechecks_account(app, account, state):
    """Previously issued tokens cannot access a disabled or deleted account."""
    user, headers = account
    if state == "deleted":
        db.session.delete(user)
    else:
        user.activated = False
    db.session.commit()
    response = app.test_client().get(PROFILE, headers=headers)
    assert response.status_code == 401
    assert response.mimetype == "application/problem+json"


def test_api_password_change(app, account):
    """Require the current password, update credentials, and preserve the profile."""
    app.config["WTF_CSRF_ENABLED"] = True
    user, headers = account
    client = app.test_client()
    response = client.put(PROFILE + "/password", headers=headers,
                          json={**PASSWORD, "current_password": "wrong-password"})
    assert response.status_code == 403
    assert response.mimetype == "application/problem+json"
    response = client.put(PROFILE + "/password", headers=headers, json=PASSWORD)
    assert response.status_code == 204
    assert response.data == b""
    assert "Set-Cookie" not in response.headers
    for password, status in (("old-password", 401), ("new-password", 200)):
        response = client.post("/api/v1/jwt/login/",
                               json={"username": user.username, "password": password})
        assert response.status_code == status
    profile = client.get(PROFILE, headers=headers).json
    assert (profile["start_semester"], profile["grad_semester"]) == ("FA 2024", "SP 2028")


def test_api_profile_openapi(app):
    """Document authenticated profile operations and their request/response models."""
    paths = app.test_client().get("/openapi/openapi.json").json["paths"]
    for method, suffix in (("get", ""), ("patch", ""), ("put", "/password")):
        assert paths[PROFILE + suffix][method]["security"] == [{"Bearer": []}]
    schema = paths[PROFILE]["get"]["responses"]["200"]["content"]["application/json"]["schema"]
    assert schema["$ref"] == "#/components/schemas/AccountProfileResponse"
    schema = paths[PROFILE]["patch"]["requestBody"]["content"]["application/json"]["schema"]
    assert schema["$ref"] == "#/components/schemas/AccountUpdateRequest"
    schema = paths[PROFILE + "/password"]["put"]["requestBody"]["content"]["application/json"]["schema"]
    assert schema["$ref"] == "#/components/schemas/PasswordChangeRequest"
    assert "204" in paths[PROFILE + "/password"]["put"]["responses"]
