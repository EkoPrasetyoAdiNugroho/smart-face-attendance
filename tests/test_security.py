import asyncio
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.app import create_app
from src.config import load_settings, save_settings
from src.security import (
    EMPLOYEE_ID_RE,
    AdminAuth,
    BodyLimitMiddleware,
    RateLimiter,
    allowed_url,
    clean_label,
    safe_relative_path,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
FACES = Path(__file__).resolve().parent / "fixtures" / "faces"
FACE_A = FACES / "EKOP-001.jpg"
FACE_B = FACES / "MAKB-002.jpg"
MB = 1024 * 1024

ADMIN_ROUTES = [
    ("GET", "/api/settings"),
    ("POST", "/api/settings"),
    ("GET", "/api/employees"),
    ("POST", "/api/employees"),
    ("DELETE", "/api/employees/EKOP-001"),
    ("GET", "/api/employees/EKOP-001/photo"),
    ("GET", "/api/logs"),
    ("GET", "/api/sheet-roster"),
    ("GET", "/api/apps-script"),
]


def _app(tmp_path: Path, **kwargs):
    return create_app(base_dir=tmp_path, enable_yolo=False, **kwargs)


def _client(tmp_path: Path) -> TestClient:
    """Klien yang sudah login admin (lihat conftest)."""
    return TestClient(_app(tmp_path))


def _anonymous(tmp_path: Path, **kwargs) -> TestClient:
    return TestClient(_app(tmp_path), headers={}, **kwargs)


def _enroll(client: TestClient, employee_id: str = "EKOP-001", name: str = "Eko Prasetyo", photo: Path = FACE_A, department: str = "IT"):
    return client.post(
        "/api/employees",
        data={"name": name, "employee_id": employee_id, "department": department},
        files={"photo": ("photo.jpg", photo.read_bytes(), "image/jpeg")},
    )


def _all_keys(value):
    if isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from _all_keys(item)
    elif isinstance(value, list):
        for item in value:
            yield from _all_keys(item)


# --- Login admin ---------------------------------------------------------------------------------


@pytest.mark.parametrize(("method", "path"), ADMIN_ROUTES)
def test_admin_routes_reject_anonymous_clients(tmp_path: Path, method: str, path: str):
    res = _anonymous(tmp_path).request(method, path)
    assert res.status_code == 401


def test_admin_is_disabled_when_password_is_missing_or_weak(tmp_path: Path):
    client = TestClient(_app(tmp_path, admin_password="short"), headers={"Authorization": f"Bearer {AdminAuth('short').issue_token()}"})
    assert client.post("/api/admin/login", json={"password": "short"}).status_code == 503
    assert client.get("/api/settings").status_code == 503
    assert client.get("/api/admin/session").json() == {"configured": False, "authenticated": False}


def test_login_cookie_is_httponly_strict_and_logout_revokes_it(tmp_path: Path, admin_session):
    client = _anonymous(tmp_path)
    assert client.post("/api/admin/login", json={"password": "salah-salah-salah"}).status_code == 401
    assert client.get("/api/settings").status_code == 401

    res = client.post("/api/admin/login", json={"password": admin_session["password"]})
    assert res.status_code == 200
    cookie = res.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie and "secure" not in cookie
    assert client.get("/api/settings").status_code == 200
    assert client.get("/api/admin/session").json() == {"configured": True, "authenticated": True}

    client.post("/api/admin/logout")
    assert client.get("/api/settings").status_code == 401


def test_login_cookie_is_secure_over_https(tmp_path: Path, admin_session):
    client = _anonymous(tmp_path, base_url="https://testserver")
    res = client.post("/api/admin/login", json={"password": admin_session["password"]})
    assert "secure" in res.headers["set-cookie"].lower()


def test_login_is_rate_limited_and_ignores_spoofed_forwarded_for(tmp_path: Path, admin_session):
    client = _anonymous(tmp_path)
    codes = [
        client.post("/api/admin/login", json={"password": "salah-salah-salah"}, headers={"X-Forwarded-For": f"10.0.0.{i}"}).status_code
        for i in range(6)
    ]
    assert codes == [401] * 5 + [429]
    # Setelah terkunci, password yang benar pun ditolak sampai jendela habis
    assert client.post("/api/admin/login", json={"password": admin_session["password"]}).status_code == 429


def test_forwarded_for_is_trusted_only_on_vercel(tmp_path: Path, monkeypatch):
    monkeypatch.setattr("src.app.SERVERLESS", True)
    client = _anonymous(tmp_path)
    attempt = lambda ip: client.post("/api/admin/login", json={"password": "salah-salah-salah"}, headers={"X-Forwarded-For": ip}).status_code
    assert [attempt("9.9.9.9") for _ in range(6)] == [401] * 5 + [429]
    assert attempt("8.8.8.8") == 401


def test_cross_origin_writes_are_rejected(tmp_path: Path):
    client = _client(tmp_path)
    assert client.post("/api/settings", json={"cooldown_seconds": 30}, headers={"Origin": "https://evil.example"}).status_code == 403
    assert client.post("/api/settings", json={"cooldown_seconds": 30}, headers={"Origin": "http://testserver"}).status_code == 200


def test_admin_token_rules():
    auth = AdminAuth("kata-sandi-panjang")
    now = 1_000_000.0
    token = auth.issue_token(now=now)
    expires, _, signature = token.partition(".")

    assert auth.verify_token(token, now=now)
    assert not auth.verify_token(token, now=now + 8 * 3600 + 1), "token kedaluwarsa harus ditolak"
    assert not auth.verify_token(f"{int(expires) + 3600}.{signature}", now=now), "memperpanjang masa berlaku harus ditolak"
    assert not auth.verify_token(f"{expires}.{signature[:-1]}0", now=now)
    assert not AdminAuth("kata-sandi-lain-lagi").verify_token(token, now=now), "mengganti password mencabut token lama"
    for junk in (None, "", "abc", "123", "x.y", ".", "-1.abc", "\u0663.abc"):
        assert not auth.verify_token(junk, now=now)
    assert not AdminAuth("pendek").verify_token(AdminAuth("pendek").issue_token(now=now), now=now)
    assert not AdminAuth("pendek").check_password("pendek")


def test_rate_limiter_uses_a_sliding_window():
    limiter = RateLimiter()
    assert [limiter.allow("k", 2, 10.0, now=t) for t in (0.0, 1.0, 2.0)] == [True, True, False]
    assert limiter.allow("lain", 2, 10.0, now=2.0)
    assert limiter.allow("k", 2, 10.0, now=11.5)


# --- Pengaturan ----------------------------------------------------------------------------------


def test_settings_responses_never_contain_secrets(tmp_path: Path):
    client = _client(tmp_path)
    res = client.post(
        "/api/settings",
        json={"apilogy_api_key": "KEY-123456", "sheets_webhook_url": "https://script.google.com/macros/s/ABC123/exec"},
    )
    assert res.status_code == 200
    for payload in (res.json()["settings"], client.get("/api/settings").json()):
        assert payload["apilogy_api_key"] == ""
        assert payload["sheets_webhook_url"] == ""
        assert payload["sheets_webhook_token"] == ""
        assert payload["has_apilogy_key"] is True and payload["has_sheets_webhook"] is True
        assert payload["sheets_webhook_host"] == "script.google.com"
    assert "KEY-123456" not in res.text and "ABC123" not in res.text


def test_blank_secret_fields_keep_the_stored_values(tmp_path: Path):
    client = _client(tmp_path)
    client.post("/api/settings", json={"apilogy_api_key": "KEY-123456", "sheets_webhook_url": "https://script.google.com/macros/s/ABC123/exec"})
    res = client.post("/api/settings", json={"apilogy_api_key": "", "sheets_webhook_url": "  ", "cooldown_seconds": 30})
    assert res.status_code == 200
    settings = res.json()["settings"]
    assert settings["cooldown_seconds"] == 30
    assert settings["has_apilogy_key"] is True and settings["has_sheets_webhook"] is True


def test_settings_api_accepts_webhook_token_without_echoing_it(tmp_path: Path):
    client = _client(tmp_path)
    secret = "fresh-shared-webhook-token"

    response = client.post("/api/settings", json={"sheets_webhook_token": secret})

    assert response.status_code == 200
    assert secret not in response.text
    assert (tmp_path / "data" / "settings.json").exists()
    assert secret in (tmp_path / "data" / "settings.json").read_text(encoding="utf-8")
    current = client.get("/api/settings").json()
    assert current["has_sheets_webhook_token"] is True
    assert current["sheets_webhook_token"] == ""


@pytest.mark.parametrize(
    "payload",
    [
        {"apilogy_base_url": "https://evil.example/bigvision"},
        {"apilogy_base_url": "http://bigvision.api.apilogy.id/bigvision-fr-prod/1.0.0"},
        {"apilogy_base_url": "https://apilogy.id.evil.example/x"},
        {"apilogy_base_url": "https://apilogy.id@evil.example/x"},
        {"sheets_webhook_url": "https://script.google.com.evil.example/macros/s/x/exec"},
        {"sheets_webhook_url": "http://script.google.com/macros/s/x/exec"},
        {"sheets_webhook_url": "https://evil.example/?next=script.google.com"},
        {"google_service_account_json": "../../etc/passwd"},
        {"google_service_account_json": "/etc/passwd"},
    ],
)
def test_settings_reject_urls_and_paths_outside_the_allowlist(tmp_path: Path, payload: dict):
    assert _client(tmp_path).post("/api/settings", json=payload).status_code == 400


@pytest.mark.parametrize(
    "payload",
    [
        {"cooldown_seconds": 1},
        {"confirm_frames": 99},
        {"face_cosine_threshold": 0.05},
        {"similarity_threshold": 5},
        {"sheet_gid": "abc"},
        {"sheet_gid": "\u0663"},
        {"google_sheet_id": "bad id/with slash"},
        {"recognition_mode": "anything"},
        {"sheets_mode": "anything"},
        {"apilogy_api_key": "k" * 201},
    ],
)
def test_settings_reject_out_of_range_values(tmp_path: Path, payload: dict):
    assert _client(tmp_path).post("/api/settings", json=payload).status_code == 422


def test_env_secrets_are_not_copied_into_settings_file(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("APILOGY_API_KEY", "env-secret-key")
    monkeypatch.setenv("SHEETS_WEBHOOK_TOKEN", "env-secret-token")
    saved = save_settings(tmp_path, {"cooldown_seconds": 30})
    assert saved.apilogy_api_key == "env-secret-key" and saved.sheets_webhook_token == "env-secret-token"
    assert "env-secret" not in (tmp_path / "data" / "settings.json").read_text(encoding="utf-8")

    monkeypatch.setenv("APILOGY_API_KEY", "rotated-key")
    assert load_settings(tmp_path).apilogy_api_key == "rotated-key"


# --- Karyawan dan scan ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "name",
    ['=HYPERLINK("http://evil","x")', "+1+1", "-2+3", "@SUM(A1)", "<img src=x onerror=alert(1)>", "Budi<script>", "A" * 81],
)
def test_enroll_rejects_formula_markup_and_oversized_names(tmp_path: Path, name: str):
    client = _client(tmp_path)
    assert _enroll(client, name=name).status_code == 400
    assert client.get("/api/employees").json()["employees"] == []


@pytest.mark.parametrize("employee_id", ["../evil", "a/b", "EKOP 001", "-lead", "<b>", "x" * 33])
def test_enroll_rejects_unsafe_employee_ids(tmp_path: Path, employee_id: str):
    client = _client(tmp_path)
    assert _enroll(client, employee_id=employee_id).status_code == 400
    assert client.get("/api/employees").json()["employees"] == []


def test_employee_id_pattern_matches_whole_value_only():
    assert EMPLOYEE_ID_RE.match("EKOP-001") and EMPLOYEE_ID_RE.match("a_b-9") and EMPLOYEE_ID_RE.match("x" * 32)
    for bad in ("", "-a", "_a", "a b", "abc\n", "\u00e9", "x" * 33):
        assert EMPLOYEE_ID_RE.match(bad) is None


def test_enroll_rejects_non_image_payload(tmp_path: Path):
    client = _client(tmp_path)
    res = client.post("/api/employees", data={"name": "Eko Prasetyo"}, files={"photo": ("x.jpg", b"bukan gambar", "image/jpeg")})
    assert res.status_code == 400


def test_auto_generated_ids_do_not_collide_after_delete(tmp_path: Path):
    client = _client(tmp_path)
    ids = []
    for name in ("Eko Prasetyo", "Eko Putra", "Eko Pratama"):
        res = _enroll(client, employee_id="", name=name)
        assert res.status_code == 200, res.text
        ids.append(res.json()["employee"]["employee_id"])
    assert len(set(ids)) == 3

    assert client.delete(f"/api/employees/{ids[0]}").status_code == 200
    res = _enroll(client, employee_id="", name="Eko Pranata")
    assert res.json()["employee"]["employee_id"] not in ids[1:]
    assert len(client.get("/api/employees").json()["employees"]) == 3


def test_public_scan_response_has_no_private_fields(tmp_path: Path):
    app = _app(tmp_path)
    admin = TestClient(app)
    admin.post("/api/settings", json={"recognition_mode": "local", "confirm_frames": 1, "sheets_mode": "local_only"})
    assert _enroll(admin).status_code == 200

    kiosk = TestClient(app, headers={})
    for _ in range(2):  # scan pertama mencatat, scan kedua kena jeda (cooldown)
        res = kiosk.post("/api/scan", files={"frame": ("f.jpg", FACE_A.read_bytes(), "image/jpeg")})
        body = res.json()
        assert res.status_code == 200 and body["recognized"] is True
        assert set(body["employee"]) == {"employee_id", "name", "department", "status"}
        assert not {"embedding", "photo_relpath", "photo_url"} & set(_all_keys(body))

    unknown = kiosk.post("/api/scan", files={"frame": ("f.jpg", FACE_B.read_bytes(), "image/jpeg")}).json()
    assert unknown["recognized"] is False
    assert not {"embedding", "photo_relpath", "photo_url", "employee"} & set(_all_keys(unknown))


def test_scan_is_rate_limited_per_ip(tmp_path: Path, monkeypatch):
    monkeypatch.setattr("src.app.SCAN_LIMIT", (2, 60.0))
    kiosk = _anonymous(tmp_path)
    codes = [kiosk.post("/api/scan", files={"frame": ("f.jpg", b"x", "image/jpeg")}).status_code for _ in range(3)]
    assert codes == [400, 400, 429]


# --- Ukuran request ------------------------------------------------------------------------------


def test_oversized_uploads_are_rejected_before_decoding(tmp_path: Path):
    client = _client(tmp_path)
    big_photo = b"\xff\xd8" + b"0" * (6 * MB)
    res = client.post("/api/employees", data={"name": "Eko Prasetyo"}, files={"photo": ("x.jpg", big_photo, "image/jpeg")})
    assert res.status_code == 413

    big_frame = b"\xff\xd8" + b"0" * (3 * MB)
    res = TestClient(client.app, headers={}).post("/api/scan", files={"frame": ("f.jpg", big_frame, "image/jpeg")})
    assert res.status_code == 413


def test_declared_oversized_body_gets_413_with_security_headers(tmp_path: Path):
    res = _anonymous(tmp_path).post("/api/scan", content=b"0" * (8 * MB + 1), headers={"Content-Type": "multipart/form-data; boundary=x"})
    assert res.status_code == 413
    assert res.headers["x-frame-options"] == "DENY"


def _run_asgi(app, chunks: list[bytes], headers: list[tuple[bytes, bytes]]):
    sent, pending = [], list(chunks)

    async def receive():
        if pending:
            body = pending.pop(0)
            return {"type": "http.request", "body": body, "more_body": bool(pending)}
        return {"type": "http.disconnect"}

    async def send(message):
        sent.append(message)

    scope = {"type": "http", "method": "POST", "path": "/", "headers": headers}
    asyncio.run(BodyLimitMiddleware(app, max_bytes=1000)(scope, receive, send))
    return sent


async def _echo_length(scope, receive, send):
    total = 0
    while True:
        message = await receive()
        total += len(message.get("body", b""))
        if not message.get("more_body"):
            break
    await send({"type": "http.response.start", "status": 200, "headers": []})
    await send({"type": "http.response.body", "body": str(total).encode()})


def test_body_limit_counts_streamed_bodies_without_content_length():
    ok = _run_asgi(_echo_length, [b"a" * 400, b"b" * 400], headers=[])
    assert ok[0]["status"] == 200 and ok[1]["body"] == b"800"

    too_big = _run_asgi(_echo_length, [b"a" * 400] * 4, headers=[])
    assert [m["status"] for m in too_big if m["type"] == "http.response.start"] == [413]

    declared = _run_asgi(_echo_length, [b"a"], headers=[(b"content-length", b"2000")])
    assert [m["status"] for m in declared if m["type"] == "http.response.start"] == [413]


def test_decompression_bomb_is_rejected_without_being_decoded():
    script = (
        "import struct, zlib\n"
        "from src.vision import VisionEngine\n"
        "w = h = 9000\n"
        "packer = zlib.compressobj(9)\n"
        "row = b'\\x00' * (w * 3 + 1)\n"
        "idat = b''.join(packer.compress(row) for _ in range(h)) + packer.flush()\n"
        "chunk = lambda t, d: struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d) & 0xFFFFFFFF)\n"
        "png = b'\\x89PNG\\r\\n\\x1a\\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0)) + chunk(b'IDAT', idat) + chunk(b'IEND', b'')\n"
        "print(len(png) < 1_000_000)\n"
        "try:\n"
        "    VisionEngine.decode_image(png)\n"
        "    print('decoded')\n"
        "except ValueError:\n"
        "    print('rejected')\n"
    )
    out = subprocess.run([sys.executable, "-c", script], cwd=PROJECT_ROOT, capture_output=True, text=True, timeout=120)
    assert out.stdout.split() == ["True", "rejected"], out.stderr


# --- Header dan halaman --------------------------------------------------------------------------


@pytest.mark.parametrize("path", ["/", "/api/health", "/api/settings", "/static/does-not-exist.js"])
def test_security_headers_on_every_response(tmp_path: Path, path: str):
    res = _anonymous(tmp_path).get(path)
    csp = res.headers["content-security-policy"]
    assert "script-src 'self'" in csp and "frame-ancestors 'none'" in csp and "object-src 'none'" in csp
    assert "unsafe-inline" not in csp and "unsafe-eval" not in csp
    assert res.headers["x-frame-options"] == "DENY"
    assert res.headers["x-content-type-options"] == "nosniff"
    assert res.headers["referrer-policy"] == "no-referrer"
    assert "camera=(self)" in res.headers["permissions-policy"]
    if path.startswith("/api/"):
        assert res.headers["cache-control"] == "no-store"


def test_api_docs_are_not_exposed(tmp_path: Path):
    client = _anonymous(tmp_path)
    assert [client.get(path).status_code for path in ("/docs", "/redoc", "/openapi.json")] == [404, 404, 404]


# --- Validator -----------------------------------------------------------------------------------


def test_clean_label_rules():
    assert clean_label("  Budi \t Santoso\n", "Nama", 80) == "Budi Santoso"
    assert clean_label("Budi-Santoso", "Nama", 80) == "Budi-Santoso"
    for bad in ("=1+1", "+62812", "-5", "@user", "<b>x</b>", "a > b", "x" * 81):
        with pytest.raises(ValueError):
            clean_label(bad, "Nama", 80)


def test_allowed_url_rules():
    hosts = ("script.google.com", "script.googleusercontent.com")
    assert allowed_url(" https://script.google.com/macros/s/x/exec ", hosts, "URL") == "https://script.google.com/macros/s/x/exec"
    assert allowed_url("https://script.googleusercontent.com/macros/echo", hosts, "URL")
    for bad in (
        "http://script.google.com/x",
        "https://evilscript.google.com.evil.example/x",
        "https://script.google.com@evil.example/x",
        "https://evil.example/script.google.com",
        "ftp://script.google.com/x",
        "//script.google.com/x",
        "",
    ):
        with pytest.raises(ValueError):
            allowed_url(bad, hosts, "URL")


def test_safe_relative_path_rules():
    assert safe_relative_path("keys/service-account.json", "Path") == "keys/service-account.json"
    for bad in ("../x.json", "a/../../b.json", "/etc/passwd"):
        with pytest.raises(ValueError):
            safe_relative_path(bad, "Path")
