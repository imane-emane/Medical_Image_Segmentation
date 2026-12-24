"""FastAPI application entry point.

Run locally:
    uvicorn app.main:app --reload --port 8000
Interactive API docs: http://localhost:8000/docs
"""

import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session as DBSession

from app.api import (
    routes_auth,
    routes_images,
    routes_metrics,
    routes_predictions,
    routes_sessions,
    routes_users,
)
from app.api.deps import get_db
from app.core.config import get_settings
from app.db import models as _models  # noqa: F401  (registers all tables on Base.metadata)
from app.db.base import Base, engine
from app.services.bootstrap import ensure_bootstrap_admin

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("app")

DESCRIPTION = """
Backend API for the Image Segmentation application.

* **POST /upload** - upload a PNG/JPG image
* **POST /predict** - run the machine learning service on an uploaded image
* **GET /results/{id}** - get a prediction result
* **GET /history** - view past predictions
* **Users / sessions** - register, login (bearer token) and manage sessions; requests without a token use a shared guest session
* **Images / predictions / metrics** - full CRUD with data validation
"""


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Prepare storage folders and database tables before serving requests."""
    settings = get_settings()
    settings.ensure_directories()
    Base.metadata.create_all(bind=engine)
    ensure_bootstrap_admin()
    logger.info("Backend ready (database=%s)", settings.database_url.split("@")[-1])
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    settings.ensure_directories()

    application = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description=DESCRIPTION,
        lifespan=lifespan,
    )

    # ---- CORS (the frontend is served from another port, e.g. http://localhost:5500) ----
    origins = settings.cors_origin_list
    allow_all = "*" in origins
    application.add_middleware(
        CORSMiddleware,
        allow_origins=["*"] if allow_all else origins,
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # ---- Validation errors: return a readable string in `detail` (the frontend shows it) ----
    @application.exception_handler(RequestValidationError)
    async def validation_exception_handler(_request: Request, exc: RequestValidationError):
        problems: list[str] = []
        simplified: list[dict] = []
        for error in exc.errors():
            loc = [str(part) for part in error.get("loc", ()) if part not in ("body", "query", "path", "header")]
            field_name = ".".join(loc)
            message = error.get("msg", "Invalid value")
            problems.append(f"{field_name}: {message}" if field_name else message)
            simplified.append({"field": field_name, "message": message, "type": error.get("type", "")})
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            content={"detail": "Validation error: " + "; ".join(problems), "errors": simplified},
        )

    # ---- Database errors: never leak SQL details to the client ----
    @application.exception_handler(SQLAlchemyError)
    async def database_exception_handler(request: Request, exc: SQLAlchemyError):
        logger.exception("Database error during %s %s", request.method, request.url.path)
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"detail": "Database error. Please try again later."},
        )

    # ---- Routers ----
    application.include_router(routes_auth.router)
    application.include_router(routes_users.router)
    application.include_router(routes_sessions.router)
    application.include_router(routes_images.router)         # POST /upload
    application.include_router(routes_images.images_router)  # /images CRUD
    application.include_router(routes_predictions.router)    # /predict, /results, /history, /predictions
    application.include_router(routes_metrics.router)        # /metrics CRUD

    # ---- Static files: uploaded images and predicted masks ----
    application.mount("/files/uploads", StaticFiles(directory=str(settings.upload_dir)), name="uploads")
    application.mount("/files/masks", StaticFiles(directory=str(settings.mask_dir)), name="masks")

    # ---- Health endpoints ----
    @application.get("/", tags=["health"], summary="Service information")
    def root():
        return {
            "service": settings.app_name,
            "version": settings.app_version,
            "status": "ok",
            "docs": "/docs",
            "openapi": "/openapi.json",
        }

    @application.get("/health", tags=["health"], summary="Health check (checks database connectivity)")
    def health(db: DBSession = Depends(get_db)):
        try:
            db.execute(text("SELECT 1"))
        except SQLAlchemyError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Database is unavailable",
            ) from exc
        return {"status": "ok", "database": "up", "version": settings.app_version}

    return application


app = create_app()