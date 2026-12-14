#!/usr/bin/env python
# tests/blueprints/test_api_v1_meeting_materials.py

"""
Project Name: ACM-Meeting-Records
Project Author(s): Ethan Lally (github.com/ethanlally)
Last Modified: 12/14/2026

File Purpose: API contracts for meeting minutes and attachments.
"""

from io import BytesIO
from unittest.mock import patch

import pytest
from flask_jwt_extended import create_access_token

from app.extensions import db
from app.models import Meetings, Minutes, Users

BASE = "/api/v1/meetings"


@pytest.fixture
def materials(app, tmp_path):
    """Provide isolated uploads, two meetings and their API client."""
    app.config.update(UPLOAD_FOLDER=str(tmp_path), WTF_CSRF_ENABLED=True,
                      JWT_SECRET_KEY="materials-test-secret-at-least-32-bytes")
    admin = Users(username="editor", password="unused", role="admin", activated=True)
    member = Users(username="member", password="unused", role="user", activated=True)
    meetings = [Meetings(title="Meeting", description="Description", host="Host",
                         state="ended", admin_only=private) for private in (False, True)]
    db.session.add_all([admin, member, *meetings])
    db.session.commit()
    headers = [{"Authorization": f"Bearer {create_access_token(identity=str(user.id))}"}
               for user in (admin, member)]
    return app.test_client(), meetings[0].id, meetings[1].id, *headers


def test_minutes_write_and_read(materials):
    client, public, private, admin, member = materials
    url = f"{BASE}/{public}/minutes"
    assert client.get(url).json == []
    created = client.post(url, headers=admin, json={"notes": "Draft minutes"})
    assert created.status_code == 201
    entry = created.json
    assert entry == {"id": entry["id"], "meeting_id": public, "username_by": "editor",
                     "notes": "Draft minutes"}
    item = f"{url}/{entry['id']}"
    update = {"notes": "Approved minutes"}
    assert client.put(f"{BASE}/{private}/minutes/{entry['id']}", headers=admin,
                      json=update).status_code == 404
    assert client.put(item, headers=member, json=update).status_code == 403
    updated = client.put(item, headers=admin, json=update)
    assert updated.status_code == 200
    assert updated.json == {**entry, **update}
    assert client.get(url).json == [updated.json]
    cleared = client.put(item, headers=admin, json={"notes": ""})
    assert cleared.status_code == 200
    assert cleared.json["notes"] == ""


def test_full_minutes_editor_list_preserves_notes(materials):
    client, public, _, admin, _ = materials
    entry = Minutes(meeting=public, notes="Original", username_by="a" * 250)
    db.session.add(entry)
    db.session.commit()
    url = f"{BASE}/{public}/minutes"
    response = client.put(f"{url}/{entry.id}", headers=admin, json={"notes": "Updated"})
    assert response.status_code == 409
    assert client.get(url).json[0]["notes"] == "Original"


def test_private_minutes_and_input_errors(materials):
    client, _, private, admin, member = materials
    url = f"{BASE}/{private}/minutes"
    body = {"notes": "Closed session"}
    assert client.post(url, headers=member, json=body).status_code == 403
    assert client.post(url, headers=admin, json={"notes": 14}).status_code == 422
    created = client.post(url, headers=admin, json=body)
    assert created.status_code == 201
    assert client.get(url, headers=admin).json == [created.json]
    assert client.get(url, headers=member).status_code == 404
    assert client.get(url).status_code == 404


def upload(client, url, headers, content=b"public file", filename="agenda.txt"):
    """Send the same multipart request a frontend would use."""
    return client.post(url, headers=headers, data={"file": (BytesIO(content), filename)})


def test_attachment_upload_download_and_delete(materials):
    client, public, private, admin, member = materials
    url = f"{BASE}/{public}/attachments"
    assert client.get(url).json == []
    assert upload(client, url, member).status_code == 403
    created = upload(client, url, admin)
    assert created.status_code == 201
    attachment = created.json
    assert attachment == {"id": attachment["id"], "meeting_id": public, "filename": "agenda.txt"}
    assert upload(client, url, admin, b"replacement").status_code == 409
    assert client.get(url).json == [attachment]

    item = f"{url}/{attachment['id']}"
    other = f"{BASE}/{private}/attachments/{attachment['id']}"
    assert client.get(other + "/download", headers=admin).status_code == 404
    assert client.delete(other, headers=admin).status_code == 404
    assert client.delete(item, headers=member).status_code == 403
    downloaded = client.get(item + "/download")
    assert downloaded.status_code == 200
    assert downloaded.data == b"public file"
    assert downloaded.headers["Content-Disposition"].startswith("attachment;")
    assert "agenda.txt" in downloaded.headers["Content-Disposition"]
    deleted = client.delete(item, headers=admin)
    assert deleted.status_code == 204
    assert deleted.data == b""
    assert client.get(url).json == []
    assert client.get(item + "/download").status_code == 404


def test_attachment_reupload_after_cleanup_failure(materials, tmp_path):
    client, public, _, admin, _ = materials
    url = f"{BASE}/{public}/attachments"
    name = "概要.pdf"
    created = upload(client, url, admin, filename=name)
    assert created.json["filename"] == name
    with patch("pathlib.Path.unlink", side_effect=PermissionError):
        assert client.delete(f"{url}/{created.json['id']}", headers=admin).status_code == 204
    new = upload(client, url, admin, content=b"new", filename=name)
    assert new.status_code == 201
    assert new.json["filename"] == name
    assert (tmp_path / f"meeting-{public}-{name}").read_bytes() == b"public file"
    assert client.get(f"{url}/{new.json['id']}/download").data == b"new"
    assert client.get(f"/uploads/meeting-{public}-{name}").data == b"new"


def test_private_attachment_visibility(materials):
    client, public, private, admin, member = materials
    public_url = f"{BASE}/{public}/attachments"
    url = f"{BASE}/{private}/attachments"
    public_file = upload(client, public_url, admin)
    private_file = upload(client, url, admin, b"private file")
    assert public_file.status_code == private_file.status_code == 201
    download = f"{url}/{private_file.json['id']}/download"
    assert client.get(download).status_code == 404
    assert client.get(download, headers=member).status_code == 404
    assert client.get(url).status_code == 404
    assert client.get(url, headers=admin).json == [private_file.json]
    assert client.get(download, headers=admin).data == b"private file"
    assert client.get(f"{public_url}/{public_file.json['id']}/download").data == b"public file"


def test_attachment_upload_validation(materials):
    client, public, _, admin, _ = materials
    url = f"{BASE}/{public}/attachments"
    for response in (client.post(url, headers=admin, data={}),
                     upload(client, url, admin, filename="agenda.bin")):
        assert response.status_code == 422
        assert response.mimetype == "application/problem+json"
    assert client.get(url).json == []


def test_attachment_openapi(app):
    spec = app.test_client().get("/openapi/openapi.json").json
    paths = spec["paths"]
    base = BASE + "/{meeting_id}/attachments"
    upload_request = paths[base]["post"]["requestBody"]["content"]["multipart/form-data"]
    name = upload_request["schema"]["$ref"].rsplit("/", 1)[1]
    assert spec["components"]["schemas"][name]["properties"]["file"]["format"] == "binary"
    download = paths[base + "/{attachment_id}/download"]["get"]
    assert download["security"] == [{}, {"Bearer": []}]
    response = download["responses"]["200"]["content"]["application/octet-stream"]
    assert response["schema"]["format"] == "binary"
