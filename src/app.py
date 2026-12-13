from __future__ import annotations

from dataclasses import asdict
import logging
import os
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlparse

import httpx
from fastapi import BackgroundTasks, Depends, FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from src.config import AppSettings
from src.security import MIN_PASSWORD_LENGTH, TOKEN_TTL_SECONDS, AdminAuth, BodyLimitMiddleware, RateLimiter
from src.service import AttendanceService

SERVERLESS = bool(os.getenv("VERCEL"))
COOKIE_NAME = "fp_admin"
MAX_BODY_BYTES = 8 * 1024 * 1024
MAX_PHOTO_BYTES = 6 * 1024 * 1024
MAX_FRAME_BYTES = 3 * 1024 * 1024
SCAN_LIMIT = (240, 60.0)  # permintaan per jendela detik, per IP
LOGIN_LIMIT = (5, 300.0)
CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: blob:; "
    "media-src 'self' blob:; connect-src 'self'; font-src 'self'; object-src 'none'; "
    "base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
)
SECRET_SETTINGS = ("apilogy_api_key", "sheets_webhook_url", "sheets_webhook_token")

log = logging.getLogger("facepass")


class LoginPayload(BaseModel):
    password: str = Field(max_length=200)


class SettingsUpdatePayload(BaseModel):
    apilogy_api_key: str | None = Field(None, max_length=200)
    apilogy_base_url: str | None = Field(None, max_length=300)
    similarity_threshold: int | None = Field(None, ge=40, le=99)
    enable_liveness: bool | None = None
    allow_local_fallback: bool | None = None
    local_similarity_threshold: float | None = Field(None, ge=0.3, le=0.95)
    cooldown_seconds: int | None = Field(None, ge=5, le=3600)
    sheets_mode: Literal["auto", "webhook", "service_account", "local_only"] | None = None
    sheets_webhook_url: str | None = Field(None, max_length=500)
    sheets_webhook_token: str | None = Field(None, max_length=200)
    google_sheet_id: str | None = Field(None, pattern=r"^[A-Za-z0-9_-]{0,100}$")
    sheet_gid: str | None = Field(None, pattern=r"^[0-9]{0,12}$")
    google_service_account_json: str | None = Field(None, max_length=200)
    summary_tab_name: str | None = Field(None, max_length=60)
    log_tab_name: str | None = Field(None, max_length=60)
    recognition_mode: Literal["hybrid_apilogy", "local"] | None = None
    face_cosine_threshold: float | None = Field(None, ge=0.3, le=0.85)
    confirm_frames: int | None = Field(None, ge=1, le=5)


def public_settings(settings: AppSettings) -> dict[str, Any]:
    """Pengaturan untuk UI admin. Nilai rahasia tidak pernah dikirim balik, hanya penanda sudah terisi."""
    data = asdict(settings)
    data["has_apilogy_key"] = bool(settings.apilogy_api_key.strip())
    data["has_sheets_webhook"] = bool(settings.sheets_webhook_url.strip())
    data["has_sheets_webhook_token"] = bool(settings.sheets_webhook_token.strip())
    data["sheets_webhook_host"] = urlparse(settings.sheets_webhook_url).hostname or ""
    for name in SECRET_SETTINGS:
        data[name] = ""
    return data


async def read_upload(file: UploadFile, limit: int) -> bytes:
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(status_code=413, detail=f"Ukuran file maksimal {limit // (1024 * 1024)} MB")
    return data


def client_ip(request: Request) -> str:
    # Di Vercel header ini diisi platform; di server lokal tidak dipercaya karena bisa dipalsukan klien.
    if SERVERLESS:
        forwarded = request.headers.get("x-forwarded-for", "")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def create_app(
    base_dir: Path | None = None,
    enable_yolo: bool | None = None,
    apilogy_transport: httpx.BaseTransport | None = None,
    sheets_transport: httpx.BaseTransport | None = None,
    admin_password: str | None = None,
) -> FastAPI:
    root_dir = base_dir or Path(os.getenv("DATA_ROOT") or Path(__file__).resolve().parent.parent)
    service = AttendanceService(
        base_dir=root_dir,
        enable_yolo=enable_yolo,
        apilogy_transport=apilogy_transport,
        sheets_transport=sheets_transport,
    )
    auth = AdminAuth(admin_password if admin_password is not None else os.getenv("ADMIN_PASSWORD", ""))
    limiter = RateLimiter()
    if not auth.configured:
        log.warning("ADMIN_PASSWORD belum diatur (minimal %d karakter): semua fitur admin dinonaktifkan", MIN_PASSWORD_LENGTH)

    app = FastAPI(
        title="Smart Face Attendance (YuNet + SFace ONNX + Google Sheets)",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    static_dir = Path(__file__).resolve().parent / "static"
    if static_dir.exists():
        app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

    # Didaftarkan sebelum `harden` supaya respons 413 ikut mendapat header keamanan.
    app.add_middleware(BodyLimitMiddleware, max_bytes=MAX_BODY_BYTES)

    @app.middleware("http")
    async def harden(request: Request, call_next):
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = CSP
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "camera=(self), microphone=(), geolocation=()"
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    def token_of(request: Request) -> str | None:
        header = request.headers.get("authorization", "")
        if header.lower().startswith("bearer "):
            return header[7:].strip()
        return request.cookies.get(COOKIE_NAME)

    def require_admin(request: Request) -> None:
        if not auth.configured:
            raise HTTPException(status_code=503, detail=f"Fitur admin nonaktif: set ADMIN_PASSWORD (minimal {MIN_PASSWORD_LENGTH} karakter) di server")
        if not auth.verify_token(token_of(request)):
            raise HTTPException(status_code=401, detail="Perlu login admin")
        origin = request.headers.get("origin")
        if request.method not in ("GET", "HEAD") and origin and urlparse(origin).netloc != request.headers.get("host", ""):
            raise HTTPException(status_code=403, detail="Origin tidak diizinkan")

    admin = [Depends(require_admin)]

    def page(name: str) -> HTMLResponse:
        file = static_dir / name
        if not file.exists():
            return HTMLResponse("<h1>Smart Face Attendance API Ready</h1>")
        return HTMLResponse(file.read_text(encoding="utf-8"), headers={"Cache-Control": "no-cache"})

    @app.get("/", response_class=HTMLResponse)
    def index() -> HTMLResponse:
        return page("index.html")

    @app.get("/admin", response_class=HTMLResponse)
    def admin_page() -> HTMLResponse:
        return page("admin.html")

    @app.get("/api/health")
    def health() -> dict[str, bool]:
        return {"ok": True}

    @app.get("/api/admin/session")
    def admin_session(request: Request) -> dict[str, bool]:
        return {"configured": auth.configured, "authenticated": auth.verify_token(token_of(request))}

    @app.post("/api/admin/login")
    def admin_login(payload: LoginPayload, request: Request, response: Response) -> dict[str, bool]:
        if not auth.configured:
            raise HTTPException(status_code=503, detail=f"Fitur admin nonaktif: set ADMIN_PASSWORD (minimal {MIN_PASSWORD_LENGTH} karakter) di server")
        if not limiter.allow(f"login:{client_ip(request)}", *LOGIN_LIMIT):
            raise HTTPException(status_code=429, detail="Terlalu banyak percobaan login. Coba lagi 5 menit lagi.")
        if not auth.check_password(payload.password):
            raise HTTPException(status_code=401, detail="Password salah")
        secure = SERVERLESS or request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
        response.set_cookie(
            COOKIE_NAME, auth.issue_token(), max_age=TOKEN_TTL_SECONDS, httponly=True, samesite="strict", secure=secure, path="/"
        )
        return {"ok": True}

    @app.post("/api/admin/logout")
    def admin_logout(response: Response) -> dict[str, bool]:
        response.delete_cookie(COOKIE_NAME, path="/")
        return {"ok": True}

    @app.get("/api/settings", dependencies=admin)
    def get_settings() -> dict[str, Any]:
        return public_settings(service.settings)

    @app.post("/api/settings", dependencies=admin)
    def update_settings(payload: SettingsUpdatePayload) -> dict[str, Any]:
        updates = {k: v for k, v in payload.model_dump().items() if v is not None}
        for name in ("apilogy_api_key", "sheets_webhook_url", "sheets_webhook_token"):
            if not updates.get(name, "").strip():
                updates.pop(name, None)  # kolom rahasia yang dikosongkan berarti "tidak diubah"
        try:
            updated = service.update_settings(updates)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"ok": True, "settings": public_settings(updated)}

    @app.get("/api/employees", dependencies=admin)
    def list_employees() -> dict[str, Any]:
        return {"employees": service.list_employees()}

    @app.post("/api/employees", dependencies=admin)
    async def enroll_employee(
        name: str = Form(..., max_length=200),
        employee_id: str = Form("", max_length=64),
        department: str = Form("Umum", max_length=100),
        photo: UploadFile = File(...),
    ) -> dict[str, Any]:
        content = await read_upload(photo, MAX_PHOTO_BYTES)
        try:
            emp = service.enroll_employee(
                name=name,
                image_bytes=content,
                employee_id=employee_id,
                department=department,
            )
            return {
                "ok": True,
                "employee": emp,
                "message": f"Karyawan {emp['name']} berhasil didaftarkan tanpa retrain model!",
            }
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.delete("/api/employees/{employee_id}", dependencies=admin)
    def remove_employee(employee_id: str) -> dict[str, Any]:
        try:
            removed = service.delete_employee(employee_id)
        except ValueError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        if not removed:
            raise HTTPException(status_code=404, detail="Karyawan tidak ditemukan")
        return {"ok": True}

    @app.get("/api/employees/{employee_id}/photo", dependencies=admin)
    def employee_photo(employee_id: str) -> FileResponse:
        path = service.get_employee_photo_path(employee_id)
        if path is None:
            raise HTTPException(status_code=404, detail="Foto tidak ditemukan")
        return FileResponse(str(path), media_type="image/jpeg")

    @app.post("/api/scan")
    async def scan_webcam_frame(
        request: Request,
        background_tasks: BackgroundTasks,
        frame: UploadFile = File(...),
        async_verify: bool = Form(False),
    ) -> dict[str, Any]:
        if not limiter.allow(f"scan:{client_ip(request)}", *SCAN_LIMIT):
            raise HTTPException(status_code=429, detail="Terlalu banyak scan. Tunggu sebentar lalu coba lagi.")
        content = await read_upload(frame, MAX_FRAME_BYTES)
        if SERVERLESS:
            # Serverless: thread/job di memori bisa beku atau hilang setelah respons, jadi verifikasi & sync Sheet dijalankan inline.
            async_verify = False
            background_tasks = None
        try:
            return await run_in_threadpool(service.scan_frame, content, background_tasks, async_verify)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/scan/status/{job_id}")
    def get_scan_verification_status(job_id: str) -> dict[str, Any]:
        job = service.get_verification_job(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="Job verifikasi tidak ditemukan")
        return job

    @app.get("/api/logs", dependencies=admin)
    def get_attendance_logs() -> dict[str, Any]:
        return {"logs": service.get_logs(limit=50)}

    @app.get("/api/sheet-roster", dependencies=admin)
    def get_sheet_roster() -> dict[str, Any]:
        return service.get_live_sheet_roster()

    @app.get("/api/apps-script", dependencies=admin)
    def get_apps_script_template() -> dict[str, str]:
        script_file = Path(__file__).resolve().parent.parent / "scripts" / "google_apps_script.gs"
        code = script_file.read_text(encoding="utf-8") if script_file.exists() else ""
        return {"code": code}

    return app


app = create_app()
