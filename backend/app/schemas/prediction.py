"""Prediction request/response schemas."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator


class PredictRequest(BaseModel):
    """Body for POST /predict."""

    model_config = ConfigDict(extra="forbid")

    image_id: int = Field(gt=0, description="The image_id returned by POST /upload")
    notes: str | None = Field(default=None, max_length=1000)

    @field_validator("notes")
    @classmethod
    def _notes(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None


class PredictResponse(BaseModel):
    """Returned by POST /predict. Matches what the frontend reads: mask_url, area, volume."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    image_id: int
    status: str
    mask_url: str | None
    area: float | None
    volume: float | None
    confidence: float | None
    model_name: str | None
    model_version: str | None
    processing_ms: float | None
    created_at: datetime


class PredictionOut(BaseModel):
    """Full prediction record, returned by GET /results/{id} and the CRUD endpoints."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    image_id: int
    user_id: int
    session_id: int | None
    status: str
    image_url: str | None
    mask_url: str | None
    area: float | None
    volume: float | None
    confidence: float | None
    model_name: str | None
    model_version: str | None
    processing_ms: float | None
    notes: str | None
    error_message: str | None
    created_at: datetime
    updated_at: datetime


class PredictionUpdate(BaseModel):
    """Body for PATCH /predictions/{id}."""

    model_config = ConfigDict(extra="forbid")

    notes: str | None = Field(default=None, max_length=1000)

    @field_validator("notes")
    @classmethod
    def _notes(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None


class HistoryItem(BaseModel):
    """One card on the history page. Matches the fields the frontend expects."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    image_id: int
    image_url: str | None
    mask_url: str | None
    area: float | None
    volume: float | None
    created_at: datetime


class PredictionList(BaseModel):
    total: int
    items: list[PredictionOut]