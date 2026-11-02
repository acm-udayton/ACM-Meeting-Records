#!/usr/bin/env python
# app/blueprints/api_v1/schemas.py

"""
Project Name: ACM-Meeting-Records
Project Author(s): Ethan Lally (github.com/ethanlally)
Last Modified: 11/2/2026

File Purpose: Request and response schemas for the versioned API.
"""

# Standard library imports.
from datetime import datetime
from zoneinfo import ZoneInfo

# Third-party imports.
from pydantic import BaseModel, ConfigDict, RootModel, field_validator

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
