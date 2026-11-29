#!/usr/bin/env python
# app/blueprints/api_v1/schemas.py

"""
Project Name: ACM-Meeting-Records
Project Author(s): Ethan Lally (github.com/ethanlally)
Last Modified: 11/28/2026

File Purpose: Request and response schemas for the versioned API.
"""

# Standard library imports.
from datetime import date, datetime
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

# Third-party imports.
from email_validator import validate_email
from flask import current_app
from flask_openapi3 import FileStorage
from pydantic import (
    AfterValidator, BaseModel, ConfigDict, Field, RootModel, ValidationInfo, field_validator,
    model_validator,
)
from werkzeug.datastructures import FileStorage as WerkzeugFileStorage

DAYTON_TIMEZONE = ZoneInfo("America/New_York")


def dayton_time(value: datetime) -> datetime:
    """Interpret stored naive timestamps as Dayton time, including DST."""
    if value.tzinfo is None:
        return value.replace(tzinfo=DAYTON_TIMEZONE)
    return value.astimezone(DAYTON_TIMEZONE)


DaytonDateTime = Annotated[datetime, AfterValidator(dayton_time)]


class MeetingPath(BaseModel):
    """Request model for a meeting ID."""
    meeting_id: int


class MeetingResponse(BaseModel):
    """Meeting data, with timestamps expressed in Dayton local time."""
    model_config = ConfigDict(from_attributes=True)

    id: int
    state: str
    title: str
    description: str
    host: str
    event_start: DaytonDateTime | None
    event_end: DaytonDateTime | None
    admin_only: bool

    @field_validator("admin_only", mode="before")
    @classmethod
    def normalize_admin_only(cls, value):
        """Treat a legacy NULL visibility flag as public."""
        return False if value is None else value


class MeetingListResponse(RootModel[list[MeetingResponse]]):
    """Response model for the public meeting list."""


class MeetingCreateRequest(BaseModel):
    """Create a meeting hosted by the authenticated administrator."""
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=128)
    description: str = Field(min_length=1, max_length=250)
    admin_only: bool = False


class MeetingTimesUpdateRequest(BaseModel):
    """Correct supplied timestamps; timestamps without an offset use Dayton local time."""
    model_config = ConfigDict(extra="forbid")

    event_start: datetime | None = Field(
        default=None, description="Start time; null clears both timestamps.",
    )
    event_end: datetime | None = Field(
        default=None, description="End time; null reopens a meeting that has a start time.",
    )

    @field_validator("event_start", "event_end")
    @classmethod
    def normalize_meeting_time(cls, value: datetime | None) -> datetime | None:
        """Convert offset-aware input to the database's naive Dayton timestamps."""
        if value is not None and value.tzinfo is not None:
            return value.astimezone(DAYTON_TIMEZONE).replace(tzinfo=None)
        return value

    @model_validator(mode="after")
    def require_time_update(self) -> "MeetingTimesUpdateRequest":
        """Require at least one timestamp to avoid an unintended state transition."""
        if not self.model_fields_set:
            raise ValueError("Provide at least one meeting timestamp.")
        return self


class MeetingUpdateResponse(MeetingResponse):
    """Updated meeting details, including a newly generated join code when applicable."""
    meeting_code: str | None = None


class AttendeePath(MeetingPath):
    """Identify an attendance record within its meeting."""
    attendee_id: int


class AttendeeResponse(BaseModel):
    """Attendance record returned by the API."""
    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    meeting_id: int = Field(validation_alias="meeting")


class AttendeeListResponse(RootModel[list[AttendeeResponse]]):
    """Attendees for a visible meeting."""


class MeetingCheckInRequest(BaseModel):
    """Check in the authenticated account using a meeting's join code."""
    model_config = ConfigDict(extra="forbid")

    code: str = Field(
        min_length=1, max_length=64, repr=False, json_schema_extra={"writeOnly": True},
    )


class AttendeeCreateRequest(BaseModel):
    """An existing account to add to a meeting's attendance."""
    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=1, max_length=250)


class MinutesPath(MeetingPath):
    """Identify a minutes entry within its meeting."""
    minutes_id: int


class MinutesRequest(BaseModel):
    """Text recorded in a meeting's minutes."""
    model_config = ConfigDict(extra="forbid")

    notes: str


class MinutesResponse(BaseModel):
    """A minutes entry with its meeting and recorded editors."""
    model_config = ConfigDict(from_attributes=True)

    id: int
    meeting_id: int = Field(validation_alias="meeting")
    notes: str
    username_by: str


class MinutesListResponse(RootModel[list[MinutesResponse]]):
    """Minutes entries for a visible meeting."""


class AttachmentPath(MeetingPath):
    """Identify an attachment within its meeting."""
    attachment_id: int


class AttachmentUploadRequest(BaseModel):
    """Upload one file as multipart form data."""
    model_config = ConfigDict(extra="forbid")

    file: FileStorage

    @field_validator("file")
    @classmethod
    def require_uploaded_file(cls, value):
        """The multipart file field must contain an uploaded file."""
        if not isinstance(value, WerkzeugFileStorage):
            raise ValueError("An uploaded file is required.")
        return value


class AttachmentResponse(BaseModel):
    """Downloadable attachment metadata."""
    model_config = ConfigDict(from_attributes=True)

    id: int
    meeting_id: int = Field(validation_alias="meeting")
    filename: str


class AttachmentListResponse(RootModel[list[AttachmentResponse]]):
    """Attachment metadata for a visible meeting."""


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
    """Account identity, role, and activation status."""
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


class TotpSetupResponse(BaseModel):
    """Authenticator provisioning details for a pending enrollment."""
    setup_token: str = Field(
        repr=False,
        description="Valid for five minutes, even if setup restarts or MFA is disabled.",
    )
    provisioning_uri: str = Field(repr=False, description="otpauth URI for the authenticator app.")


class TotpConfirmationRequest(BaseModel):
    """Confirm pending enrollment with the code shown by the authenticator."""
    model_config = ConfigDict(extra="forbid")

    setup_token: str = Field(min_length=1, repr=False, json_schema_extra={"writeOnly": True})
    code: str = Field(pattern=r"^[0-9]{6}$", repr=False, json_schema_extra={"writeOnly": True})


class RecoveryCodesResponse(BaseModel):
    """New recovery codes shown once. An empty list means existing codes were kept."""
    recovery_codes: list[str] = Field(repr=False)


class UserPath(BaseModel):
    """Identify the account being managed by an administrator."""
    user_id: int


class UserListQuery(BaseModel):
    """Optional date filter for the dashboard meeting count."""
    since: date | None = Field(
        default=None,
        description="Limit total_meetings to starts on or after this Dayton date (YYYY-MM-DD).",
    )

    @field_validator("since", mode="before")
    @classmethod
    def parse_since(cls, value):
        """Accept a calendar date in the same format as the dashboard filter."""
        if isinstance(value, str):
            return datetime.strptime(value, "%Y-%m-%d").date()
        return value


class AdminUserResponse(AccountResponse):
    """Account and attendance information shown in the user dashboard."""
    start_semester: str | None = Field(validation_alias="joined")
    grad_semester: str | None = Field(validation_alias="graduated")
    mfa_active: bool
    meetings_attended: int
    last_checkin: DaytonDateTime | None

    @field_validator("mfa_active", mode="before")
    @classmethod
    def normalize_mfa_active(cls, value):
        """Older accounts may have a NULL flag when MFA is disabled."""
        return False if value is None else value


class UserListResponse(BaseModel):
    """Admin dashboard users and summary statistics."""
    model_config = ConfigDict(from_attributes=True)

    users: list[AdminUserResponse]
    total_meetings: int
    most_recent_meeting_date: DaytonDateTime | None = Field(
        description="Start time of the most recent public meeting.",
    )
    active_user_count: int


class UserRoleRequest(BaseModel):
    """Set the target account's role."""
    model_config = ConfigDict(extra="forbid")

    role: Literal["admin", "user"]


class UserActivationRequest(BaseModel):
    """Set whether the target account can sign in."""
    model_config = ConfigDict(extra="forbid")

    activated: bool = Field(strict=True)
