#!/usr/bin/env python
# app/blueprints/api_v1/schemas.py

"""
Project Name: ACM-Meeting-Records
Project Author(s): Ethan Lally (github.com/ethanlally)
Last Modified: 11/9/2026

File Purpose: Request and response schemas for the versioned API.
"""

# Standard library imports.
from datetime import datetime
from zoneinfo import ZoneInfo

# Third-party imports.
from email_validator import validate_email
from flask import current_app
from pydantic import BaseModel, ConfigDict, Field, RootModel, ValidationInfo, field_validator

DAYTON_TIMEZONE = ZoneInfo("America/New_York")


class MeetingPath(BaseModel):
    """Request model for a meeting ID."""
    meeting_id: int


class MeetingResponse(BaseModel):
    """Public meeting data, with timestamps expressed in Dayton local time."""
    model_config = ConfigDict(from_attributes=True)

    id: int
    state: str
    title: str
    description: str
    host: str
    event_start: datetime | None
    event_end: datetime | None
    admin_only: bool

    @field_validator("event_start", "event_end")
    @classmethod
    def localize_meeting_time(cls, value: datetime | None) -> datetime | None:
        """Interpret stored naive timestamps as Dayton time, including DST."""
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=DAYTON_TIMEZONE)
        return value.astimezone(DAYTON_TIMEZONE)

    @field_validator("admin_only", mode="before")
    @classmethod
    def normalize_admin_only(cls, value):
        """Treat a legacy NULL visibility flag as public."""
        return False if value is None else value


class MeetingListResponse(RootModel[list[MeetingResponse]]):
    """Response model for the public meeting list."""


class PasswordRequest(BaseModel):
    """A new password and its matching confirmation."""
    model_config = ConfigDict(extra="forbid")

    password: str = Field(
        min_length=1, max_length=128, repr=False,
        json_schema_extra={"format": "password", "writeOnly": True},
    )
    confirm_password: str = Field(
        min_length=1, max_length=128, repr=False,
        json_schema_extra={"format": "password", "writeOnly": True},
    )

    @field_validator("confirm_password")
    @classmethod
    def validate_password_confirmation(cls, value: str, info: ValidationInfo) -> str:
        """Require the password confirmation to match the submitted password."""
        if "password" in info.data and value != info.data["password"]:
            raise ValueError("Passwords must match.")
        return value


class AccountRegistrationRequest(PasswordRequest):
    """Account registration data, subject to the site's username policy."""
    username: str = Field(
        min_length=1, max_length=250,
        description="Email address, or a username up to 64 characters when email is not required.",
    )
    recaptcha_token: str = Field(
        default="", repr=False,
        description="Client reCAPTCHA response token; required when CAPTCHA is enabled.",
        json_schema_extra={"writeOnly": True},
    )

    @field_validator("username")
    @classmethod
    def validate_username(cls, value: str) -> str:
        """Apply the same email and username requirements as the signup forms."""
        if current_app.config["REQUIRE_USERNAME_AS_EMAIL"]:
            validate_email(value, check_deliverability=False)
            if current_app.config["ENFORCE_USERNAMES"]:
                required_domain = current_app.config["USERNAME_EMAIL_DOMAIN"]
                if value.rsplit("@", 1)[1] != required_domain:
                    raise ValueError(f"Email must be from the domain {required_domain}")
        elif len(value) > 64:
            raise ValueError("Username must be at most 64 characters long.")
        return value


class AccountResponse(BaseModel):
    """Public account details returned after registration."""
    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    role: str
    activated: bool


class AccountProfileResponse(AccountResponse):
    """Current account details and MFA status."""
    start_semester: str | None
    grad_semester: str | None
    mfa_active: bool
    totp_active: bool
    recovery_codes_remaining: int


class AccountUpdateRequest(BaseModel):
    """Update supplied semesters; null or an empty string clears a semester."""
    model_config = ConfigDict(extra="forbid")

    start_semester: str | None = Field(default=None, pattern=r"^(?:(?:FA|SP) [0-9]{4})?$")
    grad_semester: str | None = Field(default=None, pattern=r"^(?:(?:FA|SP) [0-9]{4})?$")


class PasswordChangeRequest(PasswordRequest):
    """Verify the current password before setting a new one."""
    current_password: str = Field(
        min_length=1, repr=False,
        json_schema_extra={"format": "password", "writeOnly": True},
    )
