# Backend — Image Segmentation App (Member 2)

FastAPI + PostgreSQL backend for the image segmentation project. It implements everything assigned to **Member 2**:

| Requirement | Where it is implemented |
| --- | --- |
| FastAPI routes: **upload, predict, get results, view history** | `POST /upload`, `POST /predict`, `GET /results/{id}`, `GET /history` |
| **PostgreSQL** database storing **users, sessions, images, predictions, metrics** | SQLAlchemy models in `app/db/models.py` → tables `users`, `sessions`, `images`, `predictions`, `metrics` |
| **CRUD** operations | Full create / read / update / delete for users, sessions, images, predictions and metrics |
| **Data validation** | Pydantic schemas (`app/schemas/`) + file validation in `app/services/storage.py` + readable `422` messages |
| **Call the machine learning service** | `app/services/ml_client.py` (`POST {ML_SERVICE_URL}/predict`, response validated, graceful fallback) |

The API is a drop-in match for the existing `frontend/api.js` — no frontend changes are needed.

---

## Technology stack

- **Python 3.13**, **FastAPI** (auto docs at `/docs` and `/redoc`)
- **PostgreSQL** via **SQLAlchemy 2** + **psycopg 3**
- **Pydantic v2** for request/response validation
- **Pillow** for real image verification (format, dimensions, corruption checks)
- **httpx** for calling the ML service
- **pytest** for end-to-end API tests

---

## Project structure

```
backend/
├── app/
│   ├── main.py                  # FastAPI app factory, CORS, static files, error handlers, / and /health
│   ├── core/
│   │   ├── config.py            # Settings (env vars / .env)
│   │   └── security.py          # PBKDF2 password hashing, session tokens
│   ├── db/
│   │   ├── base.py              # Engine, SessionLocal, declarative Base
│   │   └── models.py            # User, UserSession, Image, Prediction, Metric
│   ├── schemas/                 # Pydantic request/response models (validation layer)
│   │   ├── user.py  session.py  image.py  prediction.py  metric.py
│   ├── api/
│   │   ├── deps.py              # get_db, get_principal, require_registered/admin, ownership checks
│   │   ├── routes_auth.py       # /auth/register, /login, /logout, /me
│   │   ├── routes_users.py      # /users (admin)
│   │   ├── routes_sessions.py   # /sessions
│   │   ├── routes_images.py     # /upload and /images
│   │   ├── routes_predictions.py# /predict, /results, /history, /predictions
│   │   └── routes_metrics.py    # /metrics
│   └── services/
│       ├── storage.py           # image validation + saving uploads/masks
│       ├── ml_client.py         # calls the ML service, validates its response
│       ├── fallback_segmenter.py# Otsu threshold fallback used only if ML service is down
│       ├── predictions.py       # prediction workflow (pending → completed/failed) + metric rows
│       └── bootstrap.py         # optional first admin account
├── tools/
│   └── mock_ml_service.py       # stand-in ML service implementing the contract (for local demo/tests)
├── tests/
│   ├── conftest.py              # env setup, mock ML server thread, fixtures
│   └── test_api.py              # 19 end-to-end tests
├── requirements.txt
├── Dockerfile
├── .dockerignore
├── .env.example
└── .gitignore
```

Generated at runtime (git-ignored): `storage/uploads/…` (original images) and `storage/masks/…` (predicted masks).

---

## Database design (PostgreSQL)

`app/db/models.py` — tables are created automatically on startup (`Base.metadata.create_all`).

```
users (1) ──< sessions
users (1) ──< images (0..1)──< predictions (1) ──< metrics
users (1) ──< predictions
sessions (1) ──< images / predictions   (SET NULL on session delete)
```

| Table | Important columns | Notes |
| --- | --- | --- |
| `users` | `id`, `username` (unique), `email` (unique), `full_name`, `hashed_password`, `role` (`user`/`admin`/`guest`), `is_active`, `created_at`, `updated_at` | Passwords hashed with PBKDF2-HMAC-SHA256 + salt; never returned by the API |
| `sessions` | `id`, `user_id` → users, `token` (unique), `user_agent`, `ip_address`, `is_active`, `created_at`, `expires_at`, `last_used_at` | Bearer-token sessions; deleting a user cascades its sessions |
| `images` | `id`, `user_id`, `session_id`, `original_filename`, `stored_filename` (unique), `content_type`, `size_bytes`, `width`, `height`, `sha256`, `created_at` | File itself lives in `storage/uploads/` |
| `predictions` | `id`, `image_id` → images, `user_id`, `session_id`, `status` (`pending`/`completed`/`failed`), `mask_filename`, `area` (mm²), `volume` (mm³), `confidence`, `model_name`, `model_version`, `processing_ms`, `notes`, `error_message`, `created_at`, `updated_at` | A `pending` row is committed **before** the ML call so every attempt is recorded |
| `metrics` | `id`, `prediction_id` → predictions, `name`, `value`, `unit`, `created_at` | Unique `(prediction_id, name)`. Every completed prediction automatically gets `area` (mm²), `volume` (mm³), `processing_time` (ms) and – when the model returns it – `confidence` |

All foreign keys use `ON DELETE CASCADE` (except `session_id`, which is `SET NULL`), so deleting a user or an image cleans up all dependent rows; the routes also delete the matching files from disk.

---

## API reference

Base URL: `http://localhost:8000` — interactive documentation: `http://localhost:8000/docs`

### Authentication

Requests **without** a token use a shared anonymous **guest** account/session, so the existing frontend works out of the box. Register/login to get an isolated account; send the token as `Authorization: Bearer <token>` (or `X-Session-Token: <token>`).

| Method | Path | Auth | Description |
| --- | --- | --- | --- |
| `POST` | `/auth/register` | – | Create account → `201 UserOut` (409 if username/email taken) |
| `POST` | `/auth/login` | – | Body `{username (or email), password}` → `{access_token, token_type, expires_at, user}` |
| `POST` | `/auth/logout` | Bearer | Revoke current session → `204` |
| `GET` | `/auth/me` | Bearer | Current account |
| `PATCH` | `/auth/me` | Bearer | Update `email`, `full_name`, or password (`current_password` + `new_password`; revokes other sessions) |
| `DELETE` | `/auth/me` | Bearer | Delete account, all rows and all files → `204` |

### Users (admin only — `role = "admin"`)

| Method | Path | Description |
| --- | --- | --- |
| `GET` | `/users?search=&skip=&limit=` | List users → `{total, items}` |
| `GET` | `/users/{user_id}` | Get a user |
| `PATCH` | `/users/{user_id}` | Update `email`, `full_name`, `role`, `is_active` (cannot change/deactivate self or modify guest) |
| `DELETE` | `/users/{user_id}` | Delete user + data/files (cannot delete self or guest) |

### Sessions

| Method | Path | Description |
| --- | --- | --- |
| `GET` | `/sessions` | My sessions (token secrets are never listed) |
| `GET` | `/sessions/{session_id}` | One of my sessions |
| `DELETE` | `/sessions` | Revoke all my sessions except the current one → `{revoked: n}` |
| `DELETE` | `/sessions/{session_id}` | Revoke one session (logout that device) → `204` |

### Images — upload & CRUD

| Method | Path | Description |
| --- | --- | --- |
| `POST` | **`/upload`** | multipart `file` (PNG/JPG, max 10 MB) → `201 {image_id, image_url, …}` |
| `GET` | `/images?search=&skip=&limit=` | List my images → `{total, items}` |
| `GET` | `/images/{image_id}` | Get image metadata |
| `PATCH` | `/images/{image_id}` | Rename: `{original_filename}` (no path separators allowed) |
| `DELETE` | `/images/{image_id}` | Delete image + its predictions + metrics + files → `204` |
| `GET` | `/files/uploads/{stored_filename}` | Serves the original image (static) |

### Predictions — predict, results, history, CRUD

| Method | Path | Description |
| --- | --- | --- |
| `POST` | **`/predict`** | Body `{image_id}` (optional `notes`) → `201 {id, status, mask_url, area, volume, confidence, model_name, model_version, processing_ms, created_at}`. Returns `502` if the ML service fails and fallback is disabled (the failed attempt is still stored). |
| `GET` | **`/results/{prediction_id}`** | Get the result of a prediction (also available as `GET /predictions/{prediction_id}`) |
| `GET` | **`/history?limit=&offset=`** | View my completed predictions, newest first → `[{id, image_id, image_url, mask_url, area, volume, created_at}]` |
| `GET` | `/predictions?status=&skip=&limit=` | All my predictions incl. `pending` / `failed` → `{total, items}` |
| `PATCH` | `/predictions/{prediction_id}` | Update `notes` |
| `DELETE` | `/predictions/{prediction_id}` | Delete prediction + metrics + mask file → `204` |
| `GET` | `/predictions/{prediction_id}/metrics` | Metrics recorded for a prediction |
| `GET` | `/files/masks/{mask_filename}` | Serves the predicted mask PNG (static) |

### Metrics — CRUD

| Method | Path | Description |
| --- | --- | --- |
| `POST` | `/metrics` | Body `{prediction_id, name, value, unit?}` → `201` (409 on duplicate name for that prediction) |
| `GET` | `/metrics?prediction_id=&skip=&limit=` | List metrics (mine, or of one owned prediction) → `{total, items}` |
| `GET` | `/metrics/{metric_id}` | Get a metric |
| `PATCH` | `/metrics/{metric_id}` | Update `value` and/or `unit` |
| `DELETE` | `/metrics/{metric_id}` | Delete a metric → `204` |

### Health

| Method | Path | Description |
| --- | --- | --- |
| `GET` | `/` | Service name, version, links |
| `GET` | `/health` | Checks database with `SELECT 1` → `{"status":"ok","database":"up","version":"1.0.0"}` |

---

## Frontend contract (already matched)

`frontend/api.js` calls three endpoints; responses have exactly the fields it reads:

```jsonc
// POST /upload  (form-data: file)
{ "image_id": 1, "image_url": "/files/uploads/ab12….png", "...": "..." }

// POST /predict  ({ "image_id": 1 })
{ "id": 1, "image_id": 1, "status": "completed",
  "mask_url": "/files/masks/mask_9cf4….png", "area": 29.09, "volume": 14.545,
  "confidence": 0.92, "model_name": "mock-unet-segmenter", "processing_ms": 81.2, "created_at": "…" }

// GET /history
[ { "id": 1, "image_id": 1, "image_url": "/files/uploads/…", "mask_url": "/files/masks/…",
    "area": 29.09, "volume": 14.545, "created_at": "2026-12-17T11:37:25+08:00" } ]
```

Relative URLs (`/files/...`) are served under `http://localhost:8000`; the frontend prepends `API_BASE`.
Errors always look like `{"detail": "human readable message"}` — `api.js` displays `detail` directly.
CORS is enabled for `http://localhost:5500` (configurable via `CORS_ORIGINS`).

---

## Calling the machine learning service

`app/services/ml_client.py` sends the uploaded image to the ML service and validates what comes back.

**Request (backend → ML service)**

```
POST {ML_SERVICE_URL}/predict        (multipart/form-data, field name: file)
[optional header: X-API-Key: <ML_API_KEY>]
```

**Expected response (`200 OK`, JSON)**

```json
{
  "mask_png_base64": "<base64 PNG mask, same size as the input image>",
  "area": 29.09,
  "volume": 14.545,
  "confidence": 0.92,
  "model_name": "unet-segmentation",
  "model_version": "1.0.0"
}
```

- `mask_png_base64` (or `mask_base64` / `mask`, data URLs accepted) is **required**; the backend decodes it, requires a valid PNG, resizes it with nearest-neighbour if its size differs from the input image, and stores it in `storage/masks/`.
- `area` (mm²) and `volume` (mm³) are **required**, finite and ≥ 0.
- `confidence` is optional but must be within `0..1`; `model_name` / `model_version` are optional metadata.
- Non-2xx status, timeout (`ML_TIMEOUT_SECONDS`), connection failures or an invalid payload are all treated as **ML service errors**.

**Fallback:** if `ML_FALLBACK_ENABLED=true` (default) and the ML service is unavailable, a small built-in Otsu-threshold segmenter (`app/services/fallback_segmenter.py`) is used so the UI keeps working — its predictions are clearly marked `model_name="fallback-otsu-threshold"`. Set `ML_FALLBACK_ENABLED=false` to surface the real error (`502`) instead.

**Test the contract without the real model:** `tools/mock_ml_service.py` implements exactly this contract:

```bash
python tools/mock_ml_service.py          # serves on http://localhost:8001
```

The backend records for every call: `status`, `mask_filename`, `area`, `volume`, `confidence`, `model_name`, `model_version`, `processing_ms`, plus `pending → completed/failed` lifecycle and `error_message` on failure.

---

## Data validation & error handling

**Request bodies (Pydantic, `extra="forbid"` → unknown fields rejected)**
- `username`: 3–50 chars, `A-Z a-z 0-9 _ . -`, `guest` reserved; `email` valid email address; `password`: 8–128 chars with at least one letter and one number; `full_name` ≤ 120 chars.
- Unique username/email (case-insensitive) → `409`.
- `image_id` must be a positive integer; `notes` ≤ 1000 chars; metric `name` must match `^[a-z][a-z0-9_]{0,49}$`; metric `value` must be a finite number; `unit` ≤ 20 chars.
- Validation failures return `422` with a readable string in `detail`, e.g.
  `{"detail": "Validation error: password: Value error, Password must contain at least one letter and one number"}`.

**Uploaded files (`app/services/storage.py`)**
- Max size `MAX_UPLOAD_MB` (10 MB) → `413` for larger files (read with a byte cap, never buffered fully).
- The real format is detected with Pillow (not trusted from the browser): PNG or JPEG only, full pixel decode to reject corrupt/truncated files, dimension limit `MAX_IMAGE_PIXELS` (40 MP, decompression-bomb protection), declared MIME type must match the actual format → otherwise `400`.
- Stored under a random UUID file name (the client-supplied name is never used as a path → no path traversal).

**Status codes:** `400` bad file/logic error, `401` missing/expired/invalid token, `403` not the owner / disabled account / not admin, `404` resource not found, `409` conflict (duplicate username/email/metric), `413` file too large, `422` schema validation, `502` ML service failure, `503` database unavailable.

**Ownership:** every image, prediction and metric is scoped to its owner (`user_id`); other users get `403` (or `404` for sessions). Admins can read everything.

---

## Getting started

### Option A — Docker Compose (everything: PostgreSQL + backend + mock ML + frontend)

From the `final/` folder:

```bash
docker compose up --build
```

- Backend: http://localhost:8000 (docs at http://localhost:8000/docs)
- Frontend: http://localhost:5500
- PostgreSQL: `localhost:5432` (`segmentation` / `segmentation` / `segmentation`)
- `ml-service` container runs the mock ML contract; replace it with the real ML service image/URL when available.

### Option B — Run locally

**1. PostgreSQL database** (Docker example, or use an existing PostgreSQL server)

```bash
docker run --name seg-postgres -e POSTGRES_USER=postgres -e POSTGRES_PASSWORD=postgres \
  -e POSTGRES_DB=segmentation -p 5432:5432 -d postgres:16-alpine
```

**2. Python environment** (from `backend/`)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env    # edit DATABASE_URL if your PostgreSQL credentials differ
```

**3. Start the ML service** — either the real model service on port 8001, or the mock for a demo:

```powershell
python tools\mock_ml_service.py
```

**4. Start the backend**

```powershell
uvicorn app.main:app --reload --port 8000
```

Tables are created automatically on first startup (`users`, `sessions`, `images`, `predictions`, `metrics`).

**5. Start the frontend** (from `frontend/`)

```powershell
python -m http.server 5500
```

Open http://localhost:5500 → upload an image → Analyze → check History.

---

## Configuration (environment variables / `backend/.env`)

| Variable | Default | Meaning |
| --- | --- | --- |
| `DATABASE_URL` | `postgresql+psycopg://postgres:postgres@localhost:5432/segmentation` | PostgreSQL connection string |
| `ML_SERVICE_URL` | `http://localhost:8001` | Base URL of the ML service (`/predict` is appended) |
| `ML_TIMEOUT_SECONDS` | `60` | HTTP timeout for the ML call |
| `ML_API_KEY` | unset | Optional shared secret sent as `X-API-Key` |
| `ML_FALLBACK_ENABLED` | `true` | Use the built-in threshold segmenter when the ML service is down |
| `CORS_ORIGINS` | `*` | Comma-separated allowed origins (e.g. `http://localhost:5500`) |
| `MAX_UPLOAD_MB` | `10` | Maximum upload size |
| `MAX_IMAGE_PIXELS` | `40000000` | Maximum width × height of an uploaded image |
| `STORAGE_DIR` | `backend/storage` | Where `uploads/` and `masks/` live |
| `SESSION_TTL_HOURS` | `24` | Login session lifetime |
| `ADMIN_USERNAME` / `ADMIN_EMAIL` / `ADMIN_PASSWORD` | unset | If all set, an admin account is created on startup |
| `ML_FALLBACK_PIXEL_SIZE_MM` / `ML_FALLBACK_SLICE_THICKNESS_MM` | `0.1` / `0.5` | Scale used by the fallback segmenter to convert pixels → mm²/mm³ |

---

## Tests

```powershell
cd backend
pytest -q
```

- 19 end-to-end tests cover: root/health, OpenAPI routes, CORS, anonymous frontend flow, register/login/logout/profile/password/delete-account, validation errors, duplicate handling, sessions lifecycle & isolation, upload validation (wrong type, fake PNG, mismatch, truncated, empty, oversized), PNG/JPEG upload, images CRUD + isolation, predict validation, results + auto metrics + predictions CRUD, metrics CRUD, ML service failure recorded as `failed` (502), fallback segmenter, admin user management.
- The ML service is represented by `tools/mock_ml_service.py`, started automatically on a random port by `tests/conftest.py`.
- By default tests use a temporary SQLite database so they need no setup. To run them against **PostgreSQL**:

```powershell
$env:TEST_DATABASE_URL = "postgresql+psycopg://postgres:postgres@localhost:5432/segmentation_test"
pytest -q
```

---

## Notes & limitations

- **Anonymous guest:** the provided frontend has no login screen, so requests without a token are mapped to one shared `guest` account/session. Registered users (via `/auth/*`) get private data. In a multi-user production setup, add a login page and always send the bearer token.
- **Local file storage:** images/masks are stored on disk under `STORAGE_DIR` and served by the backend; for multiple backend workers/instances use a shared volume or object storage.
- **Schema creation:** tables are created with `Base.metadata.create_all` at startup; for schema evolution add Alembic migrations.
- **Fallback vs real ML:** the fallback segmenter is a demo safety net, not a trained model — predictions that used it carry `model_name="fallback-otsu-threshold"` so they can be told apart from real model output.