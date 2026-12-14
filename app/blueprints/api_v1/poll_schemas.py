#!/usr/bin/env python
# app/blueprints/api_v1/poll_schemas.py

"""
Project Name: ACM-Meeting-Records
Project Author(s): Ethan Lally (github.com/ethanlally)
Last Modified: 12/14/2026

File Purpose: Request and response schemas for the versioned polls API.
"""

from typing import Annotated

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, RootModel, model_validator

from .schemas import DaytonDateTime


class PollPath(BaseModel):
    """Identify a poll."""
    poll_id: int


class PollQuestionCreateRequest(BaseModel):
    """Define a free-text, single-choice, or multiple-choice question."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, strict=True)

    question_text: str = Field(min_length=1, max_length=500)
    is_free_response: bool = False
    allow_multiple_responses: bool = False
    private_vote: bool = False
    immutable_question: bool = False
    options: list[Annotated[str, Field(min_length=1, max_length=250)]] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_question_type(self) -> "PollQuestionCreateRequest":
        """Require selectable options for choice questions and text-only settings for free text."""
        if self.is_free_response:
            if self.options or self.allow_multiple_responses or self.private_vote:
                raise ValueError("Free-text questions cannot use choice options or settings.")
        elif not self.options:
            raise ValueError("A choice question needs at least one option.")
        return self


class PollCreateRequest(BaseModel):
    """Create a poll with its questions in display order."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: str = Field(min_length=1, max_length=128)
    poll_expires: DaytonDateTime | None = Field(
        default=None,
        description="Optional future deadline. Times without an offset use Dayton time.",
    )
    questions: list[PollQuestionCreateRequest] = Field(min_length=1)


class PollOptionResponse(BaseModel):
    """A selectable option on the ballot."""
    model_config = ConfigDict(from_attributes=True)

    id: int
    option_text: str


class PollQuestionResponse(BaseModel):
    """A question and the information needed to render its ballot."""
    model_config = ConfigDict(from_attributes=True)

    id: int
    question_text: str
    is_free_response: bool
    allow_multiple_responses: bool
    private_vote: bool
    immutable_question: bool
    options: list[PollOptionResponse]


class PollSummaryResponse(BaseModel):
    """Poll identity, title and optional expiration."""
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    poll_expires: DaytonDateTime | None


class PollListResponse(RootModel[list[PollSummaryResponse]]):
    """Polls visible to the authenticated account."""


class PollResponse(PollSummaryResponse):
    """A complete ballot."""
    questions: list[PollQuestionResponse]


class PollOptionResult(PollOptionResponse):
    """Vote count for a choice."""
    votes: int


class PollChoiceResult(BaseModel):
    """Option totals for a choice question."""
    question_id: int
    question_text: str
    options: list[PollOptionResult]


class PollFreeTextResponse(BaseModel):
    """A free-text response displayed on the administrator dashboard."""
    model_config = ConfigDict(from_attributes=True)

    response_text: str
    created_at: DaytonDateTime | None


class PollFreeTextResult(BaseModel):
    """Submitted text for a free-response question."""
    question_id: int
    question_text: str
    free_responses: list[PollFreeTextResponse]


class PollResultsResponse(BaseModel):
    """Question results visible to the authenticated account."""
    poll_id: int
    questions: list[PollChoiceResult | PollFreeTextResult]


class PollChoiceAnswer(BaseModel):
    """The current user's selections for one question."""
    model_config = ConfigDict(extra="forbid", strict=True)

    question_id: int
    option_ids: list[int]


class PollTextAnswer(BaseModel):
    """The current user's answer to one free-text question."""
    model_config = ConfigDict(extra="forbid", strict=True)

    question_id: int
    response_text: str


def _validate_answer(value: object) -> PollChoiceAnswer | PollTextAnswer:
    """Select the answer model first so validation errors point to the submitted fields."""
    if isinstance(value, dict) and "response_text" in value:
        return PollTextAnswer.model_validate(value)
    return PollChoiceAnswer.model_validate(value)


class PollAnswersUpdateRequest(BaseModel):
    """Replace only the supplied answers. Use an empty list to clear a multiple-choice selection."""
    model_config = ConfigDict(extra="forbid")

    answers: list[
        Annotated[PollChoiceAnswer | PollTextAnswer, BeforeValidator(_validate_answer)]
    ] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_unique_questions(self) -> "PollAnswersUpdateRequest":
        """Each question may appear only once in an update."""
        if len({answer.question_id for answer in self.answers}) != len(self.answers):
            raise ValueError("Duplicate question ID.")
        return self


class PollAnswersResponse(BaseModel):
    """The current user's previously submitted answers."""
    poll_id: int
    answers: list[PollChoiceAnswer | PollTextAnswer]
