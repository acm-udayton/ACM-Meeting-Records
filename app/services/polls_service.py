#!/usr/bin/env python
# app/services/polls_service.py

"""
Project Name: ACM-Meeting-Records
Project Author(s): Joseph Lefkovitz (github.com/lefkovitz)
Last Modified: 12/14/2026

File Purpose: Polls service for the project.
"""

# Standard library imports.
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from operator import attrgetter

# Third-party imports.
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import selectinload

# Local application imports.
from app.extensions import db
from app.models import Poll, PollFreeResponse, PollOption, PollQuestion, PollVoter
from app.services.main_service import MainResultStatus, handle_frq, handle_mcq
from app.utils import dayton_now


class PollResultStatus(str, Enum):
    """Granular outcomes for poll operations."""

    SUCCESS = "success"
    INVALID_POLL_EXPIRATION = "invalid_poll_expiration"
    POLL_NOT_FOUND = "poll_not_found"
    POLL_EXPIRED = "poll_expired"
    INVALID_ANSWER = "invalid_answer"
    IMMUTABLE_ANSWER = "immutable_answer"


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
        query = query.filter(Poll.poll_expires.is_(None) | (Poll.poll_expires > dayton_now()))
    return query


def get_visible_polls(is_admin: bool) -> list[Poll]:
    """List visible polls in creation order."""
    return _visible_polls_query(is_admin).order_by(Poll.id).all()


def get_visible_poll(poll_id: int, is_admin: bool) -> Poll | None:
    """Return one visible poll, or None when missing or expired for the caller."""
    return _visible_polls_query(is_admin).filter_by(id=poll_id).first()


def get_poll_questions(poll: Poll, *, include_responses: bool = False) -> list[PollQuestion]:
    """Load ordered ballot questions and their options in batches."""
    query = PollQuestion.query.filter_by(poll_id=poll.id).options(
        selectinload(PollQuestion.options)
    )
    if include_responses:
        query = query.options(selectinload(PollQuestion.free_responses))
    return query.order_by(PollQuestion.id).all()


def get_poll_results(poll: Poll, is_admin: bool) -> dict:
    """Return visible option totals and administrator-only written responses."""
    questions = []
    for question in get_poll_questions(poll, include_responses=is_admin):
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


def _valid_poll_answer(question: PollQuestion | None, answer: dict) -> bool:
    """Check the answer type, selection count and option ownership against this ballot."""
    if question is None:
        return False
    if question.is_free_response:
        return bool(answer.get("response_text", "").strip())

    option_ids = answer.get("option_ids")
    if option_ids is None or (not question.allow_multiple_responses and len(option_ids) != 1):
        return False
    choices = set(option_ids)
    return len(choices) == len(option_ids) and choices.issubset(o.id for o in question.options)


def update_poll_answers(poll_id: int, user_id: int, answers: list[dict]) -> PollOperationResult:
    """Save only the submitted answers, committing votes and totals together."""
    poll = db.session.get(Poll, poll_id, with_for_update=True)
    if poll is None:
        return PollOperationResult(statuses=(PollResultStatus.POLL_NOT_FOUND,))
    if poll.poll_expires and poll.poll_expires <= dayton_now():
        return PollOperationResult(statuses=(PollResultStatus.POLL_EXPIRED,))

    questions = {question.id: question for question in get_poll_questions(poll)}
    for answer in answers:
        question = questions.get(answer["question_id"])
        if not _valid_poll_answer(question, answer):
            return PollOperationResult(statuses=(PollResultStatus.INVALID_ANSWER,))
        # A blank form field is ignored, but an explicit empty selection requests a clear.
        if question.immutable_question and answer.get("option_ids") == []:
            if PollVoter.query.filter_by(question_id=question.id, user_id=user_id).first():
                return PollOperationResult(statuses=(PollResultStatus.IMMUTABLE_ANSWER,))

    try:
        for answer in answers:
            question_id = answer["question_id"]
            if "response_text" in answer:
                result = handle_frq(user_id, question_id, answer["response_text"])
            else:
                result = handle_mcq(user_id, question_id, answer["option_ids"])
            if MainResultStatus.SUCCESS not in result.statuses:
                db.session.rollback()
                status = PollResultStatus.INVALID_ANSWER
                if result.statuses[0] in (
                    MainResultStatus.IMMUTABLE_RESPONSE, MainResultStatus.IMMUTABLE_RESPONSES,
                ):
                    status = PollResultStatus.IMMUTABLE_ANSWER
                return PollOperationResult(statuses=(status,))
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        raise

    return PollOperationResult(statuses=(PollResultStatus.SUCCESS,), poll=poll)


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
    if poll_expires is not None and poll_expires <= dayton_now():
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
