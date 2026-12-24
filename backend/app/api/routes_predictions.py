"""Prediction routes: predict, get results, view history, list/update/delete."""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session as DBSession
from sqlalchemy.orm import joinedload

from app.api.deps import (
    Principal,
    get_db,
    get_owned_prediction,
    get_owned_image,
    get_principal,
)
from app.core.security import utcnow
from app.db.models import STATUS_COMPLETED, Metric, Prediction
from app.schemas.metric import MetricOut
from app.schemas.prediction import (
    HistoryItem,
    PredictionList,
    PredictionOut,
    PredictionUpdate,
    PredictRequest,
    PredictResponse,
)
from app.services import storage
from app.services.predictions import PredictionFailedError, run_prediction

router = APIRouter(tags=["predictions"])


@router.post(
    "/predict",
    response_model=PredictResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Run the ML service on an uploaded image",
)
def predict(
    payload: PredictRequest,
    principal: Principal = Depends(get_principal),
    db: DBSession = Depends(get_db),
):
    image = get_owned_image(db, principal, payload.image_id)
    try:
        prediction = run_prediction(db, principal, image, notes=payload.notes)
    except PredictionFailedError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Prediction failed: {exc}",
        ) from exc
    return prediction


@router.get("/results/{prediction_id}", response_model=PredictionOut, summary="Get a prediction result by id")
@router.get("/predictions/{prediction_id}", response_model=PredictionOut, summary="Get a prediction by id")
def get_result(
    prediction_id: int,
    principal: Principal = Depends(get_principal),
    db: DBSession = Depends(get_db),
):
    return get_owned_prediction(db, principal, prediction_id)


@router.get(
    "/history",
    response_model=list[HistoryItem],
    summary="View history of completed predictions (newest first)",
)
def view_history(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    principal: Principal = Depends(get_principal),
    db: DBSession = Depends(get_db),
):
    predictions = db.scalars(
        select(Prediction)
        .options(joinedload(Prediction.image))
        .where(Prediction.user_id == principal.user.id, Prediction.status == STATUS_COMPLETED)
        .order_by(Prediction.created_at.desc(), Prediction.id.desc())
        .offset(offset)
        .limit(limit)
    ).all()
    return predictions


@router.get("/predictions", response_model=PredictionList, summary="List predictions (optionally filtered by status)")
def list_predictions(
    status_filter: Literal["pending", "completed", "failed"] | None = Query(default=None, alias="status"),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    principal: Principal = Depends(get_principal),
    db: DBSession = Depends(get_db),
):
    conditions = [Prediction.user_id == principal.user.id]
    if status_filter is not None:
        conditions.append(Prediction.status == status_filter)

    total = db.scalar(select(func.count()).select_from(Prediction).where(*conditions)) or 0
    items = db.scalars(
        select(Prediction)
        .options(joinedload(Prediction.image))
        .where(*conditions)
        .order_by(Prediction.created_at.desc(), Prediction.id.desc())
        .offset(skip)
        .limit(limit)
    ).all()
    return PredictionList(total=total, items=items)


@router.patch("/predictions/{prediction_id}", response_model=PredictionOut, summary="Update a prediction's notes")
def update_prediction(
    prediction_id: int,
    payload: PredictionUpdate,
    principal: Principal = Depends(get_principal),
    db: DBSession = Depends(get_db),
):
    prediction = get_owned_prediction(db, principal, prediction_id)
    prediction.notes = payload.notes
    prediction.updated_at = utcnow()
    db.commit()
    db.refresh(prediction)
    return prediction


@router.delete("/predictions/{prediction_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a prediction and its mask file")
def delete_prediction(
    prediction_id: int,
    principal: Principal = Depends(get_principal),
    db: DBSession = Depends(get_db),
) -> Response:
    prediction = get_owned_prediction(db, principal, prediction_id)
    mask_filename = prediction.mask_filename

    db.delete(prediction)  # cascades to its metrics
    db.commit()
    if mask_filename:
        storage.delete_mask(mask_filename)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/predictions/{prediction_id}/metrics",
    response_model=list[MetricOut],
    summary="List the metrics recorded for a prediction",
)
def list_prediction_metrics(
    prediction_id: int,
    principal: Principal = Depends(get_principal),
    db: DBSession = Depends(get_db),
):
    prediction = get_owned_prediction(db, principal, prediction_id)
    return db.scalars(select(Metric).where(Metric.prediction_id == prediction.id).order_by(Metric.id)).all()