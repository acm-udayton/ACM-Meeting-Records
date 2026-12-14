#!/usr/bin/env python
# tests/blueprints/test_api_v1_polls.py

"""
Project Name: ACM-Meeting-Records
Project Author(s): Ethan Lally (github.com/ethanlally)
Last Modified: 12/14/2026

File Purpose: API contracts for poll management, results and personal responses.
"""

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from flask_jwt_extended import create_access_token

from app.extensions import db
from app.models import Poll, PollFreeResponse, PollOption, PollVoter, Users

BASE = "/api/v1/polls"
BALLOT = {
    "title": "Next meeting",
    "questions": [
        {"question_text": "Days?", "options": ["Mon", "Fri"], "allow_multiple_responses": True},
        {"question_text": "Private vote?", "options": ["Yes", "No"], "private_vote": True},
        {"question_text": "Comments?", "is_free_response": True, "immutable_question": True},
    ],
}


@pytest.fixture
def access(app):
    app.config.update(
        WTF_CSRF_ENABLED=True, JWT_SECRET_KEY="polls-api-test-key-longer-than-32-bytes",
    )
    admin = Users(username="organizer", password="unused", role="admin", activated=True)
    member = Users(username="member", password="unused", role="user", activated=True)
    db.session.add_all([admin, member])
    db.session.commit()
    headers = [{"Authorization": f"Bearer {create_access_token(identity=str(user.id))}"}
               for user in (admin, member)]
    return app.test_client(use_cookies=False), *headers


def test_poll_management(access):
    client, admin, member = access
    year = datetime.now().year + 1
    created = client.post(BASE, headers=admin, json={
        **BALLOT, "poll_expires": f"{year}-07-15T16:30:00Z",
    })
    assert created.status_code == 201
    poll = created.json
    url = f"{BASE}/{poll['id']}"
    summary = {
        "id": poll["id"], "title": BALLOT["title"], "poll_expires": f"{year}-07-15T12:30:00-04:00",
    }
    assert client.get(BASE, headers=member).json == [summary]
    assert client.get(url, headers=member).json == poll
    public, private, free = poll["questions"]
    assert public["allow_multiple_responses"] and private["private_vote"]
    assert free["is_free_response"] and free["immutable_question"] and free["options"] == []
    assert [option["option_text"] for option in private["options"]] == ["Yes", "No"]
    assert all(set(option) == {"id", "option_text"} for option in private["options"])
    own = client.get(url + "/responses/me", headers=member)
    assert own.json == {"poll_id": poll["id"], "answers": []}
    assert client.delete(url, headers=member).status_code == 403
    assert client.delete(url, headers=admin).status_code == 204
    assert client.get(url, headers=admin).status_code == 404
    assert client.get(BASE, headers=admin).json == []


def test_poll_creation_validation(access):
    client, admin, member = access
    assert client.post(BASE, headers=member, json=BALLOT).status_code == 403
    for changes in (
        {"title": " "}, {"poll_expires": "2000-01-01T09:00:00"}, {"questions": []},
        {"questions": [{"question_text": "Choice with no options"}]},
        {"questions": [{**BALLOT["questions"][0], "private_vote": "false"}]},
        {"questions": [{"question_text": "Free text", "is_free_response": True, "options": ["A"]}]},
    ):
        response = client.post(BASE, headers=admin, json={**BALLOT, **changes})
        assert response.status_code == 422
        assert response.mimetype == "application/problem+json"
    assert client.get(BASE, headers=admin).json == []


def test_poll_results_and_personal_answers(access):
    client, admin, member = access
    poll = client.post(BASE, headers=admin, json=BALLOT).json
    poll_id = poll["id"]
    public, private, free = poll["questions"]
    member_id = Users.query.filter_by(username="member").one().id
    selected = public["options"][0]["id"]
    db.session.get(PollOption, selected).votes = 1
    db.session.get(PollOption, private["options"][0]["id"]).votes = 1
    db.session.add_all([
        # Older voter records identify their poll through the question.
        PollVoter(user_id=member_id, question_id=public["id"], option_id=selected),
        PollFreeResponse(user_id=member_id, question_id=free["id"], response_text="More workshops",
                         created_at=datetime(2026, 1, 15, 9)),
    ])
    db.session.commit()

    url = f"{BASE}/{poll_id}"
    results = client.get(url + "/results", headers=member)
    assert results.status_code == 200
    assert results.json == {"poll_id": poll_id, "questions": [{
        "question_id": public["id"], "question_text": "Days?", "options": [
            {**public["options"][0], "votes": 1}, {**public["options"][1], "votes": 0},
        ],
    }]}
    all_results = client.get(url + "/results", headers=admin).json["questions"]
    assert [row["question_id"] for row in all_results] == [public["id"], private["id"], free["id"]]
    assert all_results[1]["options"][0]["votes"] == 1
    assert all_results[2]["free_responses"] == [
        {"response_text": "More workshops", "created_at": "2026-01-15T09:00:00-05:00"},
    ]
    own = url + "/responses/me"
    assert client.get(own, headers=member).json == {"poll_id": poll_id, "answers": [
        {"question_id": public["id"], "option_ids": [selected]},
        {"question_id": free["id"], "response_text": "More workshops"},
    ]}
    assert client.get(own, headers=admin).json == {"poll_id": poll_id, "answers": []}


def test_patch_poll_answers(access):
    client, admin, member = access
    poll = client.post(BASE, headers=admin, json=BALLOT).json
    url = f"{BASE}/{poll['id']}"
    own = url + "/responses/me"
    multiple, single, free = poll["questions"]
    answers = [
        {"question_id": multiple["id"], "option_ids": [o["id"] for o in multiple["options"]]},
        {"question_id": single["id"], "option_ids": [single["options"][0]["id"]]},
        {"question_id": free["id"], "response_text": "More workshops"},
    ]
    dayton = ZoneInfo("America/New_York")
    before = datetime.now(dayton).replace(microsecond=0)
    for submitted in (answers, answers, [answers[2]]):
        response = client.patch(own, headers=member, json={"answers": submitted})
        assert response.status_code == 200
        assert response.json == {"poll_id": poll["id"], "answers": answers}
    results = client.get(url + "/results", headers=admin).json["questions"]
    assert [o["votes"] for o in results[0]["options"]] == [1, 1]
    (written,) = results[2]["free_responses"]
    created = datetime.fromisoformat(written["created_at"])
    assert before <= created <= datetime.now(dayton)
    assert created.utcoffset() == created.astimezone(dayton).utcoffset()

    clear = {"question_id": multiple["id"], "option_ids": []}
    change = {"question_id": single["id"], "option_ids": [single["options"][1]["id"]]}
    updated = client.patch(own, headers=member, json={"answers": [clear, change]})
    assert updated.json == {"poll_id": poll["id"], "answers": [change, answers[2]]}
    assert client.get(own, headers=member).json == updated.json
    results = client.get(url + "/results", headers=admin).json["questions"]
    assert [o["votes"] for o in results[0]["options"]] == [0, 0]
    assert [o["votes"] for o in results[1]["options"]] == [0, 1]


def test_invalid_poll_answers_leave_no_votes(access):
    client, admin, member = access
    poll = client.post(BASE, headers=admin, json=BALLOT).json
    other = client.post(BASE, headers=admin, json=BALLOT).json["questions"][2]
    url = f"{BASE}/{poll['id']}"
    own = url + "/responses/me"
    multiple, single, free = poll["questions"]
    choice = multiple["options"][0]["id"]
    valid = {"question_id": multiple["id"], "option_ids": [choice]}
    bad_type = {"answers": [{**valid, "option_ids": [str(choice)]}]}
    response = client.patch(own, headers=member, json=bad_type)
    assert response.status_code == 422
    assert response.json["errors"] == {"/answers/0/option_ids/0": ["int_type"]}
    for answers in (
        [valid, valid],
        [{**valid, "option_ids": [choice, choice]}],
        [{**valid, "response_text": "Both"}],
        [valid, {"question_id": other["id"], "response_text": "Another poll"}],
        [valid, {"question_id": single["id"], "option_ids": [choice]}],
        [valid, {"question_id": single["id"], "option_ids": [o["id"] for o in single["options"]]}],
        [valid, {"question_id": single["id"], "response_text": "Yes"}],
        [valid, {"question_id": free["id"], "response_text": "  "}],
    ):
        response = client.patch(own, headers=member, json={"answers": answers})
        assert response.status_code == 422
        assert response.mimetype == "application/problem+json"
    assert client.get(own, headers=member).json["answers"] == []
    results = client.get(url + "/results", headers=member).json["questions"]
    assert [o["votes"] for o in results[0]["options"]] == [0, 0]


def test_immutable_poll_answer_conflicts_are_atomic(access):
    client, admin, member = access
    days, private, comments = BALLOT["questions"]
    poll = client.post(BASE, headers=admin, json={
        **BALLOT, "questions": [{**days, "immutable_question": True}, private, comments],
    }).json
    url = f"{BASE}/{poll['id']}"
    own = url + "/responses/me"
    multiple, single, free = poll["questions"]
    selected = {"question_id": multiple["id"], "option_ids": [multiple["options"][0]["id"]]}
    text = {"question_id": free["id"], "response_text": "Original"}
    saved = client.patch(own, headers=member, json={"answers": [selected, text]})
    assert saved.status_code == 200
    valid = {"question_id": single["id"], "option_ids": [single["options"][0]["id"]]}
    for conflict in ({**selected, "option_ids": []}, {**text, "response_text": "Changed"}):
        response = client.patch(own, headers=member, json={"answers": [valid, conflict]})
        assert response.status_code == 409
        assert response.mimetype == "application/problem+json"
    assert client.get(own, headers=member).json == saved.json
    results = client.get(url + "/results", headers=admin).json["questions"]
    assert [o["votes"] for o in results[1]["options"]] == [0, 0]


def test_expired_poll_visibility_and_authentication(access):
    client, admin, member = access
    expired = Poll(title="Archived", poll_expires=datetime(2020, 1, 1, 12))
    db.session.add(expired)
    db.session.commit()
    url = f"{BASE}/{expired.id}"
    assert client.get(BASE).status_code == 401
    assert client.get(BASE, headers=member).json == []
    assert client.get(BASE, headers=admin).json[0]["id"] == expired.id
    for suffix in ("", "/results", "/responses/me"):
        assert client.get(url + suffix).status_code == 401
        assert client.get(url + suffix, headers=member).status_code == 404
        assert client.get(url + suffix, headers=admin).status_code == 200

    own = url + "/responses/me"
    body = {"answers": [{"question_id": 1, "response_text": "Too late"}]}
    assert client.patch(own, json=body).status_code == 401
    assert client.patch(own, headers=member, json=body).status_code == 404
    assert client.patch(own, headers=admin, json=body).status_code == 409
    missing = f"{BASE}/{expired.id + 1}/responses/me"
    assert client.patch(missing, headers=member, json=body).status_code == 404
