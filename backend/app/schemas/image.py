"""Image upload request/response schemas."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ImageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    original_filename: str
    content_type: str
    size_bytes: int
    width: int
    height: int
    sha256: str
    image_url: str
    created_at: datetime


class UploadResponse(BaseModel):
    """Returned by POST /upload. `image_id` is used by POST /predict."""

    image_id: int
    image_url: str
    original_filename: str
    content_type: str
    size_bytes: int
    width: int
    height: int
    sha256: str
    created_at: datetime


class ImageUpdate(BaseModel):
    """Body for PATCH /images/{id}."""

    model_config = ConfigDict(extra="forbid")

    original_filename: str = Field(min_length=1, max_length=255)

    @field_validator("original_filename")
    @classmethod
    def _filename(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("original_filename must not be empty")
        if any(sep in value for sep in ("/", "\\")) or value in {".", ".."}:
            raise ValueError("original_filename must be a plain file name without path separators")
        return value


class ImageList(BaseModel):
    total: int
    items: list[ImageOut]