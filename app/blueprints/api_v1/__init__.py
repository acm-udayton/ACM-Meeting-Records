#!/usr/bin/env python
# app/blueprints/api_v1/__init__.py

"""
Project Name: ACM-Meeting-Records
Project Author(s): Ethan Lally (github.com/ethanlally)
Last Modified: 12/14/2026

File Purpose: Create API blueprints with shared validation and CSRF defaults.
"""

from flask_openapi3 import APIBlueprint

from app.extensions import csrf
from .errors import problem_response


def create_api_blueprint(name: str, import_name: str, **kwargs) -> APIBlueprint:
    """Document validation failures and exempt header-authenticated routes from form CSRF."""
    responses = {422: problem_response("Request validation failed.")}
    responses.update(kwargs.pop("abp_responses", None) or {})
    blueprint = APIBlueprint(name, import_name, abp_responses=responses, **kwargs)
    csrf.exempt(blueprint)
    return blueprint
