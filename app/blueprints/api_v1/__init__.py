#!/usr/bin/env python
# app/blueprints/api_v1/__init__.py

"""
Project Name: ACM-Meeting-Records
Project Author(s): Ethan Lally (github.com/ethanlally)
Last Modified: 11/1/2026

File Purpose: Register the versioned API and its shared response contract.
"""

from flask_openapi3 import APIBlueprint, OpenAPI

from .errors import (
    API_V1_PREFIX,
    PROBLEM_MEDIA_TYPE,
    ProblemDetails,
    is_api_v1_request,
    validation_error_response,
)


def create_api_blueprint(name: str, import_name: str, **kwargs) -> APIBlueprint:
    """Create a domain blueprint with the versioned API's validation response schema."""
    responses = {
        422: {
            "description": "Request validation failed.",
            "content": {
                PROBLEM_MEDIA_TYPE: {"schema": ProblemDetails.model_json_schema()},
            },
        },
    }
    responses.update(kwargs.pop("abp_responses", None) or {})
    return APIBlueprint(name, import_name, abp_responses=responses, **kwargs)


def register_api_v1(app: OpenAPI) -> None:
    """Register the v1 namespace and scope request validation to its URL boundary."""
    api = create_api_blueprint("api_v1", __name__, url_prefix=API_V1_PREFIX)
    app.register_api(api)

    # Flask-OpenAPI3 has one validation callback for the whole application.
    original_callback = app.validation_error_callback

    def validation_callback(error):
        """Use Problem Details for v1 and preserve other APIs' validation behavior."""
        if is_api_v1_request():
            return validation_error_response(error)
        return original_callback(error)

    app.validation_error_callback = validation_callback
