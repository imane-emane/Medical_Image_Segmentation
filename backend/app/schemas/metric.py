"""Metric request/response schemas."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

METRIC_NAME_PATTERN = r"^[a-z][a-z0-9_]{0,49}$"


class MetricCreate(BaseModel):
    """Body for POST /metrics (attach a custom measurement to a prediction)."""

    model_config = ConfigDict(extra="forbid")

    prediction_id: int = Field(gt=0)
    name: str = Field(min_length=1, max_length=50, pattern=METRIC_NAME_PATTERN)
    value: float = Field(allow_inf_nan=False)
    unit: str | None = Field(default=None, max_length=20)

    @field_validator("unit")
    @classmethod
    def _unit(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None


class MetricUpdate(BaseModel):
    """Body for PATCH /metrics/{id}."""

    model_config = ConfigDict(extra="forbid")

    value: float | None = Field(default=None, allow_inf_nan=False)
    unit: str | None = Field(default=None, max_length=20)

    @field_validator("unit")
    @classmethod
    def _unit(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None


class MetricOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    prediction_id: int
    name: str
    value: float
    unit: str | None
    created_at: datetime


class MetricList(BaseModel):
    total: int
    items: list[MetricOut]