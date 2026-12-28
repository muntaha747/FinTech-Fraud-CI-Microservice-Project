"""API request/response models (Pydantic).

Money rule used across the FinTech project: amounts are integer minor units
(cents), never floats. 12.34 CAD is sent as amount_minor=1234.
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, field_validator


class Currency(str, Enum):
    CAD = "CAD"
    USD = "USD"
    INR = "INR"
    EUR = "EUR"
    GBP = "GBP"


class Channel(str, Enum):
    POS = "POS"  # card present at a shop terminal
    ONLINE = "ONLINE"  # card-not-present, e-commerce
    MOBILE = "MOBILE"
    ATM = "ATM"


class Decision(str, Enum):
    ALLOW = "ALLOW"
    REVIEW = "REVIEW"
    BLOCK = "BLOCK"


class ScoreRequest(BaseModel):
    """One transaction to score. Unknown fields are rejected on purpose."""

    model_config = ConfigDict(extra="forbid")

    transaction_id: str = Field(min_length=1, max_length=128)
    account_id: str = Field(min_length=1, max_length=128)
    amount_minor: int = Field(gt=0, description="Amount in minor units, e.g. 1234 = 12.34")
    currency: Currency
    merchant_category: str = Field(min_length=1, max_length=64)
    country: str = Field(min_length=2, max_length=2, description="ISO 2-letter country code")
    device_id: str | None = Field(default=None, max_length=128)
    timestamp: datetime
    channel: Channel

    @field_validator("country")
    @classmethod
    def country_upper(cls, value: str) -> str:
        return value.upper()

    @field_validator("merchant_category")
    @classmethod
    def category_lower(cls, value: str) -> str:
        return value.strip().lower()

    @field_validator("timestamp")
    @classmethod
    def timestamp_aware(cls, value: datetime) -> datetime:
        # Treat a naive timestamp as UTC instead of crashing; always store UTC.
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)


class ScoreResponse(BaseModel):
    transaction_id: str
    account_id: str
    risk_score: int = Field(ge=0, le=100)
    decision: Decision
    reasons: list[str]
    model_version: str
    scored_at: datetime


class DecisionListResponse(BaseModel):
    items: list[ScoreResponse]
    total: int
    limit: int
    offset: int
