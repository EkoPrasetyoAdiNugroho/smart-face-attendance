from __future__ import annotations

import csv
import io
import re
from datetime import date, datetime
from pathlib import Path
from typing import Any
import httpx
from src.config import AppSettings, local_now


def _col_idx_to_a1(col_idx_zero_based: int) -> str:
    """Convert 0-based column index (e.g. 8 -> 'I', 9 -> 'J') to A1 column letters."""
    n = col_idx_zero_based + 1
    letters = []
    while n > 0:
        n, rem = divmod(n - 1, 26)
        letters.append(chr(65 + rem))
    return "".join(reversed(letters))


def _parse_date_tuple(text: str) -> tuple[int, int, int] | None:
    s = str(text or "").strip()
    if not s:
        return None
    m_iso = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})$", s)
    if m_iso:
        return int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3))
    m_slash = re.match(r"^(\d{1,2})/(\d{1,2})/(\d{2,4})$", s)
    if m_slash:
        a, b, y = int(m_slash.group(1)), int(m_slash.group(2)), int(m_slash.group(3))
        if y < 100:
            y += 2000
        # Format di sheet IT Support adalah M/D/YYYY (contoh: 10/27/2026)
        if 1 <= a <= 12:
            return y, a, b
        return y, b, a
    return None


def locate_daftar_hadir_matrix(rows: list[list[str]]) -> dict[str, Any]:
    """
    Temukan posisi tabel 'Daftar Hadir' pada sheet (contoh tab 'IT Support' gid=204418782):
    - Baris 2 Kolom I (indeks 8): 'Daftar Hadir'
    - Baris 5 Kolom I (indeks 8): 'Tanggal' | Kolom J: 'Eko Prasetyo Adi Nugroho' | Kolom K: 'Alamsyah Sahlan'
    """
    date_col_idx = 8  # default Kolom I (0-based)
    header_row_idx = 4  # default Baris 5 (0-based)
    found = False

    for r_idx in range(min(10, len(rows))):
        row = rows[r_idx]
        for c_idx, val in enumerate(row):
            if str(val).strip().lower() == "daftar hadir":
                date_col_idx = c_idx
                for hr in range(r_idx + 1, min(r_idx + 6, len(rows))):
                    if c_idx < len(rows[hr]) and str(rows[hr][c_idx]).strip().lower() == "tanggal":
                        header_row_idx = hr
                        found = True
                        break
                break
        if found:
            break

    if not found:
        for r_idx in range(min(10, len(rows))):
            row = rows[r_idx]
            for c_idx in range(min(6, len(row)), len(row)):
                if str(row[c_idx]).strip().lower() == "tanggal":
                    date_col_idx = c_idx
                    header_row_idx = r_idx
                    found = True
                    break
            if found:
                break

    employees: list[dict[str, Any]] = []
    last_filled_col = date_col_idx
    if header_row_idx < len(rows):
        hrow = rows[header_row_idx]
        for c_idx in range(date_col_idx + 1, len(hrow)):
            emp_name = str(hrow[c_idx]).strip()
            if emp_name:
                last_filled_col = c_idx
                employees.append(
                    {
                        "name": emp_name,
                        "col_index": c_idx,
                        "col_letter": _col_idx_to_a1(c_idx),
                    }
                )

    return {
        "found": found,
        "date_col_idx": date_col_idx,
        "date_col_letter": _col_idx_to_a1(date_col_idx),
        "header_row_idx": header_row_idx,
        "header_row_num": header_row_idx + 1,
        "last_filled_col": last_filled_col,
        "employees": employees,
    }


class GoogleSheetsClient:
    def __init__(
        self,
        base_dir: Path,
        settings: AppSettings,
        transport: httpx.BaseTransport | None = None,
    ):
        self.base_dir = base_dir
        self.settings = settings
        self._transport = transport
        self.attendance_dir = self.base_dir / "data" / "attendance"
        self.attendance_dir.mkdir(parents=True, exist_ok=True)
        self.csv_path = self.attendance_dir / "attendance_log.csv"

    def _append_local_csv(self, row: dict[str, Any]) -> None:
        file_exists = self.csv_path.exists()
        fieldnames = [
            "timestamp",
            "date",
            "time",
            "employee_id",
            "name",
            "department",
            "status",
            "similarity",
            "provider",
            "sheets_mode",
        ]
        with self.csv_path.open("a", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            if not file_exists:
                writer.writeheader()
            writer.writerow({k: row.get(k, "") for k in fieldnames})

    def get_recent_logs(self, limit: int = 50) -> list[dict[str, Any]]:
        if not self.csv_path.exists():
            return []
        with self.csv_path.open("r", newline="", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        return list(reversed(rows[-limit:]))

    def fetch_live_daftar_hadir(self, target_date: date | None = None) -> dict[str, Any]:
        """
        Baca tabel 'Daftar Hadir' langsung dari link Google Sheet (CSV export).
        Butuh Sheet yang bisa dilihat siapa pun yang punya link; bila privat, panel roster kosong tetapi absensi tetap jalan.
        """
        sheet_id = self.settings.google_sheet_id.strip()
        gid = getattr(self.settings, "sheet_gid", "0") or "0"
        if not sheet_id:
            return {"ok": False, "employees": [], "error": "Google Sheet belum dihubungkan. Isi ID Google Sheet di Pengaturan."}

        url = f"https://docs.google.com/spreadsheets/d/{sheet_id}/export?format=csv&gid={gid}"
        try:
            with httpx.Client(timeout=10.0, transport=self._transport, follow_redirects=True) as client:
                resp = client.get(url)
                resp.raise_for_status()
                csv_text = resp.text
        except Exception as exc:
            return {"ok": False, "employees": [], "error": str(exc)}

        rows = list(csv.reader(io.StringIO(csv_text)))
        matrix = locate_daftar_hadir_matrix(rows)
        dt = target_date or local_now().date()
        target_tuple = (dt.year, dt.month, dt.day)

        date_col = matrix["date_col_idx"]
        header_row = matrix["header_row_idx"]
        matched_date_row_idx: int | None = None
        matched_date_str = f"{dt.month}/{dt.day}/{dt.year}"

        for r_idx in range(header_row + 1, len(rows)):
            row = rows[r_idx]
            d_str = str(row[date_col]).strip() if date_col < len(row) else ""
            if _parse_date_tuple(d_str) == target_tuple:
                matched_date_row_idx = r_idx
                matched_date_str = d_str
                break

        roster: list[dict[str, Any]] = []
        for emp in matrix["employees"]:
            c_idx = emp["col_index"]
            cell_status = ""
            if matched_date_row_idx is not None and c_idx < len(rows[matched_date_row_idx]):
                cell_status = str(rows[matched_date_row_idx][c_idx]).strip()
            roster.append(
                {
                    "name": emp["name"],
                    "column": emp["col_letter"],
                    "header_cell": f"{emp['col_letter']}{matrix['header_row_num']}",
                    "today_cell": (
                        f"{emp['col_letter']}{matched_date_row_idx + 1}"
                        if matched_date_row_idx is not None
                        else f"{emp['col_letter']}?"
                    ),
                    "today_status": cell_status or "Belum Isi",
                }
            )

        return {
            "ok": True,
            "sheet_id": sheet_id,
            "sheet_gid": gid,
            "tab_name": self.settings.summary_tab_name,
            "today_date": matched_date_str,
            "today_row": (matched_date_row_idx + 1) if matched_date_row_idx is not None else None,
            "employees": roster,
        }

    def sync_new_employee_column(self, name: str, department: str = "IT Support") -> dict[str, Any]:
        """Tambahkan kolom nama karyawan baru beserta status awal 'Belum Hadir' pada tanggal hari ini di Daftar Hadir."""
        now = local_now()
        payload = {
            "action": "attendance",
            "date": now.strftime("%Y-%m-%d"),
            "status": "Belum Hadir",
            "name": name.strip(),
            "department": department.strip() or self.settings.summary_tab_name,
            "summary_tab": self.settings.summary_tab_name,
            "sheet_gid": getattr(self.settings, "sheet_gid", "0"),
        }
        mode = self._resolve_mode()
        try:
            if mode == "webhook" and self.settings.sheets_webhook_url.strip():
                with httpx.Client(timeout=10.0, transport=self._transport, follow_redirects=True) as client:
                    resp = client.post(self.settings.sheets_webhook_url.strip(), json=self._with_token(payload))
                    resp.raise_for_status()
                    self._raise_if_script_error(resp)
                    return {"synced": True, "mode": mode}
            elif mode == "service_account":
                self._sync_via_service_account(payload)
                return {"synced": True, "mode": mode}
        except Exception as exc:
            return {"synced": False, "mode": mode, "error": str(exc)}
        return {"synced": False, "mode": mode}

    # --- Penyimpanan karyawan di tab "Karyawan" (butuh Apps Script versi dengan doGet) ---
    def _webhook_url(self) -> str:
        url = self.settings.sheets_webhook_url.strip()
        if not url:
            raise RuntimeError("SHEETS_WEBHOOK_URL kosong; penyimpanan karyawan di Sheet butuh Apps Script Webhook")
        return url

    def _with_token(self, payload: dict[str, Any]) -> dict[str, Any]:
        # Token rahasia bersama dengan Apps Script (Script Property WEBHOOK_TOKEN); tidak ikut ke CSV/respons karena ditambah saat kirim.
        token = self.settings.sheets_webhook_token.strip()
        return {**payload, "token": token} if token else payload

    @staticmethod
    def _raise_if_script_error(resp: httpx.Response) -> None:
        # Apps Script selalu membalas HTTP 200, jadi kegagalan (mis. token salah) hanya terlihat di isi JSON.
        try:
            body = resp.json()
        except ValueError:
            return
        if isinstance(body, dict) and body.get("ok") is False:
            raise RuntimeError(f"Apps Script error: {body.get('error', 'unknown')}")

    def _webhook_json(self, resp: httpx.Response) -> dict[str, Any]:
        resp.raise_for_status()
        try:
            data = resp.json()
        except ValueError as exc:
            raise RuntimeError("Apps Script belum diperbarui (tidak ada doGet/aksi karyawan). Paste ulang scripts/google_apps_script.gs lalu deploy versi baru") from exc
        if not data.get("ok"):
            raise RuntimeError(f"Apps Script error: {data.get('error', 'unknown')}")
        return data

    def employee_store_ready(self) -> bool:
        with httpx.Client(timeout=15.0, transport=self._transport, follow_redirects=True) as client:
            data = self._webhook_json(client.get(self._webhook_url(), params=self._with_token({"action": "ping"})))
        return bool(data.get("employee_store"))

    def list_employees_remote(self) -> list[dict[str, Any]]:
        with httpx.Client(timeout=20.0, transport=self._transport, follow_redirects=True) as client:
            data = self._webhook_json(client.get(self._webhook_url(), params=self._with_token({"action": "list_employees"})))
        return list(data.get("employees") or [])

    def upsert_employee_remote(self, employee: dict[str, Any]) -> None:
        with httpx.Client(timeout=20.0, transport=self._transport, follow_redirects=True) as client:
            self._webhook_json(client.post(self._webhook_url(), json=self._with_token({"action": "upsert_employee", "employee": employee})))

    def delete_employee_remote(self, employee_id: str) -> None:
        with httpx.Client(timeout=20.0, transport=self._transport, follow_redirects=True) as client:
            self._webhook_json(client.post(self._webhook_url(), json=self._with_token({"action": "delete_employee", "employee_id": employee_id})))

    def _resolve_mode(self) -> str:
        mode = self.settings.sheets_mode
        if mode == "auto":
            if self.settings.sheets_webhook_url.strip():
                return "webhook"
            if self.settings.google_sheet_id.strip() and self.settings.google_service_account_json.strip():
                return "service_account"
            return "local_only"
        return mode

    def record_attendance_local(
        self,
        employee_id: str,
        name: str,
        department: str,
        status: str = "Hadir",
        similarity: float = 100.0,
        provider: str = "apilogy",
        target_date: str | None = None,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        now = local_now()
        date_str = target_date or now.strftime("%Y-%m-%d")
        mode = self._resolve_mode()
        payload = {
            "action": "attendance",
            "timestamp": now.isoformat(timespec="seconds"),
            "date": date_str,
            "time": now.strftime("%H:%M:%S"),
            "employee_id": employee_id,
            "name": name,
            "department": department or self.settings.summary_tab_name,
            "status": status,
            "similarity": round(float(similarity), 2),
            "provider": provider,
            "summary_tab": self.settings.summary_tab_name,
            "sheet_gid": getattr(self.settings, "sheet_gid", "0"),
            "log_tab": self.settings.log_tab_name,
            "sheets_mode": mode,
        }
        self._append_local_csv(payload)
        will_sync_remote = (
            (mode == "webhook" and bool(self.settings.sheets_webhook_url.strip()))
            or mode == "service_account"
        )
        detail = (
            "Tersimpan di CSV lokal; sinkronisasi Google Sheet berjalan di latar belakang"
            if will_sync_remote
            else "Tersimpan di CSV lokal (Pasang URL Apps Script / Service Account untuk auto-update Google Sheet)"
        )
        result = {"synced": will_sync_remote, "mode": mode, "detail": detail, "record": payload}
        return payload, result

    def sync_attendance_remote(self, payload: dict[str, Any]) -> dict[str, Any]:
        mode = payload.get("sheets_mode") or self._resolve_mode()
        result: dict[str, Any] = {"synced": False, "mode": mode, "detail": "", "record": payload}
        try:
            if mode == "webhook" and self.settings.sheets_webhook_url.strip():
                with httpx.Client(timeout=12.0, transport=self._transport, follow_redirects=True) as client:
                    resp = client.post(self.settings.sheets_webhook_url.strip(), json=self._with_token(payload))
                    resp.raise_for_status()
                    self._raise_if_script_error(resp)
                    result["synced"] = True
                    result["detail"] = "Terkirim ke Google Sheet (Daftar Hadir) via Apps Script Webhook"
            elif mode == "service_account":
                cell_ref = self._sync_via_service_account(payload)
                result["synced"] = True
                result["detail"] = f"Terkirim ke Google Sheet ({cell_ref} = Hadir) via Service Account"
            else:
                result["detail"] = "Tersimpan di CSV lokal (Pasang URL Apps Script / Service Account untuk auto-update Google Sheet)"
        except Exception as exc:
            result["synced"] = False
            result["detail"] = f"Gagal sync Google Sheet ({exc}); tersimpan di CSV lokal"
        return result

    def mark_attendance(
        self,
        employee_id: str,
        name: str,
        department: str,
        status: str = "Hadir",
        similarity: float = 100.0,
        provider: str = "apilogy",
        target_date: str | None = None,
    ) -> dict[str, Any]:
        payload, _ = self.record_attendance_local(
            employee_id=employee_id,
            name=name,
            department=department,
            status=status,
            similarity=similarity,
            provider=provider,
            target_date=target_date,
        )
        return self.sync_attendance_remote(payload)

    def _sync_via_service_account(self, payload: dict[str, Any]) -> str:
        from google.oauth2.service_account import Credentials
        from googleapiclient.discovery import build

        cred_path = Path(self.settings.google_service_account_json)
        if not cred_path.is_absolute():
            cred_path = self.base_dir / cred_path
        if not cred_path.exists():
            raise FileNotFoundError(f"File Service Account tidak ditemukan: {cred_path}")

        scopes = ["https://www.googleapis.com/auth/spreadsheets"]
        creds = Credentials.from_service_account_file(str(cred_path), scopes=scopes)
        service = build("sheets", "v4", credentials=creds, cache_discovery=False)
        sheet_id = self.settings.google_sheet_id.strip()

        dept = str(payload.get("department") or "").strip()
        known_tabs = {"it support", "ga", "marcom", "bcls"}
        tab_name = dept if dept.lower() in known_tabs else (self.settings.summary_tab_name or "IT Support")

        read_res = (
            service.spreadsheets()
            .values()
            .get(spreadsheetId=sheet_id, range=f"'{tab_name}'!A1:Z80")
            .execute()
        )
        rows: list[list[str]] = read_res.get("values", [])
        matrix = locate_daftar_hadir_matrix(rows)
        header_row_num = matrix["header_row_num"]
        date_col_idx = matrix["date_col_idx"]
        date_col_letter = matrix["date_col_letter"]

        target_name = str(payload.get("name") or "").strip()
        target_lower = target_name.lower()
        emp_col_letter: str | None = None

        for emp in matrix["employees"]:
            e_lower = emp["name"].lower()
            if e_lower == target_lower or target_lower in e_lower or e_lower in target_lower:
                emp_col_letter = emp["col_letter"]
                break

        # Jika karyawan baru belum punya kolom di Daftar Hadir, tambahkan di sebelah kanan kolom terakhir
        if emp_col_letter is None:
            new_col_idx = matrix["last_filled_col"] + 1
            emp_col_letter = _col_idx_to_a1(new_col_idx)
            service.spreadsheets().values().update(
                spreadsheetId=sheet_id,
                range=f"'{tab_name}'!{emp_col_letter}{header_row_num}",
                valueInputOption="USER_ENTERED",
                body={"values": [[target_name]]},
            ).execute()

        if payload.get("action") == "enroll":
            return f"'{tab_name}'!{emp_col_letter}{header_row_num}"

        target_tuple = _parse_date_tuple(payload.get("date", "")) or (
            local_now().year,
            local_now().month,
            local_now().day,
        )
        date_row_num: int | None = None
        first_empty_row_num: int | None = None

        for r_idx in range(matrix["header_row_idx"] + 1, len(rows)):
            row = rows[r_idx]
            d_val = str(row[date_col_idx]).strip() if date_col_idx < len(row) else ""
            next_val = str(row[date_col_idx + 1]).strip() if (date_col_idx + 1) < len(row) else ""
            if not d_val and "%" in next_val:
                break
            if not d_val:
                if first_empty_row_num is None:
                    first_empty_row_num = r_idx + 1
                continue
            if _parse_date_tuple(d_val) == target_tuple:
                date_row_num = r_idx + 1
                break

        if date_row_num is None:
            date_row_num = first_empty_row_num or (len(rows) + 1)
            formatted_date = f"{target_tuple[1]}/{target_tuple[2]}/{target_tuple[0]}"
            service.spreadsheets().values().update(
                spreadsheetId=sheet_id,
                range=f"'{tab_name}'!{date_col_letter}{date_row_num}",
                valueInputOption="USER_ENTERED",
                body={"values": [[formatted_date]]},
            ).execute()

        cell_ref = f"'{tab_name}'!{emp_col_letter}{date_row_num}"
        service.spreadsheets().values().update(
            spreadsheetId=sheet_id,
            range=cell_ref,
            valueInputOption="USER_ENTERED",
            body={"values": [[payload.get("status", "Hadir")]]},
        ).execute()
        return cell_ref
