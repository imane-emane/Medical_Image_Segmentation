"""Test configuration.

Sets environment variables BEFORE the application is imported, starts the mock
ML service in a background thread and provides a session-scoped TestClient.

By default tests run against a temporary SQLite database. To run them against
PostgreSQL (as in production), set TEST_DATABASE_URL, e.g.:

    set TEST_DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost:5432/segmentation_test
    pytest
"""

import io
import os
import socket
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

# ---------------------------------------------------------------------------
# 1. Environment must be configured before importing app modules
# ---------------------------------------------------------------------------
_TEST_ROOT = Path(tempfile.mkdtemp(prefix="seg_backend_tests_"))
if os.environ.get("TEST_DATABASE_URL"):
    # Run the test suite against a real PostgreSQL database.
    os.environ["DATABASE_URL"] = os.environ["TEST_DATABASE_URL"]
else:
    # Default: temporary SQLite database so tests run with zero setup.
    os.environ.setdefault("DATABASE_URL", f"sqlite:///{(_TEST_ROOT / 'test.db').as_posix()}")
os.environ.setdefault("STORAGE_DIR", str(_TEST_ROOT / "storage"))
os.environ.setdefault("ML_FALLBACK_ENABLED", "true")
os.environ.setdefault("ML_TIMEOUT_SECONDS", "5")
os.environ.setdefault("ADMIN_USERNAME", "admin")
os.environ.setdefault("ADMIN_EMAIL", "admin@example.com")
os.environ.setdefault("ADMIN_PASSWORD", "AdminPass123")
os.environ.setdefault("CORS_ORIGINS", "*")


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


# ---------------------------------------------------------------------------
# 2. Start the mock ML service on a random port
# ---------------------------------------------------------------------------
ML_PORT = _free_port()
os.environ["ML_SERVICE_URL"] = f"http://127.0.0.1:{ML_PORT}"

sys.path.insert(0, str(BACKEND_DIR / "tools"))
import mock_ml_service  # noqa: E402
import uvicorn  # noqa: E402

_ml_server = uvicorn.Server(
    uvicorn.Config(mock_ml_service.app, host="127.0.0.1", port=ML_PORT, log_level="warning")
)
_ml_thread = threading.Thread(target=_ml_server.run, daemon=True)
_ml_thread.start()

_deadline = time.time() + 20
while not _ml_server.started and time.time() < _deadline:
    time.sleep(0.05)
if not _ml_server.started:
    raise RuntimeError("Mock ML service did not start")


# ---------------------------------------------------------------------------
# 3. Fixtures
# ---------------------------------------------------------------------------
@pytest.fixture(scope="session")
def client():
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def settings():
    from app.core.config import get_settings

    return get_settings()


@pytest.fixture
def make_png():
    """Return a factory that draws a bright square on a dark background as PNG/JPEG bytes."""

    def _make(width: int = 64, height: int = 64, fmt: str = "PNG") -> bytes:
        from PIL import Image, ImageDraw

        img = Image.new("RGB", (width, height), (25, 25, 25))
        draw = ImageDraw.Draw(img)
        draw.rectangle((width // 4, height // 4, width * 3 // 4 - 1, height * 3 // 4 - 1), fill=(235, 235, 235))
        buffer = io.BytesIO()
        img.save(buffer, format=fmt)
        return buffer.getvalue()

    return _make


@pytest.fixture
def make_user(client):
    """Register + login a fresh user and return credentials and auth headers."""

    def _make(prefix: str = "user") -> dict:
        username = f"{prefix}_{uuid.uuid4().hex[:8]}"
        password = "Passw0rd123"
        register = client.post(
            "/auth/register",
            json={
                "username": username,
                "email": f"{username}@example.com",
                "password": password,
                "full_name": "Test User",
            },
        )
        assert register.status_code == 201, register.text
        login = client.post("/auth/login", json={"username": username, "password": password})
        assert login.status_code == 200, login.text
        body = login.json()
        return {
            "id": body["user"]["id"],
            "username": username,
            "email": f"{username}@example.com",
            "password": password,
            "token": body["access_token"],
            "headers": {"Authorization": f"Bearer {body['access_token']}"},
        }

    return _make


def upload_png(client, png_bytes: bytes, headers: dict | None = None, filename: str = "sample.png"):
    return client.post(
        "/upload",
        files={"file": (filename, png_bytes, "image/png")},
        headers=headers or {},
    )