from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo
from dotenv import load_dotenv

load_dotenv()


def local_now() -> datetime:
    """Jam lokal kantor (server Vercel memakai UTC). Naive datetime agar format output tetap sama."""
    return datetime.now(ZoneInfo(os.getenv("APP_TIMEZONE", "Asia/Makassar"))).replace(tzinfo=None)


@dataclass
class AppSettings:
    apilogy_api_key: str = ""
    apilogy_base_url: str = "https://bigvision.api.apilogy.id/bigvision-fr-prod/1.0.0"
    similarity_threshold: int = 70
    enable_liveness: bool = True
    allow_local_fallback: bool = False
    local_similarity_threshold: float = 0.72
    cooldown_seconds: int = 60
    sheets_mode: str = "auto"  # "auto" | "webhook" | "service_account" | "local_only"
    sheets_webhook_url: str = ""
    sheets_webhook_token: str = ""
    google_sheet_id: str = ""
    sheet_gid: str = "0"
    google_service_account_json: str = ""
    summary_tab_name: str = "IT Support"
    log_tab_name: str = "Log Absensi"
    yolo_model_path: str = "yolov8n.pt"
    enable_yolo: bool = False
    recognition_mode: str = "hybrid_apilogy"  # "hybrid_apilogy" | "local"
    face_cosine_threshold: float = 0.45
    confirm_frames: int = 2
    min_face_size: int = 48
    min_face_ratio: float = 0.2  # tinggi wajah minimal terhadap sisi pendek frame scan; di bawahnya dianggap terlalu jauh
    min_blur_score: float = 18.0
    yunet_model_path: str = "models/face_detection_yunet_2023mar.onnx"
    sface_model_path: str = "models/face_recognition_sface_2021dec.onnx"
    employee_store: str = "local"  # "local" | "sheets" (tab Karyawan via Apps Script Webhook)


SECRET_FIELDS = ("apilogy_api_key", "sheets_webhook_url", "sheets_webhook_token")


def _settings_file(base_dir: Path) -> Path:
    data_dir = base_dir / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    return data_dir / "settings.json"


def _env_defaults() -> AppSettings:
    return AppSettings(
        apilogy_api_key=os.getenv("APILOGY_API_KEY", ""),
        apilogy_base_url=os.getenv(
            "APILOGY_BASE_URL",
            "https://bigvision.api.apilogy.id/bigvision-fr-prod/1.0.0",
        ),
        similarity_threshold=int(os.getenv("SIMILARITY_THRESHOLD", "70")),
        enable_liveness=os.getenv("ENABLE_LIVENESS", "true").lower() == "true",
        allow_local_fallback=os.getenv("ALLOW_LOCAL_FALLBACK", "false").lower() == "true",
        local_similarity_threshold=float(os.getenv("LOCAL_SIMILARITY_THRESHOLD", "0.72")),
        cooldown_seconds=int(os.getenv("COOLDOWN_SECONDS", "60")),
        sheets_mode=os.getenv("SHEETS_MODE", "auto"),
        sheets_webhook_url=os.getenv("SHEETS_WEBHOOK_URL", ""),
        sheets_webhook_token=os.getenv("SHEETS_WEBHOOK_TOKEN", ""),
        google_sheet_id=os.getenv("GOOGLE_SHEET_ID", ""),
        sheet_gid=os.getenv("GOOGLE_SHEET_GID", "0"),
        google_service_account_json=os.getenv("GOOGLE_SERVICE_ACCOUNT_JSON", ""),
        summary_tab_name=os.getenv("SUMMARY_TAB_NAME", "IT Support"),
        log_tab_name=os.getenv("LOG_TAB_NAME", "Log Absensi"),
        yolo_model_path=os.getenv("YOLO_MODEL_PATH", "yolov8n.pt"),
        enable_yolo=os.getenv("ENABLE_YOLO", "false").lower() == "true",
        recognition_mode=os.getenv("RECOGNITION_MODE", "hybrid_apilogy"),
        face_cosine_threshold=float(os.getenv("FACE_COSINE_THRESHOLD", "0.45")),
        confirm_frames=int(os.getenv("CONFIRM_FRAMES", "2")),
        min_face_size=int(os.getenv("MIN_FACE_SIZE", "48")),
        min_face_ratio=float(os.getenv("MIN_FACE_RATIO", "0.2")),
        min_blur_score=float(os.getenv("MIN_BLUR_SCORE", "18.0")),
        yunet_model_path=os.getenv(
            "YUNET_MODEL_PATH", "models/face_detection_yunet_2023mar.onnx"
        ),
        sface_model_path=os.getenv(
            "SFACE_MODEL_PATH", "models/face_recognition_sface_2021dec.onnx"
        ),
        employee_store=os.getenv("EMPLOYEE_STORE", "local"),
    )


def load_settings(base_dir: Path) -> AppSettings:
    defaults = _env_defaults()
    f = _settings_file(base_dir)
    if f.exists():
        try:
            saved = json.loads(f.read_text(encoding="utf-8"))
            for k, v in saved.items():
                if hasattr(defaults, k) and v is not None:
                    setattr(defaults, k, v)
        except Exception:
            pass
    return defaults


def save_settings(base_dir: Path, updates: dict[str, Any]) -> AppSettings:
    current = asdict(load_settings(base_dir))
    for k, v in updates.items():
        if k in current and v is not None:
            current[k] = v
    f = _settings_file(base_dir)
    # Rahasia yang berasal dari environment tidak disalin ke file: env tetap sumber utama dan rotasi kunci langsung berlaku.
    env = asdict(_env_defaults())
    persisted = {k: v for k, v in current.items() if not (k in SECRET_FIELDS and v == env[k])}
    f.write_text(json.dumps(persisted, indent=2), encoding="utf-8")
    return AppSettings(**current)
