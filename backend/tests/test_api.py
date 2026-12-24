"""End-to-end API tests covering routes, CRUD, validation and ML service calls."""

import socket


def _closed_port() -> int:
    """A localhost port with nothing listening on it."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _upload(client, png_bytes, headers=None, filename="sample.png", content_type="image/png"):
    return client.post(
        "/upload",
        files={"file": (filename, png_bytes, content_type)},
        headers=headers or {},
    )


def _upload_and_predict(client, make_png, headers=None):
    upload = _upload(client, make_png(), headers=headers)
    assert upload.status_code == 201, upload.text
    image_id = upload.json()["image_id"]
    prediction = client.post("/predict", json={"image_id": image_id}, headers=headers or {})
    assert prediction.status_code == 201, prediction.text
    return upload.json(), prediction.json()


# ---------------------------------------------------------------------------
# Basic service endpoints / contract with the frontend
# ---------------------------------------------------------------------------

def test_root_and_health(client):
    root = client.get("/")
    assert root.status_code == 200
    assert root.json()["status"] == "ok"

    health = client.get("/health")
    assert health.status_code == 200
    assert health.json() == {"status": "ok", "database": "up", "version": "1.0.0"}


def test_openapi_exposes_required_routes(client):
    schema = client.get("/openapi.json").json()
    paths = schema["paths"]
    assert "post" in paths["/upload"]
    assert "post" in paths["/predict"]
    assert "get" in paths["/results/{prediction_id}"]
    assert "get" in paths["/history"]
    for path in ("/auth/register", "/auth/login", "/auth/me", "/sessions", "/users", "/images", "/metrics"):
        assert path in paths, f"missing route {path}"


def test_cors_allows_frontend_origin(client):
    response = client.options(
        "/upload",
        headers={
            "Origin": "http://localhost:5500",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )
    assert response.status_code == 200
    assert response.headers.get("access-control-allow-origin") in ("*", "http://localhost:5500")


def test_anonymous_frontend_flow(client, make_png):
    """Exactly the calls the existing frontend makes: no auth headers at all."""
    upload = _upload(client, make_png())
    assert upload.status_code == 201, upload.text
    upload_body = upload.json()
    assert isinstance(upload_body["image_id"], int)
    assert upload_body["image_url"].startswith("/files/uploads/")

    # uploaded original is served
    original = client.get(upload_body["image_url"])
    assert original.status_code == 200
    assert original.headers["content-type"] == "image/png"

    prediction = client.post("/predict", json={"image_id": upload_body["image_id"]})
    assert prediction.status_code == 201, prediction.text
    result = prediction.json()
    assert result["mask_url"].startswith("/files/masks/")
    assert result["area"] == 10.24   # 32x32 px * (0.1 mm)^2
    assert result["volume"] == 5.12  # area * 0.5 mm slice thickness
    assert result["model_name"] == "mock-unet-segmenter"  # proves the ML service was called
    assert result["status"] == "completed"

    # predicted mask is served
    mask = client.get(result["mask_url"])
    assert mask.status_code == 200
    assert mask.headers["content-type"] == "image/png"
    assert mask.content[:8] == b"\x89PNG\r\n\x1a\n"

    # results endpoint
    fetched = client.get(f"/results/{result['id']}")
    assert fetched.status_code == 200
    assert fetched.json()["area"] == result["area"]

    # history endpoint used by history.html
    history = client.get("/history")
    assert history.status_code == 200
    items = history.json()
    assert isinstance(items, list)
    matching = [item for item in items if item["id"] == result["id"]]
    assert len(matching) == 1
    item = matching[0]
    assert set(item) == {"id", "image_id", "image_url", "mask_url", "area", "volume", "created_at"}
    assert item["image_url"] == upload_body["image_url"]
    assert item["mask_url"] == result["mask_url"]


# ---------------------------------------------------------------------------
# Auth / users / sessions
# ---------------------------------------------------------------------------

def test_register_login_profile_password_logout_delete(client, make_png):
    username = "alice_reg"
    password = "Passw0rd123"
    created = client.post(
        "/auth/register",
        json={"username": username, "email": "alice_reg@example.com", "password": password, "full_name": "Alice"},
    )
    assert created.status_code == 201, created.text
    body = created.json()
    user_id = body["id"]
    assert body["username"] == username
    assert body["role"] == "user"
    assert "hashed_password" not in body and "password" not in body

    # login with username, and with email
    login = client.post("/auth/login", json={"username": username, "password": password})
    assert login.status_code == 200
    token = login.json()["access_token"]
    assert login.json()["token_type"] == "bearer"
    assert client.post("/auth/login", json={"username": "alice_reg@example.com", "password": password}).status_code == 200

    headers = {"Authorization": f"Bearer {token}"}
    me = client.get("/auth/me", headers=headers)
    assert me.status_code == 200 and me.json()["username"] == username

    # X-Session-Token header also works
    assert client.get("/auth/me", headers={"X-Session-Token": token}).status_code == 200

    # second session for the password-change revocation check
    second = client.post("/auth/login", json={"username": username, "password": password}).json()["access_token"]
    second_headers = {"Authorization": f"Bearer {second}"}

    # update profile
    updated = client.patch("/auth/me", json={"full_name": "Alice Updated"}, headers=headers)
    assert updated.status_code == 200 and updated.json()["full_name"] == "Alice Updated"

    # wrong current password is rejected
    bad = client.patch(
        "/auth/me", json={"current_password": "WrongPass1", "new_password": "NewPassw0rd1"}, headers=headers
    )
    assert bad.status_code == 400

    # valid password change revokes other sessions
    changed = client.patch(
        "/auth/me", json={"current_password": password, "new_password": "NewPassw0rd1"}, headers=headers
    )
    assert changed.status_code == 200
    assert client.get("/auth/me", headers=second_headers).status_code == 401
    assert client.get("/auth/me", headers=headers).status_code == 200
    assert client.post("/auth/login", json={"username": username, "password": password}).status_code == 401
    assert client.post("/auth/login", json={"username": username, "password": "NewPassw0rd1"}).status_code == 200

    # upload + predict, then delete account: rows and files are cleaned up
    upload = _upload(client, make_png(), headers=headers).json()
    prediction = client.post("/predict", json={"image_id": upload["image_id"]}, headers=headers).json()
    deleted = client.delete("/auth/me", headers=headers)
    assert deleted.status_code == 204
    assert client.get("/auth/me", headers=headers).status_code == 401
    assert client.post("/auth/login", json={"username": username, "password": "NewPassw0rd1"}).status_code == 401
    assert client.get(upload["image_url"]).status_code == 404
    assert client.get(prediction["mask_url"]).status_code == 404
    assert client.get(f"/users/{user_id}", headers=headers).status_code == 401


def test_register_validation_errors_are_readable(client):
    base = {"username": "valid_name", "email": "valid@example.com", "password": "Passw0rd123"}

    bad_username = client.post("/auth/register", json={**base, "username": "a"})
    assert bad_username.status_code == 422
    detail = bad_username.json()["detail"]
    assert isinstance(detail, str) and detail.startswith("Validation error:")

    bad_email = client.post("/auth/register", json={**base, "email": "not-an-email"})
    assert bad_email.status_code == 422 and isinstance(bad_email.json()["detail"], str)

    short_password = client.post("/auth/register", json={**base, "password": "abc1"})
    assert short_password.status_code == 422

    weak_password = client.post("/auth/register", json={**base, "password": "onlyletters"})
    assert weak_password.status_code == 422
    assert "letter and one number" in weak_password.json()["detail"]

    reserved = client.post("/auth/register", json={**base, "username": "guest"})
    assert reserved.status_code == 422

    extra_field = client.post("/auth/register", json={**base, "is_admin": True})
    assert extra_field.status_code == 422

    bad_pattern = client.post("/auth/register", json={**base, "username": "bad name!"})
    assert bad_pattern.status_code == 422


def test_register_duplicate_and_login_failures(client):
    username = "bob_dup"
    payload = {"username": username, "email": "bob_dup@example.com", "password": "Passw0rd123"}
    assert client.post("/auth/register", json=payload).status_code == 201

    duplicate_name = client.post(
        "/auth/register", json={**payload, "email": "other@example.com"}
    )
    assert duplicate_name.status_code == 409

    duplicate_email = client.post(
        "/auth/register", json={**payload, "username": "other_name"}
    )
    assert duplicate_email.status_code == 409

    wrong = client.post("/auth/login", json={"username": username, "password": "WrongPassw0rd1"})
    assert wrong.status_code == 401
    unknown = client.post("/auth/login", json={"username": "nobody_here", "password": "Passw0rd123"})
    assert unknown.status_code == 401

    # guest account can never log in
    assert client.post("/auth/login", json={"username": "guest", "password": "anything123"}).status_code == 401

    # bad token
    assert client.get("/auth/me", headers={"Authorization": "Bearer not-a-real-token"}).status_code == 401


def test_session_management(client, make_user):
    user = make_user("sess")
    t1_headers = user["headers"]

    # create two more sessions
    t2 = client.post("/auth/login", json={"username": user["username"], "password": user["password"]}).json()["access_token"]
    t3 = client.post("/auth/login", json={"username": user["username"], "password": user["password"]}).json()["access_token"]
    t2_headers = {"Authorization": f"Bearer {t2}"}
    t3_headers = {"Authorization": f"Bearer {t3}"}

    sessions = client.get("/sessions", headers=t1_headers)
    assert sessions.status_code == 200
    items = sessions.json()
    assert len(items) >= 3
    assert all(item["user_id"] == user["id"] for item in items)
    assert all("token" not in item for item in items)  # token secrets are never listed

    # newest first -> first item is t3's session; revoke it
    newest_id = items[0]["id"]
    assert client.get(f"/sessions/{newest_id}", headers=t1_headers).status_code == 200
    assert client.delete(f"/sessions/{newest_id}", headers=t1_headers).status_code == 204
    assert client.get("/auth/me", headers=t3_headers).status_code == 401
    assert client.get("/auth/me", headers=t2_headers).status_code == 200

    # revoke all other sessions (t2)
    revoked = client.delete("/sessions", headers=t1_headers)
    assert revoked.status_code == 200 and revoked.json()["revoked"] == 1
    assert client.get("/auth/me", headers=t2_headers).status_code == 401
    assert client.get("/auth/me", headers=t1_headers).status_code == 200

    # other users cannot see/revoke my sessions
    other = make_user("sess_other")
    assert client.get(f"/sessions/{newest_id}", headers=other["headers"]).status_code == 404
    assert client.delete(f"/sessions/{newest_id}", headers=other["headers"]).status_code == 404

    # logout
    assert client.post("/auth/logout", headers=t1_headers).status_code == 204
    assert client.get("/auth/me", headers=t1_headers).status_code == 401
    assert client.post("/auth/logout", headers=t1_headers).status_code == 401  # already revoked


# ---------------------------------------------------------------------------
# Upload validation and images CRUD
# ---------------------------------------------------------------------------

def test_upload_rejects_invalid_files(client, make_png):
    headers = {}  # guest

    not_image = client.post("/upload", files={"file": ("notes.txt", b"hello world", "text/plain")}, headers=headers)
    assert not_image.status_code == 400
    assert "PNG or JPG" in not_image.json()["detail"]

    # claims to be a PNG but the bytes are garbage
    fake_png = client.post("/upload", files={"file": ("fake.png", b"this is not a png", "image/png")}, headers=headers)
    assert fake_png.status_code == 400

    # valid PNG bytes but declared as JPEG -> mismatch
    mismatch = client.post("/upload", files={"file": ("photo.jpg", make_png(fmt="PNG"), "image/jpeg")}, headers=headers)
    assert mismatch.status_code == 400
    assert "does not match" in mismatch.json()["detail"]

    # truncated PNG (header ok, pixel data cut)
    truncated = client.post(
        "/upload", files={"file": ("cut.png", make_png()[:60], "image/png")}, headers=headers
    )
    assert truncated.status_code == 400

    empty = client.post("/upload", files={"file": ("empty.png", b"", "image/png")}, headers=headers)
    assert empty.status_code == 400


def test_upload_rejects_oversized_file(client, settings):
    oversized = b"\x00" * (settings.max_upload_bytes + 1)
    response = client.post("/upload", files={"file": ("big.png", oversized, "image/png")})
    assert response.status_code == 413
    assert "too large" in response.json()["detail"].lower()


def test_upload_accepts_png_and_jpeg(client, make_png):
    png = _upload(client, make_png(fmt="PNG"), filename="scan.png")
    assert png.status_code == 201, png.text
    assert png.json()["content_type"] == "image/png"
    assert png.json()["width"] == 64 and png.json()["height"] == 64
    assert png.json()["original_filename"] == "scan.png"

    jpeg = _upload(client, make_png(fmt="JPEG"), filename="scan.jpg", content_type="image/jpeg")
    assert jpeg.status_code == 201, jpeg.text
    assert jpeg.json()["content_type"] == "image/jpeg"
    assert jpeg.json()["image_url"].endswith(".jpg")


def test_images_crud_and_isolation(client, make_png, make_user):
    owner = make_user("img_owner")
    other = make_user("img_other")

    first = _upload(client, make_png(), headers=owner["headers"], filename="first.png").json()
    second = _upload(client, make_png(80, 80), headers=owner["headers"], filename="second.png").json()
    assert first["image_id"] != second["image_id"]

    listing = client.get("/images", headers=owner["headers"])
    assert listing.status_code == 200
    assert listing.json()["total"] == 2
    assert {item["original_filename"] for item in listing.json()["items"]} == {"first.png", "second.png"}

    search = client.get("/images", params={"search": "second"}, headers=owner["headers"]).json()
    assert search["total"] == 1 and search["items"][0]["id"] == second["image_id"]

    got = client.get(f"/images/{first['image_id']}", headers=owner["headers"])
    assert got.status_code == 200
    assert got.json()["sha256"] == first["sha256"]

    renamed = client.patch(f"/images/{first['image_id']}", json={"original_filename": "renamed.png"}, headers=owner["headers"])
    assert renamed.status_code == 200 and renamed.json()["original_filename"] == "renamed.png"

    traversal = client.patch(
        f"/images/{first['image_id']}", json={"original_filename": "../evil.png"}, headers=owner["headers"]
    )
    assert traversal.status_code == 422

    # another user cannot read, rename or delete my image
    assert client.get(f"/images/{first['image_id']}", headers=other["headers"]).status_code == 403
    assert client.patch(
        f"/images/{first['image_id']}", json={"original_filename": "x.png"}, headers=other["headers"]
    ).status_code == 403
    assert client.delete(f"/images/{first['image_id']}", headers=other["headers"]).status_code == 403
    assert client.get("/images", headers=other["headers"]).json()["total"] == 0

    # deleting an image also removes its predictions, metrics and files
    prediction = client.post("/predict", json={"image_id": first["image_id"]}, headers=owner["headers"]).json()
    assert client.delete(f"/images/{first['image_id']}", headers=owner["headers"]).status_code == 204
    assert client.get(f"/images/{first['image_id']}", headers=owner["headers"]).status_code == 404
    assert client.get(first["image_url"]).status_code == 404
    assert client.get(prediction["mask_url"]).status_code == 404
    assert client.get(f"/results/{prediction['id']}", headers=owner["headers"]).status_code == 404
    assert client.delete(f"/images/{first['image_id']}", headers=owner["headers"]).status_code == 404
    assert client.get(f"/images/{first['image_id']}", headers=owner["headers"]).status_code == 404  # sanity


# ---------------------------------------------------------------------------
# Predictions: results, history, update, delete, metrics
# ---------------------------------------------------------------------------

def test_predict_validation_and_unknown_image(client, make_user):
    user = make_user("pred_bad")
    headers = user["headers"]

    missing = client.post("/predict", json={"image_id": 999999}, headers=headers)
    assert missing.status_code == 404

    bad_type = client.post("/predict", json={"image_id": "abc"}, headers=headers)
    assert bad_type.status_code == 422
    assert isinstance(bad_type.json()["detail"], str)

    zero = client.post("/predict", json={"image_id": 0}, headers=headers)
    assert zero.status_code == 422

    extra = client.post("/predict", json={"image_id": 1, "unexpected": True}, headers=headers)
    assert extra.status_code == 422

    no_body = client.post("/predict", headers=headers)
    assert no_body.status_code == 422


def test_predict_other_users_image_is_forbidden(client, make_png, make_user):
    owner = make_user("pred_owner")
    other = make_user("pred_other")
    upload = _upload(client, make_png(), headers=owner["headers"]).json()

    response = client.post("/predict", json={"image_id": upload["image_id"]}, headers=other["headers"])
    assert response.status_code == 403

    # guest also cannot predict on a registered user's image
    assert client.post("/predict", json={"image_id": upload["image_id"]}).status_code == 403


def test_prediction_results_metrics_and_crud(client, make_png, make_user):
    user = make_user("pred_crud")
    headers = user["headers"]
    upload, result = _upload_and_predict(client, make_png, headers=headers)
    prediction_id = result["id"]

    # full result
    full = client.get(f"/results/{prediction_id}", headers=headers).json()
    assert full["status"] == "completed"
    assert full["image_id"] == upload["image_id"]
    assert full["image_url"] == upload["image_url"]
    assert full["mask_url"] == result["mask_url"]
    assert full["confidence"] == 0.92
    assert full["model_name"] == "mock-unet-segmenter"
    assert full["model_version"] == "0.1.0"
    assert full["processing_ms"] >= 0
    assert full["user_id"] == user["id"]

    # the same resource is also under /predictions/{id}
    assert client.get(f"/predictions/{prediction_id}", headers=headers).status_code == 200

    # auto-created metrics
    metrics = client.get(f"/predictions/{prediction_id}/metrics", headers=headers)
    assert metrics.status_code == 200
    by_name = {m["name"]: m for m in metrics.json()}
    assert set(by_name) == {"area", "volume", "confidence", "processing_time"}
    assert by_name["area"]["value"] == 10.24 and by_name["area"]["unit"] == "mm²"
    assert by_name["volume"]["value"] == 5.12 and by_name["volume"]["unit"] == "mm³"
    assert by_name["confidence"]["value"] == 0.92

    # history scope: only my completed predictions
    history = client.get("/history", headers=headers).json()
    assert [item["id"] for item in history] == [prediction_id]

    other = make_user("pred_crud_other")
    assert client.get("/history", headers=other["headers"]).json() == []
    assert client.get(f"/results/{prediction_id}", headers=other["headers"]).status_code == 403
    assert client.get(f"/predictions/{prediction_id}/metrics", headers=other["headers"]).status_code == 403
    assert client.get(f"/predictions/{prediction_id}", headers=other["headers"]).status_code == 403

    # list predictions + filter
    listing = client.get("/predictions", headers=headers).json()
    assert listing["total"] == 1 and listing["items"][0]["id"] == prediction_id
    assert client.get("/predictions", params={"status": "failed"}, headers=headers).json()["total"] == 0
    assert client.get("/predictions", params={"status": "bogus"}, headers=headers).status_code == 422

    # update notes
    patched = client.patch(f"/predictions/{prediction_id}", json={"notes": "follow-up case"}, headers=headers)
    assert patched.status_code == 200 and patched.json()["notes"] == "follow-up case"

    # delete prediction: mask file and metrics are removed
    mask_url = result["mask_url"]
    assert client.delete(f"/predictions/{prediction_id}", headers=headers).status_code == 204
    assert client.get(f"/results/{prediction_id}", headers=headers).status_code == 404
    assert client.get(mask_url).status_code == 404
    assert client.get("/history", headers=headers).json() == []
    assert client.get(f"/metrics?prediction_id={prediction_id}", headers=headers).status_code == 404
    assert client.delete(f"/predictions/{prediction_id}", headers=headers).status_code == 404


def test_metrics_crud(client, make_png, make_user):
    user = make_user("metric")
    headers = user["headers"]
    _, result = _upload_and_predict(client, make_png, headers=headers)
    prediction_id = result["id"]

    created = client.post(
        "/metrics",
        json={"prediction_id": prediction_id, "name": "dice_score", "value": 0.91, "unit": "score"},
        headers=headers,
    )
    assert created.status_code == 201, created.text
    metric_id = created.json()["id"]

    # validation errors
    invalid_name = client.post(
        "/metrics", json={"prediction_id": prediction_id, "name": "Bad Name!", "value": 1}, headers=headers
    )
    assert invalid_name.status_code == 422
    invalid_value = client.post(
        "/metrics", json={"prediction_id": prediction_id, "name": "other", "value": "high"}, headers=headers
    )
    assert invalid_value.status_code == 422
    duplicate = client.post(
        "/metrics", json={"prediction_id": prediction_id, "name": "dice_score", "value": 0.5}, headers=headers
    )
    assert duplicate.status_code == 409

    # read
    got = client.get(f"/metrics/{metric_id}", headers=headers)
    assert got.status_code == 200 and got.json()["name"] == "dice_score"
    listing = client.get("/metrics", params={"prediction_id": prediction_id}, headers=headers).json()
    assert listing["total"] == 5  # 4 automatic + 1 custom
    assert any(item["id"] == metric_id for item in listing["items"])

    # update
    updated = client.patch(f"/metrics/{metric_id}", json={"value": 0.95, "unit": "ratio"}, headers=headers)
    assert updated.status_code == 200
    assert updated.json()["value"] == 0.95 and updated.json()["unit"] == "ratio"
    assert client.patch(f"/metrics/{metric_id}", json={}, headers=headers).status_code == 422
    assert client.patch(f"/metrics/{metric_id}", json={"value": None}, headers=headers).status_code == 422

    # isolation
    other = make_user("metric_other")
    assert client.get(f"/metrics/{metric_id}", headers=other["headers"]).status_code == 403
    assert client.patch(f"/metrics/{metric_id}", json={"value": 1}, headers=other["headers"]).status_code == 403
    assert client.delete(f"/metrics/{metric_id}", headers=other["headers"]).status_code == 403
    assert client.get("/metrics", params={"prediction_id": prediction_id}, headers=other["headers"]).status_code == 403

    # delete
    assert client.delete(f"/metrics/{metric_id}", headers=headers).status_code == 204
    assert client.get(f"/metrics/{metric_id}", headers=headers).status_code == 404


# ---------------------------------------------------------------------------
# ML service failure handling / fallback
# ---------------------------------------------------------------------------

def test_prediction_failure_is_recorded_when_fallback_disabled(client, make_png, make_user, settings, monkeypatch):
    monkeypatch.setattr(settings, "ml_service_url", f"http://127.0.0.1:{_closed_port()}")
    monkeypatch.setattr(settings, "ml_fallback_enabled", False)

    user = make_user("ml_down")
    headers = user["headers"]
    upload = _upload(client, make_png(), headers=headers).json()

    response = client.post("/predict", json={"image_id": upload["image_id"]}, headers=headers)
    assert response.status_code == 502
    assert response.json()["detail"].startswith("Prediction failed:")

    failed = client.get("/predictions", params={"status": "failed"}, headers=headers).json()
    assert failed["total"] == 1
    record = failed["items"][0]
    assert record["status"] == "failed"
    assert record["mask_url"] is None
    assert record["error_message"]
    assert client.get(f"/results/{record['id']}", headers=headers).json()["status"] == "failed"

    # failed attempts are not shown on the history page
    assert client.get("/history", headers=headers).json() == []

    # the failed prediction can be deleted
    assert client.delete(f"/predictions/{record['id']}", headers=headers).status_code == 204


def test_fallback_segmenter_used_when_ml_service_is_down(client, make_png, make_user, settings, monkeypatch):
    monkeypatch.setattr(settings, "ml_service_url", f"http://127.0.0.1:{_closed_port()}")
    monkeypatch.setattr(settings, "ml_fallback_enabled", True)

    user = make_user("ml_fallback")
    headers = user["headers"]
    upload = _upload(client, make_png(), headers=headers).json()
    response = client.post("/predict", json={"image_id": upload["image_id"]}, headers=headers)
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["model_name"] == "fallback-otsu-threshold"
    assert body["area"] == 10.24 and body["volume"] == 5.12
    assert body["confidence"] is None
    assert client.get(body["mask_url"]).status_code == 200
    # confidence metric is skipped because fallback has no confidence
    metrics = client.get(f"/predictions/{body['id']}/metrics", headers=headers).json()
    assert {m["name"] for m in metrics} == {"area", "volume", "processing_time"}


# ---------------------------------------------------------------------------
# Admin user management
# ---------------------------------------------------------------------------

def test_admin_user_management(client, make_user):
    admin_login = client.post("/auth/login", json={"username": "admin", "password": "AdminPass123"})
    assert admin_login.status_code == 200, admin_login.text
    admin_headers = {"Authorization": f"Bearer {admin_login.json()['access_token']}"}
    admin_id = admin_login.json()["user"]["id"]

    target = make_user("managed")
    target_headers = target["headers"]

    # non-admin is rejected
    assert client.get("/users", headers=target_headers).status_code == 403
    assert client.get(f"/users/{target['id']}", headers=target_headers).status_code == 403
    assert client.patch(f"/users/{target['id']}", json={"full_name": "Hacked"}, headers=target_headers).status_code == 403
    assert client.patch(f"/users/{target['id']}", json={"role": "admin"}, headers=target_headers).status_code == 403

    # admin lists and searches users
    listing = client.get("/users", params={"search": target["username"]}, headers=admin_headers)
    assert listing.status_code == 200 and listing.json()["total"] == 1
    assert client.get(f"/users/{target['id']}", headers=admin_headers).json()["username"] == target["username"]

    # admin deactivates the user -> their token stops working
    deactivated = client.patch(f"/users/{target['id']}", json={"is_active": False}, headers=admin_headers)
    assert deactivated.status_code == 200 and deactivated.json()["is_active"] is False
    assert client.get("/auth/me", headers=target_headers).status_code == 403
    assert client.post("/auth/login", json={"username": target["username"], "password": target["password"]}).status_code == 403

    # reactivate + promote
    promoted = client.patch(f"/users/{target['id']}", json={"is_active": True, "role": "admin"}, headers=admin_headers)
    assert promoted.status_code == 200 and promoted.json()["role"] == "admin"

    # admin safety rules
    assert client.patch(f"/users/{admin_id}", json={"role": "user"}, headers=admin_headers).status_code == 400
    assert client.patch(f"/users/{admin_id}", json={"is_active": False}, headers=admin_headers).status_code == 400
    assert client.delete(f"/users/{admin_id}", headers=admin_headers).status_code == 400

    # guest account is protected
    guest_list = client.get("/users", params={"search": "guest"}, headers=admin_headers).json()["items"]
    guest_id = next(u["id"] for u in guest_list if u["username"] == "guest")
    assert client.patch(f"/users/{guest_id}", json={"is_active": False}, headers=admin_headers).status_code == 400
    assert client.delete(f"/users/{guest_id}", headers=admin_headers).status_code == 400

    # delete user
    assert client.delete(f"/users/{target['id']}", headers=admin_headers).status_code == 204
    assert client.get(f"/users/{target['id']}", headers=admin_headers).status_code == 404
    assert client.delete(f"/users/{target['id']}", headers=admin_headers).status_code == 404
    assert client.post("/auth/login", json={"username": target["username"], "password": target["password"]}).status_code == 401