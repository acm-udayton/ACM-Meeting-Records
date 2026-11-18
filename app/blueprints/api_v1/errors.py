#!/usr/bin/env python
# app/blueprints/api_v1/errors.py

"""
Project Name: ACM-Meeting-Records
Project Author(s): Ethan Lally (github.com/ethanlally)
Last Modified: 11/18/2026

File Purpose: Problem Details responses for the versioned API.
"""

from flask import current_app, request
from pydantic import BaseModel, Field, ValidationError
from werkzeug.datastructures import WWWAuthenticate
from werkzeug.exceptions import HTTPException, Unauthorized

API_V1_PREFIX = "/api/v1"
PROBLEM_MEDIA_TYPE = "application/problem+json"


class ProblemDetails(BaseModel):
    """RFC 9457 error body, with validation codes keyed by JSON Pointer."""

    type: str = "about:blank"
    title: str
    status: int = Field(ge=400, le=599)
    detail: str
    errors: dict[str, list[str]] | None = None


def problem_response(description: str) -> dict:
    """Describe a Problem Details response in the OpenAPI specification."""
    return {
        "description": description,
        "content": {PROBLEM_MEDIA_TYPE: {"schema": ProblemDetails.model_json_schema()}},
    }


def is_api_v1_request() -> bool:
    """Match the version namespace without including paths such as /api/v10."""
    return request.path == API_V1_PREFIX or request.path.startswith(API_V1_PREFIX + "/")


def http_error_response(error: HTTPException):
    """Represent v1 HTTP failures as problems while preserving protocol headers."""
    if not is_api_v1_request() or error.code is None or error.code < 400:
        return error

    problem = ProblemDetails(
        title=error.name,
        status=error.code,
        detail=(
            "An unexpected server error occurred."
            if error.code >= 500 else str(error.description)
        ),
    )
    response = error.get_response()
    response.set_data(problem.model_dump_json(exclude_none=True))
    response.mimetype = PROBLEM_MEDIA_TYPE
    return response


def validation_error_response(error: ValidationError):
    """Return field locations and validation codes without echoing submitted values."""
    errors: dict[str, list[str]] = {}
    for issue in error.errors(include_input=False, include_context=False, include_url=False):
        # RFC 6901 escapes field names; an empty location refers to the whole input.
        pointer = "".join(
            "/" + str(part).replace("~", "~0").replace("/", "~1")
            for part in issue["loc"]
        )
        errors.setdefault(pointer, []).append(issue["type"])

    problem = ProblemDetails(
        title="Unprocessable Entity",
        status=422,
        detail="Request validation failed.",
        errors=errors,
    )
    return current_app.response_class(
        problem.model_dump_json(exclude_none=True),
        status=422,
        mimetype=PROBLEM_MEDIA_TYPE,
    )


def authentication_error_response(_error):
    """Represent JWT authentication failures using the versioned API error contract."""
    return http_error_response(Unauthorized(
        description="A valid access token for an active account is required.",
        www_authenticate=WWWAuthenticate("Bearer"),
    ))
