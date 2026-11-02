#!/usr/bin/env python
# tests/blueprints/test_api_v1_meetings.py

"""
Project Name: ACM-Meeting-Records
Project Author(s): Ethan Lally (github.com/ethanlally)
Last Modified: 11/2/2026

File Purpose: Pytest for the versioned API meeting endpoints.
"""

# Standard library imports.
from datetime import datetime

# Third-party imports.
import pytest

# Local application imports.
from app.extensions import db
from app.models import Meetings, Users

MEETING_FIELDS = {
    "id", "state", "title", "description", "host", "event_start", "event_end", "admin_only",
}


def test_api_meetings_empty(app):
    """An empty collection returns an empty list."""
    response = app.test_client().get("/api/v1/meetings")
    assert response.status_code == 200
    assert response.json == []


def test_api_meetings_list(app):
    """List public meetings newest first, including legacy NULL visibility."""
    meetings = [
        Meetings(id=index, state="active", title="Meeting", description="Description",
                 host="host", admin_only=index == 3, code_hash="private-code-hash")
        for index in range(1, 5)
    ]
    db.session.add_all(meetings)
    db.session.flush()
    meetings[1].admin_only = None
    db.session.commit()

    response = app.test_client().get("/api/v1/meetings")
    assert response.status_code == 200
    assert [meeting["id"] for meeting in response.json] == [4, 2, 1]
    assert all(set(meeting) == MEETING_FIELDS for meeting in response.json)
    assert all(meeting["admin_only"] is False for meeting in response.json)
    assert "private-code-hash" not in response.get_data(as_text=True)
    assert meetings[1].admin_only is None


def test_api_meeting_detail(app):
    """Return a public meeting, preserving legacy states and nullable dates."""
    meeting = Meetings(id=1, state="inactive", title="Meeting", description="Description",
                       host="host", admin_only=False, code_hash="private-code-hash")
    private = Meetings(id=2, state="active", title="Private", description="Description",
                       host="host", admin_only=True)
    db.session.add_all([meeting, private])
    db.session.commit()
    client = app.test_client()

    response = client.get("/api/v1/meetings/1")
    assert response.status_code == 200
    assert response.json == {
        "id": 1, "state": "inactive", "title": "Meeting", "description": "Description",
        "host": "host", "admin_only": False, "event_start": None, "event_end": None,
    }
    missing = client.get("/api/v1/meetings/9999")
    restricted = client.get("/api/v1/meetings/2")
    assert missing.status_code == restricted.status_code == 404
    assert missing.mimetype == restricted.mimetype == "application/problem+json"
    assert missing.json == restricted.json

    invalid = client.get("/api/v1/meetings/invalid")
    assert invalid.status_code == 422
    assert "/meeting_id" in invalid.json["errors"]


@pytest.mark.parametrize("month, offset", [(1, "-05:00"), (7, "-04:00")])
def test_api_meeting_dayton_timestamps(app, month, offset):
    """Serialize local timestamps with Dayton's winter or summer offset."""
    start = datetime(2026, month, 15, 18, 30)
    end = datetime(2026, month, 15, 19, 30)
    meeting = Meetings(id=1, state="ended", title="Meeting", description="Description",
                       host="host", event_start=start, event_end=end, admin_only=False)
    db.session.add(meeting)
    db.session.commit()

    response = app.test_client().get("/api/v1/meetings/1")
    assert response.status_code == 200
    assert response.json["event_start"] == start.isoformat() + offset
    assert response.json["event_end"] == end.isoformat() + offset
    assert meeting.event_start == start and meeting.event_end == end
    assert meeting not in db.session.dirty


def test_api_meetings_ignore_legacy_admin_session(app):
    """Legacy admin cookies do not grant access through the public API."""
    private = Meetings(id=1, state="active", title="Private", description="Description",
                       host="host", admin_only=True)
    admin = Users(username="admin", password="unused", role="admin", activated=True)
    db.session.add_all([private, admin])
    db.session.commit()
    client = app.test_client()
    with client.session_transaction() as session:
        session["_user_id"] = str(admin.id)
        session["_fresh"] = True

    assert client.get("/api/event/state/1/").status_code == 200
    assert client.get("/api/v1/meetings").json == []
    assert client.get("/api/v1/meetings/1").status_code == 404


def test_api_meetings_openapi(app):
    """Document the array response and the public meeting fields."""
    spec = app.test_client().get("/openapi/openapi.json").json
    schemas = spec["components"]["schemas"]
    assert schemas["MeetingListResponse"]["type"] == "array"
    assert schemas["MeetingListResponse"]["items"]["$ref"] == "#/components/schemas/MeetingResponse"
    assert set(schemas["MeetingResponse"]["properties"]) == MEETING_FIELDS
    for path, name in [("/api/v1/meetings", "MeetingListResponse"),
                       ("/api/v1/meetings/{meeting_id}", "MeetingResponse")]:
        response = spec["paths"][path]["get"]["responses"]["200"]
        assert response["content"]["application/json"]["schema"]["$ref"] == f"#/components/schemas/{name}"
