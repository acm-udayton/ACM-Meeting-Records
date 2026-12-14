#!/usr/bin/env python
# tests/blueprints/test_api_v1_users.py

"""
Project Name: ACM-Meeting-Records
Project Author(s): Ethan Lally (github.com/ethanlally)
Last Modified: 12/14/2026

File Purpose: API tests for user administration.
"""

from datetime import datetime

import pytest
from flask_jwt_extended import create_access_token

from app.extensions import db
from app.models import Attendees, Meetings, RecoveryCodes, Users

BASE = "/api/v1/users"
PASSWORD = {"password": "new-password", "confirm_password": "new-password"}


@pytest.fixture
def accounts(app):
    app.config.update(
        WTF_CSRF_ENABLED=True, JWT_SECRET_KEY="admin-users-test-key-longer-than-32-bytes",
    )
    admin = Users(username="administrator", password="unused", role="admin", activated=True)
    member = Users(
        username="member", password="unused", role="user", activated=True, joined="FA 2025",
    )
    db.session.add_all([admin, member])
    db.session.commit()
    headers = [{"Authorization": f"Bearer {create_access_token(identity=str(user.id))}"}
               for user in (admin, member)]
    return admin, member, *headers


def test_users_overview(app, accounts):
    admin, member, headers, _ = accounts
    client = app.test_client()
    meetings = [
        Meetings(title="Planning", description="Agenda", host=admin.username, state="ended",
                 event_start=datetime(2026, 7, 1, 13), admin_only=False),
        Meetings(title="Officers", description="Agenda", host=admin.username, state="ended",
                 event_start=datetime(2026, 11, 28, 18), admin_only=True),
    ]
    db.session.add_all(meetings)
    db.session.flush()
    # Older public meetings and accounts can have unset visibility and MFA flags.
    meetings[0].admin_only = None
    member.mfa_active = None
    db.session.add_all(Attendees(username=member.username, meeting=m.id) for m in meetings)
    # Older meetings may have duplicate check-ins for the same member.
    db.session.add(Attendees(username=member.username, meeting=meetings[0].id))
    db.session.commit()
    overview = client.get(BASE, headers=headers)
    assert overview.status_code == 200
    assert overview.json["total_meetings"] == 2
    assert overview.json["most_recent_meeting_date"] == "2026-07-01T13:00:00-04:00"
    assert overview.json["active_user_count"] == 2
    staff, attendee = overview.json["users"]
    assert staff["id"] == admin.id
    assert staff["meetings_attended"] == 0 and staff["last_checkin"] is None
    assert attendee == {
        "id": member.id, "username": "member", "role": "user", "activated": True,
        "start_semester": "FA 2025", "grad_semester": None, "mfa_active": False,
        "meetings_attended": 2, "last_checkin": "2026-11-28T18:00:00-05:00",
    }
    filtered = client.get(BASE, headers=headers, query_string={"since": "2026-11-28"})
    assert filtered.json == {**overview.json, "total_meetings": 1}
    assert client.get(BASE + "?since=bad-date", headers=headers).status_code == 422

    db.session.add(Attendees(username=admin.username, meeting=meetings[0].id))
    db.session.commit()
    staff = client.get(BASE, headers=headers).json["users"][0]
    assert staff["meetings_attended"] == 1
    assert staff["last_checkin"] == "2026-07-01T13:00:00-04:00"


def test_admin_changes_role_and_activation(app, accounts):
    admin, member, headers, member_headers = accounts
    client = app.test_client()
    target = f"{BASE}/{member.id}"
    role_url = target + "/role"
    for _ in range(2):
        promoted = client.put(role_url, headers=headers, json={"role": "admin"})
        assert promoted.status_code == 200
        assert promoted.json == {
            "id": member.id, "username": "member", "role": "admin", "activated": True,
        }
    assert client.get(BASE, headers=member_headers).status_code == 200
    demoted = client.put(role_url, headers=headers, json={"role": "user"})
    assert demoted.json["role"] == "user"
    assert client.get(BASE, headers=member_headers).status_code == 403
    own_role = client.put(f"{BASE}/{admin.id}/role", headers=headers, json={"role": "user"})
    assert own_role.status_code == 409
    own_activation = client.put(
        f"{BASE}/{admin.id}/activation", headers=headers, json={"activated": False},
    )
    assert own_activation.status_code == 409
    assert client.get(BASE, headers=headers).status_code == 200
    assert client.put(role_url, headers=headers, json={"role": "invalid"}).status_code == 422

    for active in (False, False, True):
        updated = client.put(target + "/activation", headers=headers, json={"activated": active})
        assert updated.status_code == 200
        assert updated.json["activated"] is active
        profile = client.get("/api/v1/accounts/me", headers=member_headers)
        assert profile.status_code == (200 if active else 401)


def test_admin_resets_password(app, accounts):
    _, member, headers, _ = accounts
    client = app.test_client()
    url = f"{BASE}/{member.id}/password"
    invalid = client.put(url, headers=headers, json={**PASSWORD, "confirm_password": "different"})
    assert invalid.status_code == 422
    assert invalid.mimetype == "application/problem+json"
    updated = client.put(url, headers=headers, json=PASSWORD)
    assert updated.status_code == 204
    assert updated.data == b""
    login = client.post("/api/v1/jwt/login/", json={
        "username": member.username, "password": PASSWORD["password"],
    })
    assert login.status_code == 200
    assert "access_token" in login.json


def test_admin_resets_mfa_and_recovery_codes(app, accounts):
    _, member, headers, member_headers = accounts
    client = app.test_client()
    member.mfa_active = member.totp_active = True
    member.generate_totp_secret()
    url = f"{BASE}/{member.id}/mfa"
    # The second reset covers older disabled accounts that still have recovery codes.
    for _ in range(2):
        db.session.add(RecoveryCodes(user_id=member.id, code_hash="unused"))
        db.session.commit()
        assert client.delete(url, headers=headers).status_code == 204
        profile = client.get("/api/v1/accounts/me", headers=member_headers).json
        assert not profile["mfa_active"] and not profile["totp_active"]
        assert profile["recovery_codes_remaining"] == 0
    assert client.delete(url, headers=headers).status_code == 204


def test_user_management_permissions_and_missing_targets(app, accounts):
    _, member, headers, member_headers = accounts
    client = app.test_client()
    assert client.get(BASE).status_code == 401
    assert client.get(BASE, headers=member_headers).status_code == 403
    for method, resource, body in [
        ("PUT", "role", {"role": "admin"}), ("PUT", "activation", {"activated": False}),
        ("PUT", "password", PASSWORD), ("DELETE", "mfa", None),
    ]:
        url = f"{BASE}/{member.id}/{resource}"
        for auth, status in [({}, 401), (member_headers, 403)]:
            denied = client.open(url, method=method, headers=auth, json=body)
            assert denied.status_code == status
            assert denied.mimetype == "application/problem+json"
        missing = client.open(f"{BASE}/999/{resource}", method=method, headers=headers, json=body)
        assert missing.status_code == 404
        assert missing.mimetype == "application/problem+json"
