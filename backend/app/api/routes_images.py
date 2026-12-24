"""Image routes: upload, list, get, rename, delete."""

from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DBSession

from app.api.deps import Principal, get_db, get_owned_image, get_principal
from app.core.config import get_settings
from app.db.models import Image
from app.schemas.image import ImageList, ImageOut, ImageUpdate, UploadResponse
from app.services import predictions as prediction_service
from app.services import storage

# POST /upload (kept at the root path because the frontend calls it directly)
router = APIRouter(tags=["images"])
# /images CRUD
images_router = APIRouter(prefix="/images", tags=["images"])


@router.post(
    "/upload",
    response_model=UploadResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Upload an image (PNG or JPG, max 10 MB)",
)
def upload_image(
    file: UploadFile = File(..., description="PNG or JPEG image file"),
    principal: Principal = Depends(get_principal),
    db: DBSession = Depends(get_db),
):
    settings = get_settings()

    try:
        # Read at most limit + 1 bytes so oversized uploads are rejected without buffering everything.
        data = file.file.read(settings.max_upload_bytes + 1)
    finally:
        file.file.close()

    if len(data) > settings.max_upload_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=f"File is too large (max {settings.max_upload_mb:g} MB).",
        )

    try:
        validated = storage.validate_image(data, file.content_type)
    except storage.ImageValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    original_filename = Path(file.filename or "upload").name[:255] or "upload"
    stored_filename = storage.save_original(validated)

    image = Image(
        user_id=principal.user.id,
        session_id=principal.session.id,
        original_filename=original_filename,
        stored_filename=stored_filename,
        content_type=validated.content_type,
        size_bytes=len(data),
        width=validated.width,
        height=validated.height,
        sha256=validated.sha256,
    )
    try:
        db.add(image)
        db.commit()
        db.refresh(image)
    except Exception:
        db.rollback()
        storage.delete_upload(stored_filename)
        raise

    return UploadResponse(
        image_id=image.id,
        image_url=image.image_url,
        original_filename=image.original_filename,
        content_type=image.content_type,
        size_bytes=image.size_bytes,
        width=image.width,
        height=image.height,
        sha256=image.sha256,
        created_at=image.created_at,
    )


@images_router.get("", response_model=ImageList, summary="List my uploaded images")
def list_images(
    search: str | None = Query(default=None, max_length=100, description="Filter by original file name"),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    principal: Principal = Depends(get_principal),
    db: DBSession = Depends(get_db),
):
    conditions = [Image.user_id == principal.user.id]
    if search:
        conditions.append(Image.original_filename.ilike(f"%{search}%"))

    total = db.scalar(select(func.count()).select_from(Image).where(*conditions)) or 0
    items = db.scalars(
        select(Image)
        .where(*conditions)
        .order_by(Image.created_at.desc(), Image.id.desc())
        .offset(skip)
        .limit(limit)
    ).all()
    return ImageList(total=total, items=items)


@images_router.get("/{image_id}", response_model=ImageOut, summary="Get one uploaded image record")
def get_image(image_id: int, principal: Principal = Depends(get_principal), db: DBSession = Depends(get_db)):
    return get_owned_image(db, principal, image_id)


@images_router.patch("/{image_id}", response_model=ImageOut, summary="Rename an uploaded image")
def update_image(
    image_id: int,
    payload: ImageUpdate,
    principal: Principal = Depends(get_principal),
    db: DBSession = Depends(get_db),
):
    image = get_owned_image(db, principal, image_id)
    image.original_filename = payload.original_filename
    db.commit()
    db.refresh(image)
    return image


@images_router.delete("/{image_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete an image, its predictions and files")
def delete_image(image_id: int, principal: Principal = Depends(get_principal), db: DBSession = Depends(get_db)) -> Response:
    image = get_owned_image(db, principal, image_id)
    uploads, masks = prediction_service.collect_image_files(db, image)

    db.delete(image)  # cascades to predictions and their metrics
    db.commit()
    prediction_service.remove_files(uploads, masks)
    return Response(status_code=status.HTTP_204_NO_CONTENT)