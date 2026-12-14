#!/usr/bin/env python
# app/services/polls_service.py

"""
Project Name: ACM-Meeting-Records
Project Author(s): Joseph Lefkovitz (github.com/lefkovitz)
Last Modified: 12/3/2026

File Purpose: Polls service for the project.
"""

# Standard library imports.
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from operator import attrgetter
from zoneinfo import ZoneInfo

# Local application imports.
from app.extensions import db
from app.models import Poll, PollFreeResponse, PollOption, PollQuestion, PollVoter


class PollResultStatus(str, Enum):
    """Granular outcomes for poll operations."""

    SUCCESS = "success"
    INVALID_POLL_EXPIRATION = "invalid_poll_expiration"
    POLL_NOT_FOUND = "poll_not_found"


@dataclass(slots=True)
class PollsListViewData:
    """Data required to render the polls management page."""

    polls: list[Poll]
    voted_questions: set[int]


@dataclass(slots=True)
class PollOperationResult:
    """Outcome for poll operations that mutate state."""

    statuses: tuple[PollResultStatus, ...]
    poll: Poll | None = None


def _visible_polls_query(is_admin: bool):
    """Administrators can manage expired polls; members can view open polls."""
    query = Poll.query
    if not is_admin:
        now = datetime.now(ZoneInfo("America/New_York")).replace(tzinfo=None)
        query = query.filter(Poll.poll_expires.is_(None) | (Poll.poll_expires > now))
    return query


def get_visible_polls(is_admin: bool) -> list[Poll]:
    """List visible polls in creation order."""
    return _visible_polls_query(is_admin).order_by(Poll.id).all()


def get_visible_poll(poll_id: int, is_admin: bool) -> Poll | None:
    """Return one visible poll, or None when missing or expired for the caller."""
    return _visible_polls_query(is_admin).filter_by(id=poll_id).first()


def get_poll_results(poll: Poll, is_admin: bool) -> dict:
    """Return visible option totals and administrator-only written responses."""
    questions = []
    for question in sorted(poll.questions, key=attrgetter("id")):
        if not is_admin and (question.private_vote or question.is_free_response):
            continue

        result = {"question_id": question.id, "question_text": question.question_text}
        if question.is_free_response:
            result["free_responses"] = sorted(question.free_responses, key=attrgetter("id"))
        else:
            result["options"] = sorted(question.options, key=attrgetter("id"))
        questions.append(result)

    return {"poll_id": poll.id, "questions": questions}


def get_poll_answers(poll: Poll, user_id: int) -> dict:
    """Read this member's ballot using question ownership, including older votes without poll_id."""
    questions = PollQuestion.query.with_entities(PollQuestion.id).filter_by(poll_id=poll.id)
    choices = (
        db.session.query(PollVoter.question_id, PollVoter.option_id)
        .join(PollOption, PollVoter.option_id == PollOption.id)
        .filter(PollVoter.user_id == user_id, PollOption.question_id == PollVoter.question_id,
                PollVoter.question_id.in_(questions.filter_by(is_free_response=False)))
        .distinct().order_by(PollVoter.option_id)
    )
    answers = {}
    for question_id, option_id in choices:
        if question_id not in answers:
            answers[question_id] = {"question_id": question_id, "option_ids": []}
        answers[question_id]["option_ids"].append(option_id)

    written = PollFreeResponse.query.filter_by(user_id=user_id).filter(
        PollFreeResponse.question_id.in_(questions.filter_by(is_free_response=True))
    )
    for response in written:
        answers[response.question_id] = {
            "question_id": response.question_id, "response_text": response.response_text,
        }
    return {"poll_id": poll.id, "answers": [answers[key] for key in sorted(answers)]}


def get_polls_list_data(user_id: int | None) -> PollsListViewData:
    """Return the data needed to render the poll management page."""
    all_polls = Poll.query.all()
    voted_questions: set[int] = set()

    if user_id is not None:
        voter_records = PollVoter.query.filter_by(user_id=user_id).all()
        voted_questions = {voter.question_id for voter in voter_records}

    return PollsListViewData(polls=all_polls, voted_questions=voted_questions)


def create_poll(
    title: str,
    poll_expires: datetime | None,
    questions: list[dict[str, object]],
) -> PollOperationResult:
    """Create a new poll and its nested questions/options."""
    now = datetime.now(ZoneInfo("America/New_York")).replace(tzinfo=None)
    if poll_expires is not None and poll_expires <= now:
        return PollOperationResult(statuses=(PollResultStatus.INVALID_POLL_EXPIRATION,))

    poll = Poll()
    poll.title = title
    poll.poll_expires = poll_expires
    db.session.add(poll)
    db.session.flush()

    for question_data in questions:
        is_frq = bool(question_data.get("is_free_response", False))
        question = PollQuestion()
        question.poll_id = poll.id
        question.question_text = str(question_data["question_text"])
        question.is_free_response = is_frq
        question.allow_multiple_responses = (
            bool(question_data.get("allow_multiple_responses", False))
            if not is_frq
            else False
        )
        question.private_vote = bool(question_data.get("private_vote", False))
        question.immutable_question = bool(question_data.get("immutable_question", False))
        db.session.add(question)
        db.session.flush()

        if not is_frq:
            option_texts = question_data.get("options", [])
            if isinstance(option_texts, list):
                for option_text in option_texts:
                    option = PollOption()
                    option.question_id = question.id
                    option.option_text = str(option_text)
                    db.session.add(option)

    db.session.commit()
    return PollOperationResult(statuses=(PollResultStatus.SUCCESS,), poll=poll)


def delete_poll(poll_id: int) -> PollOperationResult:
    """Delete a poll if it exists."""
    poll = db.session.get(Poll, poll_id)
    if poll is None:
        return PollOperationResult(statuses=(PollResultStatus.POLL_NOT_FOUND,))

    db.session.delete(poll)
    db.session.commit()
    return PollOperationResult(statuses=(PollResultStatus.SUCCESS,), poll=poll)
