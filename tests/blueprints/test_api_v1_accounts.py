#!/usr/bin/env python
# tests/blueprints/test_api_v1_accounts.py

"""
Project Name: ACM-Meeting-Records
Project Author(s): Ethan Lally (github.com/ethanlally)
Last Modified: 12/14/2026

File Purpose: Pytest for the versioned API account registration endpoint.
"""

# Standard library imports.
from io import BytesIO
from urllib.error import URLError

# Third-party imports.
import pytest

# Local application imports.
from app.extensions import db
from app.models import Users
from app.services import auth_service

REGISTRATION = {
    "username": "newuser@example.com",
    "password": "new-password",
    "confirm_password": "new-password",
    "recaptcha_token": "captcha-token",
}


def test_api_account_registration(app):
    """Return the created account as JSON without requiring a browser CSRF token."""
    app.config["WTF_CSRF_ENABLED"] = True
    response = app.test_client().post("/api/v1/accounts", json=REGISTRATION)
    user = Users.query.filter_by(username=REGISTRATION["username"]).one()
    assert response.status_code == 201
    assert response.json == {
        "id": user.id, "username": user.username, "role": "user", "activated": False,
    }
    assert "Set-Cookie" not in response.headers


def test_api_account_registration_duplicate(app):
    """Return a JSON conflict response for an existing username."""
    user = Users(username=REGISTRATION["username"], password="unused", role="user")
    db.session.add(user)
    db.session.commit()

    response = app.test_client().post("/api/v1/accounts", json=REGISTRATION)
    assert response.status_code == 409
    assert response.mimetype == "application/problem+json"
    assert response.json["status"] == 409


@pytest.mark.parametrize("changes, field", [
    ({"username": "invalid-email"}, "/username"),
    ({"password": ""}, "/password"),
    ({"confirm_password": "different"}, "/confirm_password"),
    ({"role": "admin"}, "/role"),
])
def test_api_account_registration_validation(app, changes, field):
    """Reject invalid input without creating users or reflecting submitted secrets."""
    response = app.test_client().post("/api/v1/accounts", json={**REGISTRATION, **changes})
    assert response.status_code == 422
    assert response.mimetype == "application/problem+json"
    assert field in response.json["errors"]
    assert REGISTRATION["password"] not in response.get_data(as_text=True)
    assert REGISTRATION["recaptcha_token"] not in response.get_data(as_text=True)
    assert Users.query.count() == 0


@pytest.mark.parametrize("require_email, enforce_domain, username, status", [
    (False, True, "plainuser", 201),
    (False, False, "x" * 65, 422),
    (True, True, "x" * 52 + "@example.com", 201),  # 64 characters, the login limit.
    (True, True, "x" * 53 + "@example.com", 422),
    (True, False, "member@udayton.edu", 201),
    (True, True, "member@udayton.edu", 422),
])
def test_api_account_registration_username_policy(app, require_email, enforce_domain, username, status):
    """Apply the deployment's username, email, and required-domain rules."""
    app.config.update(REQUIRE_USERNAME_AS_EMAIL=require_email, ENFORCE_USERNAMES=enforce_domain)
    response = app.test_client().post(
        "/api/v1/accounts", json={**REGISTRATION, "username": username},
    )
    assert response.status_code == status
    assert Users.query.count() == (1 if status == 201 else 0)
    if status == 422:
        assert response.mimetype == "application/problem+json"
        assert "/username" in response.json["errors"]


@pytest.mark.parametrize("provider_result, status", [
    (b'{"success": true}', 201),
    (b'{"success": false, "error-codes": ["timeout-or-duplicate"]}', 422),
    (URLError("provider unavailable"), 503),
])
def test_api_account_registration_captcha(app, monkeypatch, provider_result, status):
    """Verify CAPTCHA server-side and refuse registration when verification fails."""
    app.config.update(TESTING=False, RECAPTCHA_ENABLED=True, RECAPTCHA_PRIVATE_KEY="captcha-secret")

    def verify(*_args, **_kwargs):
        if isinstance(provider_result, Exception):
            raise provider_result
        return BytesIO(provider_result)

    monkeypatch.setattr(auth_service.http, "urlopen", verify)
    response = app.test_client().post("/api/v1/accounts", json=REGISTRATION)
    assert response.status_code == status
    assert Users.query.count() == (1 if status == 201 else 0)
    if status != 201:
        assert response.mimetype == "application/problem+json"
        assert response.json["status"] == status
        assert "captcha-secret" not in response.get_data(as_text=True)
        assert "captcha-token" not in response.get_data(as_text=True)


@pytest.mark.parametrize("enabled, status", [(True, 422), (False, 201)])
def test_api_account_registration_missing_captcha(app, monkeypatch, enabled, status):
    """Require a token only when the deployment enables CAPTCHA verification."""
    app.config.update(TESTING=False, RECAPTCHA_ENABLED=enabled)

    def unexpected_request(*_args, **_kwargs):
        pytest.fail("A missing CAPTCHA token should not cause a verification request.")

    monkeypatch.setattr(auth_service.http, "urlopen", unexpected_request)
    body = {key: value for key, value in REGISTRATION.items() if key != "recaptcha_token"}
    response = app.test_client().post("/api/v1/accounts", json=body)
    assert response.status_code == status
    assert Users.query.count() == (1 if status == 201 else 0)
    if status == 422:
        assert response.mimetype == "application/problem+json"


def test_api_account_registration_openapi(app):
    """Publish the registration request and response schemas."""
    spec = app.test_client().get("/openapi/openapi.json").json
    operation = spec["paths"]["/api/v1/accounts"]["post"]
    request_schema = operation["requestBody"]["content"]["application/json"]["schema"]
    assert request_schema["$ref"] == "#/components/schemas/AccountRegistrationRequest"
    response_schema = operation["responses"]["201"]["content"]["application/json"]["schema"]
    assert response_schema["$ref"] == "#/components/schemas/AccountResponse"
