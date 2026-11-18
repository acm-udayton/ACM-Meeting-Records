#!/usr/bin/env python
# tests/blueprints/test_api_v1_attendance.py

"""
Project Name: ACM-Meeting-Records
Project Author(s): Ethan Lally (github.com/ethanlally)
Last Modified: 11/17/2026

File Purpose: Pytest for meeting access and attendance APIs.
"""

import pytest
from flask_jwt_extended import create_access_token

from app.extensions import db
from app.models import Attendees, Meetings, Users

BASE = "/api/v1/meetings"


@pytest.fixture
def accounts(app):
    """Provide active administrator and member accounts with Bearer headers."""
    app.config["JWT_SECRET_KEY"] = "attendance-test-key-longer-than-32-bytes"
    admin = Users(username="admin@example.com", password="unused", role="admin", activated=True)
    member = Users(username="member@example.com", password="unused", role="user", activated=True)
    db.session.add_all([admin, member])
    db.session.commit()
    headers = [
        {"Authorization": f"Bearer {create_access_token(identity=str(user.id))}"}
        for user in (admin, member)
    ]
    return admin, member, *headers


@pytest.fixture
def meetings(app):
    """Provide a public and private meeting without attendees."""
    records = [
        Meetings(title="Meeting", description="Description", host="Host",
                 state="not started", admin_only=private)
        for private in (False, True)
    ]
    db.session.add_all(records)
    db.session.commit()
    return records


@pytest.mark.parametrize("role", ["anonymous", "user", "admin"])
def test_api_meeting_visibility(app, accounts, meetings, role):
    """Use optional JWT permissions consistently for meetings and attendee lists."""
    _, member, admin_headers, member_headers = accounts
    public, private = meetings
    attendee = Attendees(username=member.username, meeting=private.id)
    db.session.add(attendee)
    db.session.commit()
    headers = {"anonymous": {}, "user": member_headers, "admin": admin_headers}[role]
    client = app.test_client()
    response = client.get(BASE, headers=headers)
    assert response.status_code == 200
    expected = [private.id, public.id] if role == "admin" else [public.id]
    assert [item["id"] for item in response.json] == expected
    assert client.get(f"{BASE}/{public.id}/attendees", headers=headers).json == []
    detail = client.get(f"{BASE}/{private.id}", headers=headers)
    listed = client.get(f"{BASE}/{private.id}/attendees", headers=headers)
    assert detail.status_code == listed.status_code == (200 if role == "admin" else 404)
    if role == "admin":
        assert "code_hash" not in detail.json
        assert listed.json == [{"id": attendee.id, "username": member.username,
                                "meeting_id": private.id}]
    else:
        assert listed.mimetype == "application/problem+json"


@pytest.mark.parametrize("state", ["demoted", "disabled", "invalid"])
def test_api_optional_jwt_rechecks_account(app, accounts, meetings, state):
    """Honor current permissions and reject invalid supplied credentials on reads."""
    admin, _, headers, _ = accounts
    public, private = meetings
    if state == "invalid":
        headers = {"Authorization": "Bearer invalid-token"}
    elif state == "disabled":
        admin.activated = False
    else:
        admin.role = "user"
    db.session.commit()
    client = app.test_client()
    response = client.get(BASE, headers=headers)
    assert response.status_code == (200 if state == "demoted" else 401)
    if state == "demoted":
        assert [item["id"] for item in response.json] == [public.id]
    for suffix in (f"/{private.id}", f"/{private.id}/attendees"):
        response = client.get(BASE + suffix, headers=headers)
        assert response.status_code == (404 if state == "demoted" else 401)
        assert response.mimetype == "application/problem+json"


def test_api_check_in(app, accounts):
    """Check in using a generated code and return the created attendee as JSON."""
    app.config["WTF_CSRF_ENABLED"] = True
    _, member, admin_headers, member_headers = accounts
    client = app.test_client()
    created = client.post(BASE, headers=admin_headers,
                          json={"title": "Meeting", "description": "Description"})
    url = f"{BASE}/{created.json['id']}"
    code = client.post(url + "/start", headers=admin_headers).json["meeting_code"]
    wrong = client.post(url + "/check-in", headers=member_headers, json={"code": "wrong-code"})
    assert wrong.status_code == 403
    assert wrong.mimetype == "application/problem+json"
    response = client.post(url + "/check-in", headers=member_headers, json={"code": code})
    assert response.status_code == 201
    assert response.json == {"id": response.json["id"], "username": member.username,
                             "meeting_id": created.json["id"]}
    assert "Set-Cookie" not in response.headers
    assert response.json in client.get(url + "/attendees").json
    duplicate = client.post(url + "/check-in", headers=member_headers, json={"code": code})
    assert duplicate.status_code == 409
    assert duplicate.mimetype == "application/problem+json"
    client.post(url + "/end", headers=admin_headers)
    inactive = client.post(url + "/check-in", headers=member_headers, json={"code": code})
    assert inactive.status_code == 409


@pytest.mark.parametrize("state", ["not started", "active"])
def test_api_check_in_hides_private_meetings(app, accounts, meetings, state):
    """Reject hidden meetings before revealing their state or validating the code."""
    _, _, _, headers = accounts
    private = meetings[1]
    private.state = state
    db.session.commit()
    response = app.test_client().post(f"{BASE}/{private.id}/check-in", headers=headers,
                                      json={"code": "wrong-code"})
    assert response.status_code == 404
    assert response.mimetype == "application/problem+json"


def test_api_admin_attendance(app, accounts, meetings):
    """Manually add attendance to an ended meeting and remove only the addressed record."""
    app.config["WTF_CSRF_ENABLED"] = True
    _, member, headers, _ = accounts
    meeting, other = meetings
    meeting.state = "ended"
    db.session.commit()
    client = app.test_client()
    url = f"{BASE}/{meeting.id}/attendees"
    response = client.post(url, headers=headers, json={"username": member.username})
    assert response.status_code == 201
    attendee = response.json
    assert attendee == {"id": attendee["id"], "username": member.username, "meeting_id": meeting.id}
    assert client.post(url, headers=headers, json={"username": member.username}).status_code == 409
    assert client.post(url, headers=headers, json={"username": "unknown"}).status_code == 404
    wrong = client.delete(f"{BASE}/{other.id}/attendees/{attendee['id']}", headers=headers)
    assert wrong.status_code == 404
    assert client.get(url).json == [attendee]
    removed = client.delete(url + f"/{attendee['id']}", headers=headers)
    assert removed.status_code == 204 and removed.data == b""
    assert client.get(url).json == []
    assert client.delete(url + f"/{attendee['id']}", headers=headers).status_code == 404


@pytest.mark.parametrize("method, suffix, role, status", [
    ("POST", "/check-in", "anonymous", 401),
    ("POST", "/attendees", "anonymous", 401), ("POST", "/attendees", "user", 403),
    ("DELETE", "/attendees/1", "anonymous", 401), ("DELETE", "/attendees/1", "user", 403),
])
def test_api_attendance_requires_authorization(app, accounts, meetings, method, suffix, role, status):
    """Require a token for check-in and administrator access for manual changes."""
    _, member, _, member_headers = accounts
    headers = member_headers if role == "user" else {}
    body = {"code": "code"} if suffix == "/check-in" else {"username": member.username}
    response = app.test_client().open(f"{BASE}/{meetings[0].id}" + suffix,
                                      method=method, headers=headers, json=body)
    assert response.status_code == status
    assert response.mimetype == "application/problem+json"


@pytest.mark.parametrize("suffix, body", [
    ("/check-in", {"code": ""}),
    ("/check-in", {"code": "submitted-secret", "username": "someone-else"}),
    ("/attendees", {"username": "member@example.com", "role": "admin"}),
])
def test_api_attendance_validation(app, accounts, meetings, suffix, body):
    """Reject invalid fields without allowing check-in identity overrides."""
    _, _, headers, _ = accounts
    response = app.test_client().post(f"{BASE}/{meetings[0].id}" + suffix,
                                      headers=headers, json=body)
    assert response.status_code == 422
    assert response.mimetype == "application/problem+json"
    assert "submitted-secret" not in response.get_data(as_text=True)


@pytest.mark.parametrize("method, suffix", [
    ("GET", "/attendees"), ("POST", "/check-in"), ("POST", "/attendees"),
])
def test_api_attendance_missing_meeting(app, accounts, method, suffix):
    """Report missing meetings consistently across the new attendance endpoints."""
    _, member, headers, _ = accounts
    body = {"code": "code"} if suffix == "/check-in" else {"username": member.username}
    response = app.test_client().open(BASE + "/999" + suffix, method=method,
                                      headers=headers, json=body)
    assert response.status_code == 404
    assert response.mimetype == "application/problem+json"


def test_api_attendance_openapi(app):
    """Document optional read authentication and the attendance request/response shapes."""
    spec = app.test_client().get("/openapi/openapi.json").json
    paths = spec["paths"]
    for path in (BASE, BASE + "/{meeting_id}", BASE + "/{meeting_id}/attendees"):
        assert paths[path]["get"]["security"] == [{}, {"Bearer": []}]
    for suffix, method in (("/check-in", "post"), ("/attendees", "post"),
                           ("/attendees/{attendee_id}", "delete")):
        assert paths[BASE + "/{meeting_id}" + suffix][method]["security"] == [{"Bearer": []}]
    schemas = spec["components"]["schemas"]
    assert set(schemas["AttendeeResponse"]["properties"]) == {"id", "username", "meeting_id"}
    assert schemas["AttendeeListResponse"]["items"]["$ref"] == "#/components/schemas/AttendeeResponse"
    check_in = paths[BASE + "/{meeting_id}/check-in"]["post"]
    request = check_in["requestBody"]["content"]["application/json"]["schema"]["$ref"].rsplit("/", 1)[1]
    assert schemas[request]["properties"]["code"]["writeOnly"] is True
    assert check_in["responses"]["201"]["content"]["application/json"]["schema"]["$ref"] == (
        "#/components/schemas/AttendeeResponse"
    )
