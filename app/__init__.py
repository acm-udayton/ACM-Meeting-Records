#!/usr/bin/env python
# app/__init__.py

"""
Project Name: ACM-Meeting-Records
Project Author(s): Joseph Lefkovitz (github.com/lefkovitz)
Last Modified: 11/17/2026

File Purpose: Application factory for the project.
"""

# Standard library imports.
from functools import wraps
import logging
import os
from importlib.metadata import version, PackageNotFoundError

# Third-party imports.
from dotenv import load_dotenv
from flask import Flask, render_template, abort, redirect, url_for
from flask_login import current_user
from flask_jwt_extended import get_jwt_identity, verify_jwt_in_request
from flask_jwt_extended.exceptions import NoAuthorizationError
from flask_openapi3 import OpenAPI, Info
from flask_wtf import CSRFProtect
from werkzeug.exceptions import HTTPException
from app.models import Users

from app.utils import is_admin, is_not_admin

# Local application imports.
from .extensions import db, login_manager, migrate, jwt
from .utils import get_env_bool

csrf = CSRFProtect()

# Name must match `name = "acm-meeting-records"` in pyproject.toml
PACKAGE_NAME = "acm-meeting-records"

try:
    APP_VERSION = version(PACKAGE_NAME)
except PackageNotFoundError:
    # Fallback for local development if the package wasn't installed in editable mode
    APP_VERSION = "0.0.0"

def admin_required(f):
    """ Route decorator to restrict page access to admin users. """
    @wraps(f)
    def decorated_admin_required(*args, **kwargs):
        if not current_user.is_authenticated:
            return redirect(url_for("home"))
        if is_not_admin(current_user):
            abort(403)
        return f(*args, **kwargs)
    return decorated_admin_required

def jwt_admin_required(f):
    """ Route decorator to restrict API access to admin users. """
    @wraps(f)
    def decorated_admin_jwt_required(*args, **kwargs):
        verify_jwt_in_request(locations=["headers"])
        try:
            user_id = int(get_jwt_identity())
        except (TypeError, ValueError) as error:
            raise NoAuthorizationError("Invalid account identity.") from error
        user = db.session.get(Users, user_id)
        if user is None or not user.activated:
            raise NoAuthorizationError("Account is unavailable.")
        if is_not_admin(user):
            abort(403, description="Administrator access is required.")
        return f(*args, **kwargs)
    return decorated_admin_jwt_required

@jwt.additional_claims_loader
def add_claims_to_access_token(identity):
    """ Add custom claims to the JWT access token. """
    # Query the user using the identity stored in the token
    user = db.session.get(Users, int(identity))
    if user:
        # Pass only certain columns into the JWT payload
        return {
            "username": user.username,
            "role": user.role
        }
    return {}

@jwt.token_verification_loader
def verify_login_token_type(jwt_header, jwt_payload):
    """Prevent intermediate MFA tokens from authenticating protected routes."""
    return jwt_payload.get("type") in {"access", "refresh"}


def datetime_format(value):
    """Format a datetime object in a Jinja template to a custom string."""
    time_format = "%m/%d/%Y %I:%M %p"
    if value is None:
        return "" # Handle None values gracefully
    return value.strftime(time_format)


def configure_logging():
    """Configure logging."""
    logging.basicConfig(
        level=logging.INFO,
        format='[%(asctime)s] %(levelname)s in %(module)s: %(message)s',
        handlers=[
            logging.StreamHandler()
        ]
)

def register_error_handlers(app):
    """ Register Flask Error Handling. """
    from .blueprints.api_v1.errors import (  # pylint: disable=import-outside-toplevel
        http_error_response,
        is_api_v1_request,
    )

    app.register_error_handler(HTTPException, http_error_response)

    @app.errorhandler(401)
    def authentication_required(e):
        """ Handle HTTP 401. """
        if is_api_v1_request():
            return http_error_response(e)
        app.logger.error(e)
        return render_template(
            "error.html",
            page_title = "401 Error",
            error_message = "Requests to this page require authentication."
        ), 401

    @app.errorhandler(403)
    def forbidden(e):
        """ Handle HTTP 403. """
        if is_api_v1_request():
            return http_error_response(e)
        app.logger.error(e)
        return render_template(
            "error.html",
            page_title = "403 Error",
            error_message = "Request forbidden due to insufficient authorization."
        ), 403

    @app.errorhandler(404)
    def page_not_found(e):
        """ Handle HTTP 404. """
        if is_api_v1_request():
            return http_error_response(e)
        app.logger.error(e)
        return render_template(
            "error.html",
            page_title = "404 Error",
            error_message = "Request failed because page could not be found."
        ), 404

    @app.errorhandler(405)
    def method_not_allowed(e):
        """ Handle HTTP 405. """
        if is_api_v1_request():
            return http_error_response(e)
        app.logger.error(e)
        return render_template(
            "error.html",
            page_title = "405 Error",
            error_message = "Request method not allowed."
        ), 405

test_config = {
    'TESTING': True,
    'SQLALCHEMY_DATABASE_URI': 'sqlite:///:memory:', # Use in-memory database for tests.
    'WTF_CSRF_ENABLED': False,  # Disable CSRF for tests.
    'TOTP_ISSUER_NAME': "ACM Meeting Records Test",
    "SECRET_KEY": "test-secret-key",
    "JWT_SECRET_KEY": "test-jwt-secret-key",
    "ENFORCE_USERNAMES": True,
    "REQUIRE_USERNAME_AS_EMAIL": True,
    "USERNAME_EMAIL_DOMAIN": "example.com",
    "UPLOAD_FOLDER": "tests/test_uploads",
}

def create_app(use_test_config=False):
    """ Create and configure the Flask app. """
    # Load .env variables.
    load_dotenv()

    # Start logging setup.
    configure_logging()

    # Create the OpenAPI info object.
    info = Info(
        title="ACM Meeting Records API",
        version=APP_VERSION,
        description="API for the ACM Meeting Records application.",
    )

    # Create the Flask app.
    app = OpenAPI(
        __name__,
        info=info, 
        security_schemes={
            "RefreshBearer": {
                "type": "http",
                "scheme": "bearer",
                "bearerFormat": "JWT",
            },
            "Bearer": {
                "type": "http",
                "scheme": "bearer",
                "bearerFormat": "JWT",
            }
        },
    )
    app.config["SQLALCHEMY_DATABASE_URI"] = os.getenv("SQLALCHEMY_DATABASE_URI")
    app.config["SECRET_KEY"] = os.getenv("SECRET_KEY")
    app.config["UPLOAD_FOLDER"] = os.getenv("UPLOAD_FOLDER")
    app.config["TOTP_ISSUER_NAME"] = f"Meeting Records - {os.getenv('ORGANIZATION_NAME')}"
    app.config["WTF_CSRF_ENABLED"] = True
    app.config["RECAPTCHA_PUBLIC_KEY"] = os.getenv("RECAPTCHA_SITE_KEY")
    app.config["RECAPTCHA_PRIVATE_KEY"] = os.getenv("RECAPTCHA_SECRET_KEY")
    app.config['RECAPTCHA_SKIP_IP_CHECK'] = True
    app.config["ENFORCE_USERNAMES"] = get_env_bool("ENFORCE_USERNAMES")
    app.config["REQUIRE_USERNAME_AS_EMAIL"] = get_env_bool("REQUIRE_USERNAME_AS_EMAIL")
    app.config["USERNAME_EMAIL_DOMAIN"] = os.getenv("USERNAME_EMAIL_DOMAIN")

    if use_test_config:
        app.config.update(test_config)

    # Initialize the app extensions.
    db.init_app(app)
    migrate.init_app(app, db)
    login_manager.init_app(app)
    csrf.init_app(app)
    jwt.init_app(app)

    # Configure Flask-Login.
    from .models import Users  # pylint: disable=import-outside-toplevel
    @login_manager.user_loader
    def loader_user(user_id):
        """ Flask-Login login manager in combination with Flask-SQL-Alchemy. """
        return db.session.get(Users, user_id)

    # Define the app variables.
    app.context = {}
    app.logs = {}
    app.context["socials"] = {
                                "linkedin": os.getenv("LINKEDIN_URL"),
                                "instagram": os.getenv("INSTAGRAM_URL"),
                                "github": os.getenv("GITHUB_URL")
                            }
    app.context["details"] = {
                                "location": os.getenv("MEETING_LOCATION"),
                                "email": os.getenv("CONTACT_EMAIL"),
                                "organization": os.getenv("ORGANIZATION_NAME")
                            }
    app.context["source"] = os.getenv("GITHUB_SOURCE")

    # Define the app context processor.
    @app.context_processor
    def app_context():
        """ Set application-wide data values for jinja templates. """
        context = dict(
                        github_url = app.context["source"],
                        social_linkedin = app.context["socials"]["linkedin"],
                        social_instagram = app.context["socials"]["instagram"],
                        social_github = app.context["socials"]["github"],
                        contact_location = app.context["details"]["location"],
                        contact_email = app.context["details"]["email"],
                        organization_name = app.context["details"]["organization"],
                        current_user = current_user,
                        is_admin = is_admin,
                        is_not_admin = is_not_admin
                        )
        return context

    # Add custom Jinja filters.
    app.jinja_env.filters['datetime_format'] = datetime_format

    # Register the error handlers.
    register_error_handlers(app)

    # Register the blueprints.
    from .blueprints.admin import admin_bp # pylint: disable=import-outside-toplevel
    from .blueprints.auth import auth_bp # pylint: disable=import-outside-toplevel
    from .blueprints.main import main_bp # pylint: disable=import-outside-toplevel
    from .blueprints.api import api_bp # pylint: disable=import-outside-toplevel
    from .blueprints.api_v1 import register_api_v1 # pylint: disable=import-outside-toplevel
    from .blueprints.mfa import mfa_bp # pylint: disable=import-outside-toplevel
    from .blueprints.polls import polls_bp # pylint: disable=import-outside-toplevel
    from .blueprints.jwt_api import jwt_bp # pylint: disable=import-outside-toplevel
    app.register_blueprint(admin_bp, url_prefix="/admin")
    app.register_blueprint(auth_bp)
    app.register_blueprint(mfa_bp, url_prefix="/mfa")
    app.register_blueprint(main_bp)
    app.register_blueprint(api_bp, url_prefix="/api")
    register_api_v1(app)
    app.register_blueprint(polls_bp, url_prefix="/admin")
    app.register_api(jwt_bp, url_prefix="/api/v1/jwt")

    # JSON API routes are exempt from CSRF protection, as they use JWTs for authentication.
    csrf.exempt(jwt_bp)

    return app
