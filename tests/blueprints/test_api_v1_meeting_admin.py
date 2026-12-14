#!/usr/bin/env python
# tests/blueprints/test_api_v1_meeting_admin.py

"""
Project Name: ACM-Meeting-Records
Project Author(s): Ethan Lally (github.com/ethanlally)
Last Modified: 12/14/2026

File Purpose: Pytest for the versioned API meeting creation and time updates.
"""

from datetime import datetime, timedelta, timezone

import pytest
from flask_jwt_extended import create_access_token

from app.extensions import db
from app.models import Meetings, Users

BASE = "/api/v1/meetings"
CREATE = {"title": "Weekly meeting", "description": "Project updates"}


@pytest.fixture
def admin(app):
    """Create an active administrator with a Bearer token."""
    app.config["JWT_SECRET_KEY"] = "meeting-admin-test-key-longer-than-32-bytes"
    user = Users(username="admin@example.com", password="unused", role="admin", activated=True)
    db.session.add(user)
    db.session.commit()
    token = create_access_token(identity=str(user.id))
    return user, {"Authorization": f"Bearer {token}"}


@pytest.fixture
def meeting(app):
    """Provide an ended meeting for partial time corrections."""
    record = Meetings(title="Existing", description="Description", host="original-host",
                      state="ended", event_start=datetime(2025, 7, 15, 18),
                      event_end=datetime(2025, 7, 15, 19), admin_only=False)
    db.session.add(record)
    db.session.commit()
    return record


@pytest.mark.parametrize("private", [False, True])
def test_api_create_meeting(app, admin, private):
    """Create a public or private meeting using the authenticated administrator."""
    app.config["WTF_CSRF_ENABLED"] = True
    user, headers = admin
    body = {**CREATE, "admin_only": True} if private else CREATE
    response = app.test_client().post(BASE, headers=headers, json=body)
    assert response.status_code == 201
    assert isinstance(response.json["id"], int)
    assert response.json == {
        "id": response.json["id"], **CREATE, "state": "not started",
        "host": f"{user.username} - ACM at UDayton", "admin_only": private,
        "event_start": None, "event_end": None,
    }
    assert "Set-Cookie" not in response.headers


@pytest.mark.parametrize("changes", [
    {"title": ""}, {"title": "x" * 129}, {"description": "x" * 251},
    {"description": "   "}, {"host": "someone-else"}, {"admin_only": "yes"},
])
def test_api_create_meeting_validation(app, admin, changes):
    """Reject invalid creation data without persisting a meeting."""
    _, headers = admin
    response = app.test_client().post(BASE, headers=headers, json={**CREATE, **changes})
    assert response.status_code == 422
    assert response.mimetype == "application/problem+json"
    assert app.test_client().get(BASE).json == []


@pytest.mark.parametrize("method", ["POST", "PATCH"])
@pytest.mark.parametrize("access, status", [("missing", 401), ("user", 403)])
def test_api_meeting_writes_require_admin(app, admin, meeting, method, access, status):
    """Require administrator Bearer authentication on both write endpoints."""
    user, _ = admin
    headers = {}
    if access == "user":
        user.role = "user"
        db.session.commit()
        token = create_access_token(identity=str(user.id))
        headers = {"Authorization": f"Bearer {token}"}
    url = BASE if method == "POST" else f"{BASE}/{meeting.id}"
    body = CREATE if method == "POST" else {"event_end": None}
    response = app.test_client().open(url, method=method, headers=headers, json=body)
    assert response.status_code == status
    assert response.mimetype == "application/problem+json"
    assert response.json["status"] == status


@pytest.mark.parametrize("state, status", [("disabled", 401), ("demoted", 403)])
def test_api_meeting_writes_recheck_admin(app, admin, state, status):
    """Previously issued administrator tokens obey current account permissions."""
    user, headers = admin
    if state == "disabled":
        user.activated = False
    else:
        user.role = "user"
    db.session.commit()
    response = app.test_client().post(BASE, headers=headers, json=CREATE)
    assert response.status_code == status
    assert response.mimetype == "application/problem+json"
    assert app.test_client().get(BASE).json == []


def test_api_patch_meeting_times(app, admin, meeting):
    """Convert an offset timestamp to Dayton time and preserve omitted fields."""
    app.config["WTF_CSRF_ENABLED"] = True
    _, headers = admin
    client = app.test_client()
    url = f"{BASE}/{meeting.id}"
    response = client.patch(url, headers=headers, json={"event_start": "2025-07-15T21:30:00Z"})
    assert response.status_code == 200
    assert response.json["event_start"] == "2025-07-15T17:30:00-04:00"
    assert response.json["event_end"] == "2025-07-15T19:00:00-04:00"
    assert response.json["meeting_code"] is None
    assert client.get(url).json["event_start"] == response.json["event_start"]


@pytest.mark.parametrize("field, state", [("event_end", "active"), ("event_start", "not started")])
def test_api_patch_meeting_clearing(app, admin, meeting, field, state):
    """Expose a newly generated code on reopening; clearing start clears both times."""
    _, headers = admin
    client = app.test_client()
    url = f"{BASE}/{meeting.id}"
    response = client.patch(url, headers=headers, json={field: None})
    assert response.status_code == 200
    assert response.json["state"] == state
    assert response.json["event_end"] is None
    if field == "event_start":
        assert response.json["event_start"] is None
        assert response.json["meeting_code"] is None
    else:
        assert isinstance(response.json["meeting_code"], str)
        assert response.json["meeting_code"]
    assert response.headers["Cache-Control"] == "no-store"
    assert "code_hash" not in response.json
    assert "meeting_code" not in client.get(url).json


@pytest.mark.parametrize("body", [
    {}, {"state": "active"}, {"event_start": "not-a-date"},
    {"event_end": "2025-07-15T17:00:00"}, {"event_start": "2025-07-15T20:00:00"},
    {"event_end": (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()},
])
def test_api_patch_meeting_invalid_times(app, admin, meeting, body):
    """Validate supplied timestamps against retained values before making changes."""
    _, headers = admin
    client = app.test_client()
    url = f"{BASE}/{meeting.id}"
    before = client.get(url).json
    response = client.patch(url, headers=headers, json=body)
    assert response.status_code == 422
    assert response.mimetype == "application/problem+json"
    assert client.get(url).json == before


def test_api_patch_meeting_end_requires_start(app, admin, meeting):
    """Reject an end-only update when the meeting has no start time."""
    _, headers = admin
    meeting.event_start = meeting.event_end = None
    meeting.state = "not started"
    db.session.commit()
    response = app.test_client().patch(f"{BASE}/{meeting.id}", headers=headers,
                                       json={"event_end": "2025-07-15T19:00:00"})
    assert response.status_code == 422
    assert response.mimetype == "application/problem+json"


@pytest.mark.parametrize("meeting_id, status", [(999, 404), ("invalid", 422)])
def test_api_patch_meeting_id(app, admin, meeting_id, status):
    """Return documented JSON errors for missing meetings and invalid identifiers."""
    _, headers = admin
    response = app.test_client().patch(f"{BASE}/{meeting_id}", headers=headers,
                                       json={"event_start": None})
    assert response.status_code == status
    assert response.mimetype == "application/problem+json"


def test_api_meeting_write_openapi(app):
    """Publish Bearer requirements and the write request and response models."""
    paths = app.test_client().get("/openapi/openapi.json").json["paths"]
    for path, method, request, status, response in [
        (BASE, "post", "MeetingCreateRequest", "201", "MeetingResponse"),
        (BASE + "/{meeting_id}", "patch", "MeetingTimesUpdateRequest", "200", "MeetingUpdateResponse"),
    ]:
        operation = paths[path][method]
        assert operation["security"] == [{"Bearer": []}]
        schema = operation["requestBody"]["content"]["application/json"]["schema"]
        assert schema["$ref"] == f"#/components/schemas/{request}"
        schema = operation["responses"][status]["content"]["application/json"]["schema"]
        assert schema["$ref"] == f"#/components/schemas/{response}"
