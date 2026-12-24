"""Metric CRUD routes. Metrics are named measurements attached to a prediction."""

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DBSession

from app.api.deps import Principal, get_db, get_owned_metric, get_owned_prediction, get_principal
from app.db.models import Metric, Prediction
from app.schemas.metric import MetricCreate, MetricList, MetricOut, MetricUpdate

router = APIRouter(prefix="/metrics", tags=["metrics"])


@router.post("", response_model=MetricOut, status_code=status.HTTP_201_CREATED, summary="Create a custom metric for a prediction")
def create_metric(
    payload: MetricCreate,
    principal: Principal = Depends(get_principal),
    db: DBSession = Depends(get_db),
):
    prediction = get_owned_prediction(db, principal, payload.prediction_id)

    duplicate = db.scalar(
        select(Metric).where(Metric.prediction_id == prediction.id, Metric.name == payload.name)
    )
    if duplicate is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Metric '{payload.name}' already exists for this prediction",
        )

    metric = Metric(prediction_id=prediction.id, name=payload.name, value=payload.value, unit=payload.unit)
    db.add(metric)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Metric '{payload.name}' already exists for this prediction",
        )
    db.refresh(metric)
    return metric


@router.get("", response_model=MetricList, summary="List my metrics (optionally for one prediction)")
def list_metrics(
    prediction_id: int | None = Query(default=None, gt=0, description="Only metrics of this prediction"),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=200),
    principal: Principal = Depends(get_principal),
    db: DBSession = Depends(get_db),
):
    conditions = [Prediction.user_id == principal.user.id]
    if prediction_id is not None:
        # Raises 404/403 if the prediction does not exist or belongs to someone else.
        get_owned_prediction(db, principal, prediction_id)
        conditions.append(Metric.prediction_id == prediction_id)

    total = db.scalar(
        select(func.count()).select_from(Metric).join(Prediction, Metric.prediction_id == Prediction.id).where(*conditions)
    ) or 0

    metrics = db.scalars(
        select(Metric)
        .join(Prediction, Metric.prediction_id == Prediction.id)
        .where(*conditions)
        .order_by(Metric.created_at.desc(), Metric.id.desc())
        .offset(skip)
        .limit(limit)
    ).all()
    return MetricList(total=total, items=metrics)


@router.get("/{metric_id}", response_model=MetricOut, summary="Get one metric")
def get_metric(metric_id: int, principal: Principal = Depends(get_principal), db: DBSession = Depends(get_db)):
    return get_owned_metric(db, principal, metric_id)


@router.patch("/{metric_id}", response_model=MetricOut, summary="Update a metric's value or unit")
def update_metric(
    metric_id: int,
    payload: MetricUpdate,
    principal: Principal = Depends(get_principal),
    db: DBSession = Depends(get_db),
):
    provided = payload.model_fields_set
    if not provided:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Validation error: provide at least one field to update (value or unit)",
        )
    if "value" in provided and payload.value is None:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Validation error: value cannot be null")

    metric = get_owned_metric(db, principal, metric_id)
    if payload.value is not None:
        metric.value = payload.value
    if "unit" in provided:
        metric.unit = payload.unit
    db.commit()
    db.refresh(metric)
    return metric


@router.delete("/{metric_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a metric")
def delete_metric(
    metric_id: int,
    principal: Principal = Depends(get_principal),
    db: DBSession = Depends(get_db),
) -> Response:
    metric = get_owned_metric(db, principal, metric_id)
    db.delete(metric)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)