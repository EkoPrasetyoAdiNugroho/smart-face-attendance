import io
import json
import shutil
import cv2
import numpy as np
import httpx
from pathlib import Path
from fastapi.testclient import TestClient
from src.app import create_app

PHOTOS_DIR = Path(__file__).resolve().parent / "fixtures" / "faces"


def _make_non_face_bytes() -> bytes:
    img = np.full((300, 300, 3), 230, dtype=np.uint8)
    cv2.ellipse(img, (150, 150), (75, 95), 0, 0, 360, (180, 200, 225), -1)
    cv2.circle(img, (125, 130), 11, (25, 25, 25), -1)
    cv2.circle(img, (175, 130), 11, (25, 25, 25), -1)
    ok, buf = cv2.imencode(".jpg", img)
    assert ok
    return buf.tobytes()


def _make_webcam_frame(photo_path: Path, angle: float = 6.0) -> bytes:
    # Jarak kiosk normal: wajah sekitar 23% dari tinggi frame (di atas batas MIN_FACE_RATIO 20%).
    img = cv2.imread(str(photo_path))
    assert img is not None
    h, w = img.shape[:2]
    mat = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 0.96)
    rotated = cv2.warpAffine(img, mat, (w, h), borderMode=cv2.BORDER_REPLICATE)
    canvas = np.full((480, 640, 3), 205, dtype=np.uint8)
    resized = cv2.resize(rotated, (320, 320), interpolation=cv2.INTER_AREA)
    canvas[80:400, 160:480] = resized
    ok, buf = cv2.imencode(".jpg", canvas, [int(cv2.IMWRITE_JPEG_QUALITY), 80])
    assert ok
    return buf.tobytes()


def _make_far_frame(photo_path: Path) -> bytes:
    # Orang berdiri jauh: wajah hanya sekitar 13% dari tinggi frame 1280x720.
    img = cv2.imread(str(photo_path))
    assert img is not None
    canvas = np.full((720, 1280, 3), 205, dtype=np.uint8)
    canvas[300:560, 510:770] = cv2.resize(img, (260, 260), interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", canvas, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
    assert ok
    return buf.tobytes()


def test_scan_rejects_face_too_far_before_recognition(tmp_path: Path):
    from src.service import AttendanceService

    outbound = []

    def record(request: httpx.Request) -> httpx.Response:
        outbound.append(str(request.url))
        return httpx.Response(500, json={"error": "must not be called for a far face"})

    svc = AttendanceService(
        base_dir=tmp_path,
        enable_yolo=False,
        apilogy_transport=httpx.MockTransport(record),
        sheets_transport=httpx.MockTransport(record),
    )
    svc.update_settings({"recognition_mode": "hybrid_apilogy", "apilogy_api_key": "k", "sheets_mode": "local_only"})
    svc.enroll_employee("Eko Prasetyo", (PHOTOS_DIR / "EKOP-001.jpg").read_bytes(), employee_id="EKOP-001")

    far = svc.scan_frame(_make_far_frame(PHOTOS_DIR / "EKOP-001.jpg"))
    assert far["face_detected"] is True
    assert far["too_far"] is True
    assert far["recognized"] is False
    assert "terlalu jauh" in far["message"]
    assert outbound == []

    svc.update_settings({"min_face_ratio": 0.1})
    near_enough = svc.scan_frame(_make_far_frame(PHOTOS_DIR / "EKOP-001.jpg"))
    assert "too_far" not in near_enough


def test_enrollment_rejects_non_face_upload(tmp_path: Path):
    app = create_app(base_dir=tmp_path, enable_yolo=False)
    client = TestClient(app)
    r = client.post(
        "/api/employees",
        data={"name": "Fake Poster", "employee_id": "FAKE-01"},
        files={"photo": ("poster.jpg", io.BytesIO(_make_non_face_bytes()), "image/jpeg")},
    )
    assert r.status_code == 400


def test_local_one_sample_enrollment_two_frame_confirmation_and_separation(tmp_path: Path):
    apilogy_calls = []
    sheet_calls = []

    def mock_apilogy(request: httpx.Request) -> httpx.Response:
        apilogy_calls.append(str(request.url))
        return httpx.Response(500, json={"error": "should not be called in local mode"})

    def mock_sheets(request: httpx.Request) -> httpx.Response:
        sheet_calls.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(200, json={"ok": True})

    app = create_app(
        base_dir=tmp_path,
        enable_yolo=False,
        apilogy_transport=httpx.MockTransport(mock_apilogy),
        sheets_transport=httpx.MockTransport(mock_sheets),
    )
    client = TestClient(app)

    r_cfg = client.post(
        "/api/settings",
        json={
            "recognition_mode": "local",
            "sheets_mode": "webhook",
            "sheets_webhook_url": "https://script.google.com/macros/s/test/exec",
            "cooldown_seconds": 60,
            "confirm_frames": 2,
        },
    )
    assert r_cfg.status_code == 200

    eko_jpg = (PHOTOS_DIR / "EKOP-001.jpg").read_bytes()
    makb_jpg = (PHOTOS_DIR / "MAKB-002.jpg").read_bytes()

    assert client.post(
        "/api/employees",
        data={"name": "Eko Prasetyo", "employee_id": "EKOP-001", "department": "IT"},
        files={"photo": ("eko.jpg", io.BytesIO(eko_jpg), "image/jpeg")},
    ).status_code == 200
    assert client.post(
        "/api/employees",
        data={"name": "M Akbar Jabir", "employee_id": "MAKB-002", "department": "IT"},
        files={"photo": ("makb.jpg", io.BytesIO(makb_jpg), "image/jpeg")},
    ).status_code == 200
    assert len(sheet_calls) == 2  # 2 enroll_employee syncs

    # Interrupted streak: Frame 1 = MAKB-002, Frame 2 = EKOP-001 -> neither finalized yet!
    r_makb_1 = client.post("/api/scan", files={"frame": ("f1.jpg", io.BytesIO(_make_webcam_frame(PHOTOS_DIR / "MAKB-002.jpg")), "image/jpeg")}).json()
    assert r_makb_1["recognized"] is False
    assert r_makb_1["verifying"] is True
    assert r_makb_1["candidate_id"] == "MAKB-002"
    assert len(sheet_calls) == 2

    r_eko_1 = client.post("/api/scan", files={"frame": ("f2.jpg", io.BytesIO(_make_webcam_frame(PHOTOS_DIR / "EKOP-001.jpg", 5.0)), "image/jpeg")}).json()
    assert r_eko_1["recognized"] is False
    assert r_eko_1["verifying"] is True
    assert r_eko_1["candidate_id"] == "EKOP-001"
    assert len(sheet_calls) == 2

    # Consecutive Frame 2 of EKOP-001 -> confirmed Hadir!
    r_eko_2 = client.post("/api/scan", files={"frame": ("f3.jpg", io.BytesIO(_make_webcam_frame(PHOTOS_DIR / "EKOP-001.jpg", -4.0)), "image/jpeg")}).json()
    assert r_eko_2["recognized"] is True
    assert r_eko_2["employee"]["employee_id"] == "EKOP-001"
    assert r_eko_2["status"] == "Hadir"
    assert r_eko_2["provider"] == "yunet-sface-local"
    assert apilogy_calls == []
    assert len(sheet_calls) == 3

    # Frame 3 within cooldown -> stays recognized with cooldown_active=True without duplicate Sheet sync
    r_eko_3 = client.post("/api/scan", files={"frame": ("f4.jpg", io.BytesIO(_make_webcam_frame(PHOTOS_DIR / "EKOP-001.jpg", 2.0)), "image/jpeg")}).json()
    assert r_eko_3["recognized"] is True
    assert r_eko_3["cooldown_active"] is True
    assert len(sheet_calls) == 3


def test_legacy_320d_embeddings_auto_migrate_from_saved_photos(tmp_path: Path):
    photos_dst = tmp_path / "data" / "employees" / "photos"
    photos_dst.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(PHOTOS_DIR / "EKOP-001.jpg", photos_dst / "EKOP-001.jpg")
    legacy_db = [
        {
            "employee_id": "EKOP-001",
            "name": "Eko Prasetyo",
            "department": "IT",
            "photo_relpath": "data/employees/photos/EKOP-001.jpg",
            "detector": "opencv-haar",
            "embedding": [0.003] * 320,
            "created_at": "2026-04-20T00:00:00",
        }
    ]
    db_file = tmp_path / "data" / "employees" / "employees.json"
    db_file.write_text(json.dumps(legacy_db), encoding="utf-8")

    app = create_app(base_dir=tmp_path, enable_yolo=False)
    client = TestClient(app)
    client.post("/api/settings", json={"recognition_mode": "local", "confirm_frames": 1, "sheets_mode": "local_only"})

    r = client.post("/api/scan", files={"frame": ("w.jpg", io.BytesIO(_make_webcam_frame(PHOTOS_DIR / "EKOP-001.jpg")), "image/jpeg")}).json()
    assert r["recognized"] is True
    assert r["employee"]["employee_id"] == "EKOP-001"

    migrated = json.loads(db_file.read_text(encoding="utf-8"))
    assert migrated[0]["detector"] == "yunet-sface"
    assert len(migrated[0]["embedding"]) == 128


def test_hybrid_apilogy_mode_rejects_when_apilogy_says_different_person(tmp_path: Path):
    def mock_apilogy(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"results": {"status": "not same person", "percentage": 20}})

    app = create_app(
        base_dir=tmp_path,
        enable_yolo=False,
        apilogy_transport=httpx.MockTransport(mock_apilogy),
        sheets_transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"ok": True})),
    )
    client = TestClient(app)
    client.post(
        "/api/settings",
        json={
            "recognition_mode": "hybrid_apilogy",
            "apilogy_api_key": "k",
            "enable_liveness": False,
            "sheets_mode": "local_only",
            "allow_local_fallback": True,
            "confirm_frames": 1,
        },
    )
    eko_jpg = (PHOTOS_DIR / "EKOP-001.jpg").read_bytes()
    client.post(
        "/api/employees",
        data={"name": "Eko Prasetyo", "employee_id": "EKOP-001"},
        files={"photo": ("eko.jpg", io.BytesIO(eko_jpg), "image/jpeg")},
    )
    r = client.post("/api/scan", files={"frame": ("w.jpg", io.BytesIO(_make_webcam_frame(PHOTOS_DIR / "EKOP-001.jpg")), "image/jpeg")})
    assert r.json()["recognized"] is False


def test_hybrid_apilogy_default_skips_api_until_confirmed_and_during_cooldown(tmp_path: Path):
    apilogy_urls = []
    sheet_calls = []

    def mock_apilogy(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        apilogy_urls.append(url)
        if url.endswith("/analytics/fr/face-liveness/v3"):
            return httpx.Response(200, json={"results": [{"liveness": "real", "confidence": "0.8421"}]})
        if url.endswith("/analytics/fr/face-similarity"):
            return httpx.Response(200, json={"results": {"status": "same person", "percentage": 96.4}})
        return httpx.Response(404)

    def mock_sheets(request: httpx.Request) -> httpx.Response:
        sheet_calls.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(200, json={"ok": True})

    app = create_app(
        base_dir=tmp_path,
        enable_yolo=False,
        apilogy_transport=httpx.MockTransport(mock_apilogy),
        sheets_transport=httpx.MockTransport(mock_sheets),
    )
    client = TestClient(app)

    initial_cfg = client.get("/api/settings").json()
    assert initial_cfg["recognition_mode"] == "hybrid_apilogy"
    assert initial_cfg["enable_liveness"] is True
    assert initial_cfg["allow_local_fallback"] is False

    client.post(
        "/api/settings",
        json={
            "apilogy_api_key": "apilogy-live-key",
            "sheets_mode": "webhook",
            "sheets_webhook_url": "https://script.google.com/macros/s/test/exec",
            "cooldown_seconds": 60,
            "confirm_frames": 2,
        },
    )

    eko_jpg = (PHOTOS_DIR / "EKOP-001.jpg").read_bytes()
    makb_jpg = (PHOTOS_DIR / "MAKB-002.jpg").read_bytes()
    client.post(
        "/api/employees",
        data={"name": "Eko Prasetyo", "employee_id": "EKOP-001", "department": "IT"},
        files={"photo": ("eko.jpg", io.BytesIO(eko_jpg), "image/jpeg")},
    )
    client.post(
        "/api/employees",
        data={"name": "M Akbar Jabir", "employee_id": "MAKB-002", "department": "IT"},
        files={"photo": ("makb.jpg", io.BytesIO(makb_jpg), "image/jpeg")},
    )
    assert len(sheet_calls) == 2

    # Frame 1: local stabilizer only -> 0 Apilogy API calls!
    f1 = client.post("/api/scan", files={"frame": ("f1.jpg", io.BytesIO(_make_webcam_frame(PHOTOS_DIR / "EKOP-001.jpg", 4.0)), "image/jpeg")}).json()
    assert f1["recognized"] is False
    assert f1["verifying"] is True
    assert apilogy_urls == []

    # Frame 2: confirmed -> liveness + similarity run in parallel -> Hadir!
    f2 = client.post("/api/scan", files={"frame": ("f2.jpg", io.BytesIO(_make_webcam_frame(PHOTOS_DIR / "EKOP-001.jpg", -3.0)), "image/jpeg")}).json()
    assert f2["recognized"] is True
    assert f2["employee"]["employee_id"] == "EKOP-001"
    assert f2["similarity"] == 96.4
    assert f2["provider"] == "yunet-sface+apilogy+liveness"
    assert f2["liveness_passed"] is True
    assert set(apilogy_urls) == {
        "https://bigvision.api.apilogy.id/bigvision-fr-prod/1.0.0/analytics/fr/face-liveness/v3",
        "https://bigvision.api.apilogy.id/bigvision-fr-prod/1.0.0/analytics/fr/face-similarity",
    }
    assert len(apilogy_urls) == 2
    assert len(sheet_calls) == 3

    # Frame 3: inside cooldown -> 0 extra Apilogy calls, preserves verified similarity & provider!
    f3 = client.post("/api/scan", files={"frame": ("f3.jpg", io.BytesIO(_make_webcam_frame(PHOTOS_DIR / "EKOP-001.jpg", 2.0)), "image/jpeg")}).json()
    assert f3["recognized"] is True
    assert f3["cooldown_active"] is True
    assert f3["similarity"] == 96.4
    assert f3["provider"] == "yunet-sface+apilogy+liveness"
    assert len(apilogy_urls) == 2
    assert len(sheet_calls) == 3


def test_hybrid_apilogy_blocks_spoof_from_liveness_v3(tmp_path: Path):
    apilogy_urls = []
    sheet_calls = []

    def mock_apilogy(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        apilogy_urls.append(url)
        if url.endswith("/analytics/fr/face-liveness/v3"):
            return httpx.Response(200, json={"results": [{"liveness": "spoof", "confidence": "0.95"}]})
        return httpx.Response(200, json={"results": {"status": "same person", "percentage": 99.0}})

    app = create_app(
        base_dir=tmp_path,
        enable_yolo=False,
        apilogy_transport=httpx.MockTransport(mock_apilogy),
        sheets_transport=httpx.MockTransport(lambda r: (sheet_calls.append(1) or httpx.Response(200, json={"ok": True}))),
    )
    client = TestClient(app)
    client.post(
        "/api/settings",
        json={
            "recognition_mode": "hybrid_apilogy",
            "apilogy_api_key": "k",
            "enable_liveness": True,
            "confirm_frames": 1,
            "sheets_mode": "webhook",
            "sheets_webhook_url": "https://script.google.com/macros/s/test/exec",
        },
    )
    client.post(
        "/api/employees",
        data={"name": "Eko Prasetyo", "employee_id": "EKOP-001"},
        files={"photo": ("eko.jpg", io.BytesIO((PHOTOS_DIR / "EKOP-001.jpg").read_bytes()), "image/jpeg")},
    )
    assert len(sheet_calls) == 1  # enrollment only

    res = client.post("/api/scan", files={"frame": ("spoof.jpg", io.BytesIO(_make_webcam_frame(PHOTOS_DIR / "EKOP-001.jpg")), "image/jpeg")}).json()
    assert res["recognized"] is False
    assert res["liveness_passed"] is False
    assert "https://bigvision.api.apilogy.id/bigvision-fr-prod/1.0.0/analytics/fr/face-liveness/v3" in apilogy_urls
    assert len(sheet_calls) == 1


def test_hybrid_apilogy_rejects_cleanly_on_api_error_without_false_local_fallback(tmp_path: Path):
    sheet_calls = []

    def mock_apilogy(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"message": "Service Temporarily Unavailable"})

    app = create_app(
        base_dir=tmp_path,
        enable_yolo=False,
        apilogy_transport=httpx.MockTransport(mock_apilogy),
        sheets_transport=httpx.MockTransport(lambda r: (sheet_calls.append(1) or httpx.Response(200, json={"ok": True}))),
    )
    client = TestClient(app)
    client.post(
        "/api/settings",
        json={
            "apilogy_api_key": "k",
            "confirm_frames": 1,
            "sheets_mode": "webhook",
            "sheets_webhook_url": "https://script.google.com/macros/s/test/exec",
        },
    )
    client.post(
        "/api/employees",
        data={"name": "M Akbar Jabir", "employee_id": "MAKB-002"},
        files={"photo": ("makb.jpg", io.BytesIO((PHOTOS_DIR / "MAKB-002.jpg").read_bytes()), "image/jpeg")},
    )
    assert len(sheet_calls) == 1

    res = client.post("/api/scan", files={"frame": ("f.jpg", io.BytesIO(_make_webcam_frame(PHOTOS_DIR / "MAKB-002.jpg")), "image/jpeg")}).json()
    assert res["recognized"] is False
    assert res["api_error"]
    assert len(sheet_calls) == 1


def test_hybrid_apilogy_propagates_liveness_score_and_handles_face_not_detected(tmp_path: Path):
    def mock_ok(request: httpx.Request) -> httpx.Response:
        if str(request.url).endswith("/analytics/fr/face-liveness/v3"):
            return httpx.Response(200, json={"results": [{"liveness": "real", "confidence": "0.9999999"}]})
        return httpx.Response(200, json={"results": {"status": "same person", "percentage": 100}})

    app = create_app(
        base_dir=tmp_path,
        enable_yolo=False,
        apilogy_transport=httpx.MockTransport(mock_ok),
        sheets_transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"ok": True})),
    )
    client = TestClient(app)
    client.post(
        "/api/settings",
        json={"apilogy_api_key": "k", "confirm_frames": 1, "sheets_mode": "local_only"},
    )
    client.post(
        "/api/employees",
        data={"name": "M Akbar Jabir", "employee_id": "MAKB-002"},
        files={"photo": ("makb.jpg", io.BytesIO((PHOTOS_DIR / "MAKB-002.jpg").read_bytes()), "image/jpeg")},
    )

    saved_photo = (tmp_path / "data" / "employees" / "photos" / "MAKB-002.jpg").read_bytes()
    img = cv2.imdecode(np.frombuffer(saved_photo, dtype=np.uint8), cv2.IMREAD_COLOR)
    assert img is not None and max(img.shape[:2]) <= 720

    res = client.post("/api/scan", files={"frame": ("f.jpg", io.BytesIO(_make_webcam_frame(PHOTOS_DIR / "MAKB-002.jpg")), "image/jpeg")}).json()
    assert res["recognized"] is True
    assert res["liveness_passed"] is True
    assert res["liveness_score"] == 100.0

    def mock_not_detected(request: httpx.Request) -> httpx.Response:
        if str(request.url).endswith("/analytics/fr/face-liveness/v3"):
            return httpx.Response(400, json={"message": "image face not detected"})
        return httpx.Response(200, json={"results": {"status": "image_1 face not detected", "percentage": 0}})

    app2 = create_app(
        base_dir=tmp_path / "run2",
        enable_yolo=False,
        apilogy_transport=httpx.MockTransport(mock_not_detected),
        sheets_transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"ok": True})),
    )
    client2 = TestClient(app2)
    client2.post(
        "/api/settings",
        json={"apilogy_api_key": "k", "confirm_frames": 1, "sheets_mode": "local_only"},
    )
    client2.post(
        "/api/employees",
        data={"name": "M Akbar Jabir", "employee_id": "MAKB-002"},
        files={"photo": ("makb.jpg", io.BytesIO((PHOTOS_DIR / "MAKB-002.jpg").read_bytes()), "image/jpeg")},
    )
    res2 = client2.post("/api/scan", files={"frame": ("f.jpg", io.BytesIO(_make_webcam_frame(PHOTOS_DIR / "MAKB-002.jpg")), "image/jpeg")}).json()
    assert res2["recognized"] is False
    assert res2["liveness_passed"] is False
    assert res2["api_error"] is None
    assert "terlalu dekat" in res2["message"].lower()


def test_parallel_apilogy_and_nonblocking_sheets_sync_speedup(tmp_path: Path):
    import time
    from fastapi import BackgroundTasks
    from src.service import AttendanceService

    webhook_calls = []

    def slow_apilogy(request: httpx.Request) -> httpx.Response:
        time.sleep(0.25)
        if str(request.url).endswith("/analytics/fr/face-liveness/v3"):
            return httpx.Response(200, json={"results": [{"liveness": "real", "confidence": "0.98"}]})
        return httpx.Response(200, json={"results": {"status": "same person", "percentage": 97.5}})

    def slow_sheets(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        if body.get("action") == "attendance":
            time.sleep(0.4)
        webhook_calls.append(body)
        return httpx.Response(200, json={"ok": True})

    svc = AttendanceService(
        base_dir=tmp_path,
        enable_yolo=False,
        apilogy_transport=httpx.MockTransport(slow_apilogy),
        sheets_transport=httpx.MockTransport(slow_sheets),
    )
    svc.update_settings(
        {
            "recognition_mode": "hybrid_apilogy",
            "apilogy_api_key": "k",
            "enable_liveness": True,
            "confirm_frames": 1,
            "cooldown_seconds": 0,
            "sheets_mode": "webhook",
            "sheets_webhook_url": "https://script.google.com/macros/s/test/exec",
        }
    )
    svc.enroll_employee("Eko Prasetyo", (PHOTOS_DIR / "EKOP-001.jpg").read_bytes(), employee_id="EKOP-001")
    assert len(webhook_calls) == 1  # enrollment sync

    frame = _make_webcam_frame(PHOTOS_DIR / "EKOP-001.jpg")
    bg = BackgroundTasks()
    t0 = time.perf_counter()
    res = svc.scan_frame(frame, background_tasks=bg)
    elapsed = time.perf_counter() - t0

    assert res["recognized"] is True
    assert res["liveness_passed"] is True
    assert res["similarity"] == 97.5
    # Both 0.25s Apilogy calls ran in parallel + 0.4s webhook was deferred to BackgroundTasks
    assert elapsed < 0.55, f"Expected parallel Apilogy + deferred Sheets (<0.55s), got {elapsed:.3f}s"
    assert len(webhook_calls) == 1  # webhook not yet executed synchronously
    assert len(bg.tasks) == 1
    assert (tmp_path / "data" / "attendance" / "attendance_log.csv").exists()

    # Running scheduled background task completes remote webhook sync
    task = bg.tasks[0]
    task.func(*task.args, **task.kwargs)
    assert len(webhook_calls) == 2
    assert webhook_calls[1]["action"] == "attendance"
    assert "EKOP-001" in svc._prepared_ref_cache


def test_async_verify_returns_instantly_and_commits_after_background_apilogy(tmp_path: Path):
    import time

    apilogy_calls = []
    sheet_calls = []

    def slow_apilogy(request: httpx.Request) -> httpx.Response:
        apilogy_calls.append(str(request.url))
        time.sleep(1.0)
        if str(request.url).endswith("/analytics/fr/face-liveness/v3"):
            return httpx.Response(200, json={"results": [{"liveness": "real", "confidence": "0.97"}]})
        return httpx.Response(200, json={"results": {"status": "same person", "percentage": 98.2}})

    def mock_sheets(request: httpx.Request) -> httpx.Response:
        sheet_calls.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(200, json={"ok": True})

    app = create_app(
        base_dir=tmp_path,
        enable_yolo=False,
        apilogy_transport=httpx.MockTransport(slow_apilogy),
        sheets_transport=httpx.MockTransport(mock_sheets),
    )
    client = TestClient(app)
    client.post(
        "/api/settings",
        json={
            "recognition_mode": "hybrid_apilogy",
            "apilogy_api_key": "k",
            "enable_liveness": True,
            "confirm_frames": 1,
            "cooldown_seconds": 60,
            "sheets_mode": "webhook",
            "sheets_webhook_url": "https://script.google.com/macros/s/test/exec",
        },
    )
    client.post(
        "/api/employees",
        data={"name": "Eko Prasetyo", "employee_id": "EKOP-001"},
        files={"photo": ("eko.jpg", io.BytesIO((PHOTOS_DIR / "EKOP-001.jpg").read_bytes()), "image/jpeg")},
    )
    assert len(sheet_calls) == 1  # enrollment only

    frame = _make_webcam_frame(PHOTOS_DIR / "EKOP-001.jpg")
    t0 = time.perf_counter()
    r1 = client.post("/api/scan", data={"async_verify": "true"}, files={"frame": ("f.jpg", io.BytesIO(frame), "image/jpeg")}).json()
    elapsed = time.perf_counter() - t0

    # Jalur sinkron butuh >= 2 detik (liveness + compare, masing-masing 1 detik); jalur async harus kembali sebelum satu panggilan remote selesai.
    assert elapsed < 1.0, f"Expected instant async_verify response (<1.0s), got {elapsed:.3f}s"
    assert r1["verifying_remote"] is True
    assert r1["recognized"] is False
    job_id = r1["job_id"]
    assert len(sheet_calls) == 1  # NOT written to Sheet until Apilogy finishes!

    # Second scan while job is in-flight returns same job_id without duplicate Apilogy calls
    r_dup = client.post("/api/scan", data={"async_verify": "true"}, files={"frame": ("f.jpg", io.BytesIO(frame), "image/jpeg")}).json()
    assert r_dup["verifying_remote"] is True
    assert r_dup["job_id"] == job_id

    # Poll until background Apilogy finishes
    job = None
    for _ in range(100):
        job = client.get(f"/api/scan/status/{job_id}").json()
        if job["status"] != "verifying":
            break
        time.sleep(0.05)

    assert job is not None and job["status"] == "verified"
    assert job["result"]["recognized"] is True
    assert job["result"]["similarity"] == 98.2
    assert len(apilogy_calls) == 2
    assert len(sheet_calls) == 2


def test_async_verify_rejects_spoof_without_writing_attendance(tmp_path: Path):
    import time

    sheet_calls = []

    def spoof_apilogy(request: httpx.Request) -> httpx.Response:
        if str(request.url).endswith("/analytics/fr/face-liveness/v3"):
            return httpx.Response(200, json={"results": [{"liveness": "spoof", "confidence": "0.94"}]})
        return httpx.Response(200, json={"results": {"status": "same person", "percentage": 99.0}})

    app = create_app(
        base_dir=tmp_path,
        enable_yolo=False,
        apilogy_transport=httpx.MockTransport(spoof_apilogy),
        sheets_transport=httpx.MockTransport(lambda r: (sheet_calls.append(1) or httpx.Response(200, json={"ok": True}))),
    )
    client = TestClient(app)
    client.post(
        "/api/settings",
        json={
            "recognition_mode": "hybrid_apilogy",
            "apilogy_api_key": "k",
            "enable_liveness": True,
            "confirm_frames": 1,
            "sheets_mode": "webhook",
            "sheets_webhook_url": "https://script.google.com/macros/s/test/exec",
        },
    )
    client.post(
        "/api/employees",
        data={"name": "Eko Prasetyo", "employee_id": "EKOP-001"},
        files={"photo": ("eko.jpg", io.BytesIO((PHOTOS_DIR / "EKOP-001.jpg").read_bytes()), "image/jpeg")},
    )
    assert len(sheet_calls) == 1

    r = client.post(
        "/api/scan",
        data={"async_verify": "true"},
        files={"frame": ("f.jpg", io.BytesIO(_make_webcam_frame(PHOTOS_DIR / "EKOP-001.jpg")), "image/jpeg")},
    ).json()
    job_id = r["job_id"]

    job = None
    for _ in range(30):
        job = client.get(f"/api/scan/status/{job_id}").json()
        if job["status"] != "verifying":
            break
        time.sleep(0.05)

    assert job is not None and job["status"] == "rejected"
    assert job["result"]["recognized"] is False
    assert job["result"]["liveness_passed"] is False
    assert len(sheet_calls) == 1
    assert not (tmp_path / "data" / "attendance" / "attendance_log.csv").exists()





def _fake_apps_script(store: dict, posts: list, upgraded: bool = True):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            if not upgraded:
                return httpx.Response(200, text="<html>Script function not found: doGet</html>")
            if request.url.params.get("action") == "list_employees":
                return httpx.Response(200, json={"ok": True, "employees": list(store.values())})
            return httpx.Response(200, json={"ok": True, "employee_store": True})
        body = json.loads(request.content.decode("utf-8"))
        posts.append(body)
        if body["action"] == "upsert_employee":
            store[body["employee"]["employee_id"]] = body["employee"]
        elif body["action"] == "delete_employee":
            store.pop(body["employee_id"], None)
        return httpx.Response(200, json={"ok": True})

    return httpx.MockTransport(handler)


def test_sheets_employee_store_survives_new_instance(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("EMPLOYEE_STORE", "sheets")
    monkeypatch.setenv("SHEETS_WEBHOOK_URL", "https://script.google.com/macros/s/test/exec")
    store: dict = {}
    posts: list = []
    transport = _fake_apps_script(store, posts)

    first = TestClient(create_app(base_dir=tmp_path / "a", enable_yolo=False, sheets_transport=transport))
    r = first.post(
        "/api/employees",
        data={"name": "M Akbar Jabir", "employee_id": "MAKB-002", "department": "IT"},
        files={"photo": ("makb.jpg", io.BytesIO((PHOTOS_DIR / "MAKB-002.jpg").read_bytes()), "image/jpeg")},
    )
    assert r.status_code == 200, r.text
    assert len(json.loads(store["MAKB-002"]["embedding"])) == 128
    assert store["MAKB-002"]["photo_b64"]

    # Instance baru (disk kosong, seperti cold start Vercel) membaca karyawan dari Sheet
    second = TestClient(create_app(base_dir=tmp_path / "b", enable_yolo=False, sheets_transport=transport))
    emps = second.get("/api/employees").json()["employees"]
    assert [e["employee_id"] for e in emps] == ["MAKB-002"]
    assert second.get("/api/employees/MAKB-002/photo").status_code == 200

    assert second.delete("/api/employees/MAKB-002").status_code == 200
    assert store == {}


def test_sheets_employee_store_refuses_outdated_apps_script(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("EMPLOYEE_STORE", "sheets")
    monkeypatch.setenv("SHEETS_WEBHOOK_URL", "https://script.google.com/macros/s/test/exec")
    store: dict = {}
    posts: list = []
    client = TestClient(create_app(base_dir=tmp_path, enable_yolo=False, sheets_transport=_fake_apps_script(store, posts, upgraded=False)))
    r = client.post(
        "/api/employees",
        data={"name": "M Akbar Jabir", "employee_id": "MAKB-002"},
        files={"photo": ("makb.jpg", io.BytesIO((PHOTOS_DIR / "MAKB-002.jpg").read_bytes()), "image/jpeg")},
    )
    assert r.status_code == 400
    assert posts == []  # Apps Script lama tidak boleh menerima POST (bisa menulis "Hadir" palsu)