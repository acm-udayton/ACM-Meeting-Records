#!/usr/bin/env python
# app/blueprints/api_v1/__init__.py

"""
Project Name: ACM-Meeting-Records
Project Author(s): Ethan Lally (github.com/ethanlally)
Last Modified: 11/9/2026

File Purpose: Register the versioned API and its shared response contract.
"""

from flask_openapi3 import APIBlueprint, OpenAPI

from app import csrf

from .errors import (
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
    blueprint = APIBlueprint(name, import_name, abp_responses=responses, **kwargs)
    csrf.exempt(blueprint)
    return blueprint


def register_api_v1(app: OpenAPI) -> None:
    """Register the v1 namespace and scope request validation to its URL boundary."""
    from .routes import api_v1_bp  # pylint: disable=import-outside-toplevel

    app.register_api(api_v1_bp)

    # Flask-OpenAPI3 has one validation callback for the whole application.
    original_callback = app.validation_error_callback

    def validation_callback(error):
        """Use Problem Details for v1 and preserve other APIs' validation behavior."""
        if is_api_v1_request():
            return validation_error_response(error)
        return original_callback(error)

    app.validation_error_callback = validation_callback
