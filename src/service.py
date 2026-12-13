from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import base64
import json
import re
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any
import httpx

from src.apilogy_client import ApilogyClient
from src.config import AppSettings, load_settings, local_now, save_settings
from src.security import EMPLOYEE_ID_RE, allowed_url, clean_label, safe_relative_path
from src.sheets_client import GoogleSheetsClient
from src.vision import VisionEngine

APILOGY_HOSTS = ("apilogy.id",)
APPS_SCRIPT_HOSTS = ("script.google.com", "script.googleusercontent.com")


def public_employee(emp: dict[str, Any], status: str | None = None) -> dict[str, Any]:
    """Data karyawan untuk respons scan publik: tanpa embedding, path server, atau URL foto."""
    return {
        "employee_id": emp["employee_id"],
        "name": emp["name"],
        "department": emp.get("department", "Umum"),
        "status": status or emp.get("status", "Belum Hadir"),
    }


class AttendanceService:
    def __init__(
        self,
        base_dir: Path,
        enable_yolo: bool | None = None,
        apilogy_transport: httpx.BaseTransport | None = None,
        sheets_transport: httpx.BaseTransport | None = None,
    ):
        self.base_dir = base_dir
        self.settings: AppSettings = load_settings(base_dir)
        if enable_yolo is not None:
            self.settings.enable_yolo = enable_yolo
        self.vision = VisionEngine(
            yolo_model_path=self.settings.yolo_model_path,
            enable_yolo=self.settings.enable_yolo,
            yunet_model_path=self.settings.yunet_model_path,
            sface_model_path=self.settings.sface_model_path,
            min_face_size=self.settings.min_face_size,
        )
        self._apilogy_transport = apilogy_transport
        self._sheets_transport = sheets_transport

        self.employees_dir = self.base_dir / "data" / "employees"
        self.photos_dir = self.employees_dir / "photos"
        self.photos_dir.mkdir(parents=True, exist_ok=True)
        self.employees_file = self.employees_dir / "employees.json"
        self._last_checkin_ts: dict[str, float] = {}
        self._last_verified: dict[str, tuple[float, str]] = {}
        self._pending_streak: tuple[str, int, float] | None = None
        self._employees_cache: tuple[int | None, list[dict[str, Any]]] | None = None
        self._prepared_ref_cache: dict[str, tuple[int, bytes]] = {}
        self._apilogy_client: ApilogyClient | None = None
        self._apilogy_client_key: tuple[str, str] | None = None
        self._verify_lock = threading.Lock()
        self._verify_jobs: dict[str, dict[str, Any]] = {}
        self._inflight_jobs: dict[str, str] = {}
        self._bg_pool = ThreadPoolExecutor(max_workers=2)
        self._remote_pulled_at = 0.0
        self._remote_ready = False
        self._load_employees()

    # Dengan EMPLOYEE_STORE=sheets, tab "Karyawan" adalah sumber data; employees.json + foto lokal hanya cache.
    REMOTE_SYNC_SECONDS = 60.0

    def _employee_store(self) -> GoogleSheetsClient | None:
        if (self.settings.employee_store or "local").strip().lower() != "sheets":
            return None
        store = GoogleSheetsClient(base_dir=self.base_dir, settings=self.settings, transport=self._sheets_transport)
        if not self._remote_ready:
            if not store.employee_store_ready():
                raise RuntimeError("Apps Script belum mendukung penyimpanan karyawan; deploy ulang scripts/google_apps_script.gs")
            self._remote_ready = True
        return store

    def _maybe_pull_remote(self) -> None:
        if (self.settings.employee_store or "local").strip().lower() != "sheets":
            return
        if time.time() - self._remote_pulled_at < self.REMOTE_SYNC_SECONDS and self.employees_file.exists():
            return
        self._remote_pulled_at = time.time()
        try:
            store = self._employee_store()
            remote = store.list_employees_remote() if store else []
        except Exception:
            return  # Sheet tidak terjangkau: pakai cache lokal
        local = {e["employee_id"]: e for e in self._read_employees_file()}
        items = []
        for r in remote:
            emp_id = str(r.get("employee_id") or "").strip()
            if not emp_id:
                continue
            photo_path = self.photos_dir / f"{re.sub(r'[^a-zA-Z0-9_-]', '_', emp_id)}.jpg"
            photo_b64 = str(r.get("photo_b64") or "")
            if photo_b64:
                photo_bytes = base64.b64decode(photo_b64)
                if not photo_path.exists() or photo_path.read_bytes() != photo_bytes:
                    photo_path.write_bytes(photo_bytes)
                    self._prepared_ref_cache.pop(emp_id, None)
            try:
                embedding = json.loads(r.get("embedding") or "[]")
            except ValueError:
                embedding = []
            prev = local.get(emp_id, {})
            items.append(
                {
                    "employee_id": emp_id,
                    "name": str(r.get("name") or ""),
                    "department": str(r.get("department") or "Umum"),
                    "photo_relpath": str(photo_path.relative_to(self.base_dir)).replace("\\", "/"),
                    "detector": str(r.get("detector") or ""),
                    "embedding": embedding,
                    "status": prev.get("status", "Belum Hadir"),
                    "last_seen": prev.get("last_seen"),
                    "last_similarity": prev.get("last_similarity"),
                    "created_at": str(r.get("created_at") or ""),
                }
            )
        self._save_employees_raw(items)

    def _push_employee_remote(self, record: dict[str, Any], photo_bytes: bytes) -> None:
        store = self._employee_store()
        if store is None:
            return
        photo_b64 = base64.b64encode(photo_bytes).decode("ascii")
        if len(photo_b64) > 48000:  # batas 1 sel Google Sheets = 50.000 karakter
            raise ValueError("Foto terlalu besar untuk disimpan di Google Sheet")
        store.upsert_employee_remote(
            {
                "employee_id": record["employee_id"],
                "name": record["name"],
                "department": record["department"],
                "created_at": record["created_at"],
                "detector": record["detector"],
                "embedding": json.dumps([round(float(v), 6) for v in record["embedding"]]),
                "photo_b64": photo_b64,
            }
        )

    def get_verification_job(self, job_id: str) -> dict[str, Any] | None:
        with self._verify_lock:
            job = self._verify_jobs.get(job_id)
            return dict(job) if job is not None else None

    def _get_apilogy_client(self) -> ApilogyClient:
        key = (self.settings.apilogy_api_key.strip(), self.settings.apilogy_base_url.rstrip("/"))
        if self._apilogy_client is None or self._apilogy_client_key != key:
            if self._apilogy_client is not None:
                self._apilogy_client.close()
            self._apilogy_client = ApilogyClient(
                api_key=key[0],
                base_url=key[1],
                transport=self._apilogy_transport,
            )
            self._apilogy_client_key = key
        return self._apilogy_client

    def _get_prepared_ref(self, emp: dict[str, Any]) -> bytes | None:
        rel = emp.get("photo_relpath", "")
        if not rel:
            return None
        ref_path = self.base_dir / rel
        if not ref_path.exists():
            return None
        emp_id = emp["employee_id"]
        mtime_ns = ref_path.stat().st_mtime_ns
        cached = self._prepared_ref_cache.get(emp_id)
        if cached is not None and cached[0] == mtime_ns:
            return cached[1]
        prepared = self.vision.prepare_for_apilogy(ref_path.read_bytes())
        self._prepared_ref_cache[emp_id] = (mtime_ns, prepared)
        return prepared

    def _read_employees_file(self) -> list[dict[str, Any]]:
        if not self.employees_file.exists():
            return []
        try:
            return json.loads(self.employees_file.read_text(encoding="utf-8"))
        except Exception:
            return []

    def _load_employees_raw(self) -> list[dict[str, Any]]:
        self._maybe_pull_remote()
        return self._read_employees_file()

    def _load_employees(self) -> list[dict[str, Any]]:
        self._maybe_pull_remote()
        mtime_ns = self.employees_file.stat().st_mtime_ns if self.employees_file.exists() else None
        if self._employees_cache is not None and self._employees_cache[0] == mtime_ns:
            return self._employees_cache[1]
        items = self._load_employees_raw()
        changed = False
        for emp in items:
            emb = emp.get("embedding", [])
            if len(emb) == VisionEngine.EMBEDDING_DIM and emp.get("detector") == VisionEngine.DETECTOR_NAME:
                continue
            rel = emp.get("photo_relpath", "")
            photo_path = self.base_dir / rel if rel else None
            if photo_path and photo_path.exists():
                try:
                    faces = self.vision.detect_faces(photo_path.read_bytes())
                    if faces:
                        emp["embedding"] = faces[0].embedding
                        emp["detector"] = faces[0].detector
                        changed = True
                except Exception:
                    pass
        if changed:
            self._save_employees_raw(items)
        else:
            self._employees_cache = (mtime_ns, items)
        return items

    def _save_employees_raw(self, items: list[dict[str, Any]]) -> None:
        self.employees_file.write_text(json.dumps(items, indent=2), encoding="utf-8")
        mtime_ns = self.employees_file.stat().st_mtime_ns if self.employees_file.exists() else None
        self._employees_cache = (mtime_ns, items)

    def list_employees(self) -> list[dict[str, Any]]:
        items = self._load_employees()
        out = []
        for emp in items:
            c = dict(emp)
            c.pop("embedding", None)
            c["photo_url"] = f"/api/employees/{emp['employee_id']}/photo"
            out.append(c)
        return out

    def get_employee_photo_path(self, employee_id: str) -> Path | None:
        for emp in self._load_employees_raw():
            if emp["employee_id"] == employee_id:
                p = self.base_dir / emp["photo_relpath"]
                if p.exists():
                    return p
        return None

    def update_settings(self, updates: dict[str, Any]) -> AppSettings:
        updates = dict(updates)
        if updates.get("apilogy_base_url"):
            updates["apilogy_base_url"] = allowed_url(updates["apilogy_base_url"], APILOGY_HOSTS, "Apilogy Base URL")
        if updates.get("sheets_webhook_url"):
            updates["sheets_webhook_url"] = allowed_url(updates["sheets_webhook_url"], APPS_SCRIPT_HOSTS, "Webhook URL")
        if updates.get("google_service_account_json"):
            updates["google_service_account_json"] = safe_relative_path(updates["google_service_account_json"], "Path Service Account")
        self.settings = save_settings(self.base_dir, updates)
        return self.settings

    def enroll_employee(
        self,
        name: str,
        image_bytes: bytes,
        employee_id: str = "",
        department: str = "Umum",
    ) -> dict[str, Any]:
        clean_name = clean_label(name, "Nama", 80)
        if not clean_name:
            raise ValueError("Nama karyawan wajib diisi")
        clean_dept = clean_label(department, "Divisi", 40) or "Umum"
        emp_id = employee_id.strip()
        if emp_id and not EMPLOYEE_ID_RE.match(emp_id):
            raise ValueError("ID karyawan hanya boleh huruf, angka, - dan _ (maksimal 32 karakter)")

        faces = self.vision.detect_faces(image_bytes)
        if not faces:
            raise ValueError("Wajah asli tidak terdeteksi jelas pada foto yang diupload")

        face = faces[0]
        if face.blur_score < self.settings.min_blur_score:
            raise ValueError("Foto wajah terlalu buram, gunakan foto yang lebih jelas")

        self._pending_streak = None
        items = self._load_employees()
        if not emp_id:
            slug = re.sub(r"[^A-Z0-9]+", "", clean_name.upper())[:4] or "EMP"
            taken = {e["employee_id"] for e in items}
            number = len(items) + 1
            while f"{slug}-{number:03d}" in taken:
                number += 1
            emp_id = f"{slug}-{number:03d}"

        photo_filename = f"{re.sub(r'[^a-zA-Z0-9_-]', '_', emp_id)}.jpg"
        photo_path = self.photos_dir / photo_filename
        prepared_photo = self.vision.prepare_for_apilogy(image_bytes, face.bbox)
        photo_path.write_bytes(prepared_photo)
        self._prepared_ref_cache[emp_id] = (photo_path.stat().st_mtime_ns, prepared_photo)

        now_str = local_now().isoformat(timespec="seconds")
        record = {
            "employee_id": emp_id,
            "name": clean_name,
            "department": clean_dept,
            "photo_relpath": str(photo_path.relative_to(self.base_dir)).replace("\\", "/"),
            "detector": face.detector,
            "embedding": face.embedding,
            "status": "Belum Hadir",
            "last_seen": None,
            "created_at": now_str,
        }

        updated = False
        for idx, existing in enumerate(items):
            if existing["employee_id"] == emp_id:
                items[idx] = record
                updated = True
                break
        if not updated:
            items.append(record)

        try:
            self._push_employee_remote(record, prepared_photo)
        except (RuntimeError, httpx.HTTPError) as exc:
            raise ValueError(f"Gagal menyimpan karyawan ke Google Sheet: {exc}") from exc
        self._save_employees_raw(items)
        sheets_client = GoogleSheetsClient(
            base_dir=self.base_dir,
            settings=self.settings,
            transport=self._sheets_transport,
        )
        sheet_col_sync = sheets_client.sync_new_employee_column(
            name=clean_name,
            department=record["department"],
        )
        public_rec = dict(record)
        public_rec.pop("embedding", None)
        public_rec["photo_url"] = f"/api/employees/{emp_id}/photo"
        public_rec["sheet_column_sync"] = sheet_col_sync
        return public_rec

    def delete_employee(self, employee_id: str) -> bool:
        items = self._load_employees_raw()
        if not any(emp["employee_id"] == employee_id for emp in items):
            return False
        try:
            store = self._employee_store()
            if store is not None:
                store.delete_employee_remote(employee_id)
        except (RuntimeError, httpx.HTTPError) as exc:
            raise ValueError(f"Gagal menghapus karyawan dari Google Sheet: {exc}") from exc
        kept = []
        removed = False
        for emp in items:
            if emp["employee_id"] == employee_id:
                removed = True
                p = self.base_dir / emp["photo_relpath"]
                if p.exists():
                    try:
                        p.unlink()
                    except Exception:
                        pass
            else:
                kept.append(emp)
        if removed:
            self._prepared_ref_cache.pop(employee_id, None)
            self._save_employees_raw(kept)
        return removed

    def scan_frame(
        self,
        frame_bytes: bytes,
        background_tasks: Any = None,
        async_verify: bool = False,
    ) -> dict[str, Any]:
        faces = self.vision.detect_faces(frame_bytes)
        if not faces:
            self._pending_streak = None
            return {
                "face_detected": False,
                "recognized": False,
                "message": "Tidak ada wajah di kamera",
            }

        face = faces[0]
        frame_w, frame_h = face.image_size
        short_side = min(frame_w, frame_h)
        if short_side and face.bbox[3] / short_side < float(self.settings.min_face_ratio):
            # Wajah kecil di frame = berdiri terlalu jauh; akurasi turun, jadi tolak sebelum memanggil Apilogy.
            self._pending_streak = None
            return {
                "face_detected": True,
                "recognized": False,
                "too_far": True,
                "bbox": list(face.bbox),
                "detector": face.detector,
                "message": "Wajah terlalu jauh dari kamera. Mendekat sampai wajah mengisi oval.",
            }
        if face.blur_score < self.settings.min_blur_score:
            self._pending_streak = None
            return {
                "face_detected": True,
                "recognized": False,
                "bbox": list(face.bbox),
                "detector": face.detector,
                "message": "Wajah terlalu buram, tahan posisi menghadap kamera",
            }

        employees = self._load_employees()
        if not employees:
            self._pending_streak = None
            return {
                "face_detected": True,
                "recognized": False,
                "bbox": list(face.bbox),
                "detector": face.detector,
                "message": "Wajah terdeteksi, tapi belum ada data karyawan terdaftar",
            }

        ranked = []
        for emp in employees:
            cos_sim = self.vision.cosine_similarity(face.embedding, emp.get("embedding", []))
            ranked.append((cos_sim, emp))
        ranked.sort(key=lambda x: x[0], reverse=True)

        best_cos, best_emp = ranked[0]
        best_pct = round(best_cos * 100.0, 2)
        cos_threshold = float(self.settings.face_cosine_threshold)

        # Gate 1: pre-filter lokal YuNet+SFace (0 kuota Apilogy jika belum mirip siapapun)
        if best_cos < cos_threshold:
            self._pending_streak = None
            return {
                "face_detected": True,
                "recognized": False,
                "bbox": list(face.bbox),
                "detector": face.detector,
                "best_similarity": best_pct,
                "api_error": None,
                "message": f"Wajah belum cocok dengan karyawan terdaftar (skor tertinggi {best_pct}%)",
            }

        cand_id = best_emp["employee_id"]
        now_ts = time.time()

        # Gate 2: cek cooldown SEBELUM memanggil Apilogy API agar kuota tidak terkuras tiap 1.5 detik
        last_ts = self._last_checkin_ts.get(cand_id, 0.0)
        cooldown_active = last_ts > 0.0 and (now_ts - last_ts) < float(max(0, self.settings.cooldown_seconds))
        if cooldown_active:
            cached_sim, cached_prov = self._last_verified.get(cand_id, (best_pct, "yunet-sface-local"))
            public_emp = public_employee(best_emp, "Hadir")
            return {
                "face_detected": True,
                "recognized": True,
                "status": "Hadir",
                "cooldown_active": True,
                "similarity": round(cached_sim, 2),
                "provider": cached_prov,
                "bbox": list(face.bbox),
                "detector": face.detector,
                "employee": public_emp,
                "sheets": {
                    "synced": True,
                    "mode": "cooldown_skip",
                    "detail": "Sudah tercatat Hadir (cooldown aktif)",
                },
                "message": f"{best_emp['name']} terdeteksi — Status: Hadir ({round(cached_sim, 1)}%)",
            }

        # Jika kandidat ini sudah sedang diverifikasi Apilogy di background, kembalikan statusnya tanpa spam API
        if async_verify:
            with self._verify_lock:
                existing_job_id = self._inflight_jobs.get(cand_id)
            if existing_job_id:
                public_emp = public_employee(best_emp)
                return {
                    "face_detected": True,
                    "recognized": False,
                    "verifying_remote": True,
                    "job_id": existing_job_id,
                    "employee": public_emp,
                    "candidate": best_emp["name"],
                    "similarity": best_pct,
                    "provider": "yunet-sface-local",
                    "bbox": list(face.bbox),
                    "detector": face.detector,
                    "message": f"{best_emp['name']} terdeteksi ({best_pct}%) — menunggu verifikasi Apilogy...",
                }

        # Gate 3: stabilisasi N-frame berturut-turut SEBELUM verifikasi Apilogy API
        required_frames = max(1, int(self.settings.confirm_frames))
        if required_frames > 1:
            if (
                self._pending_streak is not None
                and self._pending_streak[0] == cand_id
                and (now_ts - self._pending_streak[2]) <= 6.0
            ):
                streak = self._pending_streak[1] + 1
            else:
                streak = 1
            self._pending_streak = (cand_id, streak, now_ts)
            if streak < required_frames:
                return {
                    "face_detected": True,
                    "recognized": False,
                    "verifying": True,
                    "candidate_id": cand_id,
                    "candidate": best_emp["name"],
                    "similarity": best_pct,
                    "provider": "yunet-sface-local",
                    "bbox": list(face.bbox),
                    "detector": face.detector,
                    "streak": streak,
                    "required_frames": required_frames,
                    "message": f"Memverifikasi {best_emp['name']} ({streak}/{required_frames})... tahan posisi wajah",
                }

        # Gate 4: verifikasi resmi Apilogy BigVision (Liveness v3 + Face Similarity) atau Lokal
        mode = (self.settings.recognition_mode or "hybrid_apilogy").strip().lower()
        has_key = bool(self.settings.apilogy_api_key.strip())

        if mode == "local":
            return self._commit_attendance(
                matched_emp=best_emp,
                matched_sim=best_pct,
                matched_provider="yunet-sface-local",
                liveness_passed=None,
                liveness_score=None,
                face_bbox=face.bbox,
                face_detector=face.detector,
                background_tasks=background_tasks,
            )

        if not has_key:
            if self.settings.allow_local_fallback:
                return self._commit_attendance(
                    matched_emp=best_emp,
                    matched_sim=best_pct,
                    matched_provider="yunet-sface-fallback",
                    liveness_passed=None,
                    liveness_score=None,
                    face_bbox=face.bbox,
                    face_detector=face.detector,
                    background_tasks=background_tasks,
                )
            self._pending_streak = None
            return {
                "face_detected": True,
                "recognized": False,
                "bbox": list(face.bbox),
                "detector": face.detector,
                "best_similarity": best_pct,
                "api_error": "APILOGY_API_KEY belum diisi",
                "message": "API Key Apilogy belum diisi di pengaturan",
            }

        prepared_frame = self.vision.prepare_for_apilogy(frame_bytes, face.bbox)
        shortlisted = [(c, dict(e)) for c, e in ranked[:2] if c >= cos_threshold]

        if async_verify:
            self._pending_streak = None
            job_id = uuid.uuid4().hex[:12]
            public_emp = public_employee(best_emp)
            with self._verify_lock:
                # Keep job dictionary bounded
                if len(self._verify_jobs) > 100:
                    oldest = next(iter(self._verify_jobs))
                    self._verify_jobs.pop(oldest, None)
                self._verify_jobs[job_id] = {
                    "job_id": job_id,
                    "status": "verifying",
                    "employee_id": cand_id,
                    "employee_name": best_emp["name"],
                    "result": None,
                }
                self._inflight_jobs[cand_id] = job_id
            self._bg_pool.submit(
                self._run_async_verify_job,
                job_id,
                cand_id,
                prepared_frame,
                shortlisted,
                dict(best_emp),
                best_pct,
                face.bbox,
                face.detector,
            )
            return {
                "face_detected": True,
                "recognized": False,
                "verifying_remote": True,
                "job_id": job_id,
                "employee": public_emp,
                "candidate": best_emp["name"],
                "similarity": best_pct,
                "provider": "yunet-sface-local",
                "bbox": list(face.bbox),
                "detector": face.detector,
                "message": f"{best_emp['name']} terdeteksi ({best_pct}%) — verifikasi Apilogy berjalan di latar belakang...",
            }

        return self._verify_apilogy_and_commit(
            prepared_frame=prepared_frame,
            shortlisted=shortlisted,
            best_emp=best_emp,
            best_pct=best_pct,
            face_bbox=face.bbox,
            face_detector=face.detector,
            background_tasks=background_tasks,
        )

    def _run_async_verify_job(
        self,
        job_id: str,
        cand_id: str,
        prepared_frame: bytes,
        shortlisted: list[tuple[float, dict[str, Any]]],
        best_emp: dict[str, Any],
        best_pct: float,
        face_bbox: tuple[int, int, int, int],
        face_detector: str,
    ) -> None:
        try:
            result = self._verify_apilogy_and_commit(
                prepared_frame=prepared_frame,
                shortlisted=shortlisted,
                best_emp=best_emp,
                best_pct=best_pct,
                face_bbox=face_bbox,
                face_detector=face_detector,
                background_tasks=None,
            )
            status = "verified" if result.get("recognized") else "rejected"
            with self._verify_lock:
                self._verify_jobs[job_id] = {
                    "job_id": job_id,
                    "status": status,
                    "employee_id": cand_id,
                    "employee_name": best_emp["name"],
                    "result": result,
                }
        except Exception as exc:
            with self._verify_lock:
                self._verify_jobs[job_id] = {
                    "job_id": job_id,
                    "status": "rejected",
                    "employee_id": cand_id,
                    "employee_name": best_emp["name"],
                    "result": {
                        "face_detected": True,
                        "recognized": False,
                        "api_error": str(exc),
                        "message": f"Gagal verifikasi Apilogy: {exc}",
                    },
                }
        finally:
            with self._verify_lock:
                if self._inflight_jobs.get(cand_id) == job_id:
                    self._inflight_jobs.pop(cand_id, None)

    def _verify_apilogy_and_commit(
        self,
        prepared_frame: bytes,
        shortlisted: list[tuple[float, dict[str, Any]]],
        best_emp: dict[str, Any],
        best_pct: float,
        face_bbox: tuple[int, int, int, int],
        face_detector: str,
        background_tasks: Any = None,
    ) -> dict[str, Any]:
        apilogy = self._get_apilogy_client()
        matched_emp: dict[str, Any] | None = None
        matched_sim: float = 0.0
        matched_provider: str = "none"
        api_error: str | None = None
        liveness_passed: bool | None = None
        liveness_score: float | None = None
        api_answered = False

        try:
            first_res = None
            if self.settings.enable_liveness:
                top_ref = self._get_prepared_ref(shortlisted[0][1]) if shortlisted else None
                if top_ref is not None:
                    with ThreadPoolExecutor(max_workers=2) as pool:
                        live_fut = pool.submit(apilogy.check_liveness, prepared_frame)
                        sim_fut = pool.submit(
                            apilogy.compare_faces,
                            prepared_frame,
                            top_ref,
                            self.settings.similarity_threshold,
                        )
                        live_res = live_fut.result()
                        liveness_passed = live_res.passed
                        liveness_score = live_res.score
                        if not live_res.passed:
                            self._pending_streak = None
                            msg = (
                                "Wajah terlalu dekat atau kurang jelas bagi Apilogy, mundurkan sedikit posisi wajah"
                                if live_res.label == "face_not_detected"
                                else f"Anti-Spoofing Apilogy gagal ({live_res.label}, {live_res.score}%). Pastikan wajah asli menghadap kamera."
                            )
                            return {
                                "face_detected": True,
                                "recognized": False,
                                "liveness_passed": False,
                                "liveness_score": live_res.score,
                                "provider": "apilogy-liveness-v3",
                                "bbox": list(face_bbox),
                                "detector": face_detector,
                                "api_error": None,
                                "message": msg,
                            }
                        first_res = sim_fut.result()
                else:
                    live_res = apilogy.check_liveness(prepared_frame)
                    liveness_passed = live_res.passed
                    liveness_score = live_res.score
                    if not live_res.passed:
                        self._pending_streak = None
                        msg = (
                            "Wajah terlalu dekat atau kurang jelas bagi Apilogy, mundurkan sedikit posisi wajah"
                            if live_res.label == "face_not_detected"
                            else f"Anti-Spoofing Apilogy gagal ({live_res.label}, {live_res.score}%). Pastikan wajah asli menghadap kamera."
                        )
                        return {
                            "face_detected": True,
                            "recognized": False,
                            "liveness_passed": False,
                            "liveness_score": live_res.score,
                            "provider": "apilogy-liveness-v3",
                            "bbox": list(face_bbox),
                            "detector": face_detector,
                            "api_error": None,
                            "message": msg,
                        }

            for idx, (_, emp) in enumerate(shortlisted):
                if idx == 0 and first_res is not None:
                    res = first_res
                else:
                    prepared_ref = self._get_prepared_ref(emp)
                    if prepared_ref is None:
                        continue
                    res = apilogy.compare_faces(
                        image_1_bytes=prepared_frame,
                        image_2_bytes=prepared_ref,
                        threshold=self.settings.similarity_threshold,
                    )
                api_answered = True
                if res.similarity > matched_sim:
                    matched_sim = res.similarity
                if res.matched:
                    matched_emp = emp
                    matched_sim = res.similarity
                    matched_provider = (
                        "yunet-sface+apilogy+liveness"
                        if self.settings.enable_liveness
                        else "yunet-sface+apilogy"
                    )
                    break
        except Exception as exc:
            api_error = str(exc)

        if matched_emp is None and not api_answered and api_error and self.settings.allow_local_fallback:
            matched_emp = best_emp
            matched_sim = best_pct
            matched_provider = "yunet-sface-fallback"

        if matched_emp is None:
            self._pending_streak = None
            return {
                "face_detected": True,
                "recognized": False,
                "bbox": list(face_bbox),
                "detector": face_detector,
                "best_similarity": round(matched_sim, 2),
                "liveness_passed": liveness_passed,
                "liveness_score": liveness_score,
                "api_error": api_error,
                "message": (
                    "Gagal menghubungi server Apilogy, silakan scan ulang beberapa saat lagi"
                    if api_error
                    else f"Verifikasi Apilogy menolak kecocokan wajah ({round(matched_sim, 1)}% < {self.settings.similarity_threshold}%)"
                ),
            }

        return self._commit_attendance(
            matched_emp=matched_emp,
            matched_sim=matched_sim,
            matched_provider=matched_provider,
            liveness_passed=liveness_passed,
            liveness_score=liveness_score,
            face_bbox=face_bbox,
            face_detector=face_detector,
            background_tasks=background_tasks,
        )

    def _commit_attendance(
        self,
        matched_emp: dict[str, Any],
        matched_sim: float,
        matched_provider: str,
        liveness_passed: bool | None,
        liveness_score: float | None,
        face_bbox: tuple[int, int, int, int],
        face_detector: str,
        background_tasks: Any = None,
    ) -> dict[str, Any]:
        self._pending_streak = None
        emp_id = matched_emp["employee_id"]
        now_ts = time.time()
        self._last_checkin_ts[emp_id] = now_ts
        self._last_verified[emp_id] = (round(matched_sim, 2), matched_provider)

        sheets_client = GoogleSheetsClient(
            base_dir=self.base_dir,
            settings=self.settings,
            transport=self._sheets_transport,
        )
        if background_tasks is not None:
            payload, sheets_info = sheets_client.record_attendance_local(
                employee_id=emp_id,
                name=matched_emp["name"],
                department=matched_emp.get("department", "Umum"),
                status="Hadir",
                similarity=matched_sim,
                provider=matched_provider,
            )
            if sheets_info["synced"]:
                background_tasks.add_task(sheets_client.sync_attendance_remote, payload)
        else:
            sheets_info = sheets_client.mark_attendance(
                employee_id=emp_id,
                name=matched_emp["name"],
                department=matched_emp.get("department", "Umum"),
                status="Hadir",
                similarity=matched_sim,
                provider=matched_provider,
            )
        now_human = local_now().strftime("%Y-%m-%d %H:%M:%S")
        employees = self._load_employees()
        for item in employees:
            if item["employee_id"] == emp_id:
                item["status"] = "Hadir"
                item["last_seen"] = now_human
                item["last_similarity"] = round(matched_sim, 2)
        self._save_employees_raw(employees)

        public_emp = public_employee(matched_emp, "Hadir")

        return {
            "face_detected": True,
            "recognized": True,
            "status": "Hadir",
            "cooldown_active": False,
            "similarity": round(matched_sim, 2),
            "provider": matched_provider,
            "liveness_passed": liveness_passed,
            "liveness_score": liveness_score,
            "bbox": list(face_bbox),
            "detector": face_detector,
            "employee": public_emp,
            "sheets": sheets_info,
            "message": f"{matched_emp['name']} terdeteksi — Status: Hadir ({round(matched_sim, 1)}%)",
        }

    def get_logs(self, limit: int = 50) -> list[dict[str, Any]]:
        sheets_client = GoogleSheetsClient(
            base_dir=self.base_dir,
            settings=self.settings,
            transport=self._sheets_transport,
        )
        return sheets_client.get_recent_logs(limit=limit)

    def get_live_sheet_roster(self) -> dict[str, Any]:
        sheets_client = GoogleSheetsClient(
            base_dir=self.base_dir,
            settings=self.settings,
            transport=self._sheets_transport,
        )
        return sheets_client.fetch_live_daftar_hadir()
