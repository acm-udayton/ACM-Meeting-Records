#!/usr/bin/env python
# tests/blueprints/test_api_v1_meeting_lifecycle.py

"""
Project Name: ACM-Meeting-Records
Project Author(s): Ethan Lally (github.com/ethanlally)
Last Modified: 12/14/2026

File Purpose: Pytest for the versioned API meeting lifecycle endpoints.
"""

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
from flask_jwt_extended import create_access_token

from app.extensions import db
from app.models import Meetings, Users

BASE = "/api/v1/meetings"


@pytest.fixture
def admin(app):
    """Provide an administrator and an access token."""
    app.config["JWT_SECRET_KEY"] = "lifecycle-test-key-longer-than-32-bytes"
    user = Users(username="admin@example.com", password="unused", role="admin", activated=True)
    db.session.add(user)
    db.session.commit()
    token = create_access_token(identity=str(user.id))
    return user, {"Authorization": f"Bearer {token}"}


@pytest.fixture
def meeting(app):
    """Provide a meeting for operation failure cases."""
    record = Meetings(title="Meeting", description="Description", host="Host", state="not started")
    db.session.add(record)
    db.session.commit()
    return record


@pytest.mark.parametrize("private", [False, True])
def test_api_meeting_lifecycle(app, admin, private):
    """Start, rotate the code, and end a meeting through the authenticated API."""
    app.config["WTF_CSRF_ENABLED"] = True
    _, headers = admin
    client = app.test_client()
    created = client.post(BASE, headers=headers, json={
        "title": "Meeting", "description": "Description", "admin_only": private,
    })
    assert created.status_code == 201
    url = f"{BASE}/{created.json['id']}"
    before = datetime.now(timezone.utc)
    started = client.post(url + "/start", headers=headers)
    assert started.status_code == 200
    assert started.json["state"] == "active"
    assert isinstance(started.json["meeting_code"], str) and started.json["meeting_code"]
    rotated = client.post(url + "/code", headers=headers)
    assert rotated.status_code == 200
    assert rotated.json["state"] == "active"
    assert isinstance(rotated.json["meeting_code"], str) and rotated.json["meeting_code"]
    assert rotated.json["meeting_code"] != started.json["meeting_code"]
    ended = client.post(url + "/end", headers=headers)
    after = datetime.now(timezone.utc)
    assert ended.status_code == 200
    assert ended.json["state"] == "ended"
    assert ended.json["meeting_code"] is None
    start = datetime.fromisoformat(started.json["event_start"])
    end = datetime.fromisoformat(ended.json["event_end"])
    assert before <= start <= end <= after
    for response in (started, rotated, ended):
        assert response.headers["Cache-Control"] == "no-store"
        assert "Set-Cookie" not in response.headers
        assert "code_hash" not in response.json
    public = client.get(url)
    assert public.status_code == (404 if private else 200)
    assert "meeting_code" not in public.json
    assert "code_hash" not in public.json


def test_restarting_meeting_preserves_one_admin_check_in(app, admin, meeting):
    """Resetting a meeting's times must not duplicate the host's attendance."""
    user, headers = admin
    client = app.test_client()
    url = f"{BASE}/{meeting.id}"
    assert client.post(url + "/start", headers=headers).status_code == 200
    assert client.post(url + "/end", headers=headers).status_code == 200
    cleared = client.patch(url, headers=headers, json={"event_start": None})
    assert cleared.json["state"] == "not started"
    assert client.post(url + "/start", headers=headers).status_code == 200
    attendees = client.get(url + "/attendees", headers=headers).json
    assert [entry["username"] for entry in attendees] == [user.username]


@pytest.mark.parametrize("method, suffix", [
    ("POST", "/start"), ("POST", "/end"), ("POST", "/code"), ("DELETE", ""),
])
@pytest.mark.parametrize("access, status", [("missing", 401), ("user", 403)])
def test_api_meeting_lifecycle_requires_admin(app, admin, meeting, method, suffix, access, status):
    """Protect each lifecycle operation with administrator Bearer authentication."""
    user, _ = admin
    headers = {}
    if access == "user":
        user.role = "user"
        db.session.commit()
        token = create_access_token(identity=str(user.id))
        headers = {"Authorization": f"Bearer {token}"}
    response = app.test_client().open(
        f"{BASE}/{meeting.id}" + suffix, method=method, headers=headers,
    )
    assert response.status_code == status
    assert response.mimetype == "application/problem+json"
    assert response.json["status"] == status


@pytest.mark.parametrize("operation, state", [
    ("start", "active"), ("end", "not started"), ("code", "ended"),
])
def test_api_meeting_lifecycle_conflict(app, admin, meeting, operation, state):
    """Reject operations that conflict with the current meeting state."""
    _, headers = admin
    meeting.state = state
    db.session.commit()
    client = app.test_client()
    url = f"{BASE}/{meeting.id}"
    before = client.get(url).json
    response = client.post(url + "/" + operation, headers=headers)
    assert response.status_code == 409
    assert response.mimetype == "application/problem+json"
    assert client.get(url).json == before


@pytest.mark.parametrize("method, suffix, meeting_id, status", [
    ("POST", "/start", 999, 404), ("POST", "/end", 999, 404),
    ("POST", "/code", 999, 404), ("POST", "/start", "invalid", 422),
    ("DELETE", "", 999, 404), ("DELETE", "", "invalid", 422),
])
def test_api_meeting_lifecycle_id(app, admin, method, suffix, meeting_id, status):
    """Return API errors for missing meetings and malformed identifiers."""
    _, headers = admin
    response = app.test_client().open(
        f"{BASE}/{meeting_id}" + suffix, method=method, headers=headers,
    )
    assert response.status_code == status
    assert response.mimetype == "application/problem+json"


def test_api_end_meeting_future_start(app, admin, meeting):
    """Report a conflict when the stored start time prevents ending a meeting."""
    _, headers = admin
    meeting.state = "active"
    meeting.event_start = (
        datetime.now(ZoneInfo("America/New_York")).replace(tzinfo=None) + timedelta(days=1)
    )
    db.session.commit()
    response = app.test_client().post(f"{BASE}/{meeting.id}/end", headers=headers)
    assert response.status_code == 409
    assert response.mimetype == "application/problem+json"


def test_api_meeting_lifecycle_openapi(app):
    """Document bodyless authenticated operations and their response contracts."""
    paths = app.test_client().get("/openapi/openapi.json").json["paths"]
    for action in ("start", "end", "code"):
        operation = paths[BASE + "/{meeting_id}/" + action]["post"]
        assert operation["security"] == [{"Bearer": []}]
        assert "requestBody" not in operation
        assert {"200", "401", "403", "404", "409", "422"} <= operation["responses"].keys()
        assert any(item["name"] == "meeting_id" and item["in"] == "path"
                   for item in operation["parameters"])
        schema = operation["responses"]["200"]["content"]["application/json"]["schema"]
        assert schema["$ref"] == "#/components/schemas/MeetingUpdateResponse"

    deletion = paths[BASE + "/{meeting_id}"]["delete"]
    assert deletion["security"] == [{"Bearer": []}]
    assert "requestBody" not in deletion
    assert {"204", "401", "403", "404", "422"} <= deletion["responses"].keys()
    assert "content" not in deletion["responses"]["204"]


@pytest.mark.parametrize("private", [False, True])
def test_api_delete_meeting(app, admin, meeting, private):
    """Delete public or private meetings and return an empty success response."""
    app.config["WTF_CSRF_ENABLED"] = True
    _, headers = admin
    meeting.admin_only = private
    db.session.commit()
    client = app.test_client()
    url = f"{BASE}/{meeting.id}"

    response = client.delete(url, headers=headers)
    assert response.status_code == 204
    assert response.data == b""
    assert client.get(url).status_code == 404
    missing = client.delete(url, headers=headers)
    assert missing.status_code == 404
    assert missing.mimetype == "application/problem+json"
