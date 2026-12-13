import json
from pathlib import Path
import httpx
from src.apilogy_client import ApilogyClient
from src.sheets_client import GoogleSheetsClient, locate_daftar_hadir_matrix
from src.config import AppSettings


def test_apilogy_face_similarity_request_and_parsing():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["api_key"] = request.headers.get("x-api-key")
        captured["content_type"] = request.headers.get("content-type", "")
        captured["body"] = request.content
        return httpx.Response(
            200,
            json={
                "status": True,
                "message": "Success",
                "data": {"similarity": 88.5, "verified": True, "threshold": 70},
            },
        )

    transport = httpx.MockTransport(handler)
    client = ApilogyClient(
        api_key="apilogy-secret-key",
        base_url="https://bigvision.api.apilogy.id/bigvision-fr-prod/1.0.0",
        transport=transport,
    )
    res = client.compare_faces(b"fake-jpg-1", b"fake-jpg-2", threshold=70)
    assert captured["url"] == "https://bigvision.api.apilogy.id/bigvision-fr-prod/1.0.0/analytics/fr/face-similarity"
    assert captured["api_key"] == "apilogy-secret-key"
    assert "multipart/form-data" in captured["content_type"]
    assert b"image_1" in captured["body"]
    assert b"image_2" in captured["body"]
    assert b"threshold" in captured["body"]
    assert res.matched is True
    assert res.similarity == 88.5
    assert res.provider == "apilogy"


def test_apilogy_nested_or_boolean_response_parsing():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"result": {"score": 0.83, "is_same": True}})

    client = ApilogyClient(
        api_key="k",
        base_url="https://bigvision.api.apilogy.id/bigvision-fr-prod/1.0.0",
        transport=httpx.MockTransport(handler),
    )
    res = client.compare_faces(b"1", b"2", threshold=75)
    assert res.matched is True
    assert res.similarity == 83.0


def test_apilogy_bigvision_status_percentage_parsing():
    def make(payload):
        return ApilogyClient(api_key="k", transport=httpx.MockTransport(lambda r: httpx.Response(200, json=payload)))

    same = make({"results": {"status": "same person", "percentage": 100}}).compare_faces(b"1", b"2", threshold=70)
    assert same.matched is True and same.similarity == 100.0
    diff = make({"results": {"status": "not same person", "percentage": 31.2}}).compare_faces(b"1", b"2", threshold=70)
    assert diff.matched is False and diff.similarity == 31.2


def test_sheets_webhook_and_local_csv_log(tmp_path: Path):
    webhook_payloads = []

    def handler(request: httpx.Request) -> httpx.Response:
        webhook_payloads.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(200, json={"ok": True, "updated": "Hadir"})

    settings = AppSettings(
        sheets_mode="webhook",
        sheets_webhook_url="https://script.google.com/macros/s/fake-id/exec",
        summary_tab_name="Rekap Karyawan",
        log_tab_name="Log Absensi",
    )
    sheets = GoogleSheetsClient(base_dir=tmp_path, settings=settings, transport=httpx.MockTransport(handler))
    sync_res = sheets.mark_attendance(
        employee_id="EMP-001",
        name="Budi Santoso",
        department="Engineering",
        status="Hadir",
        similarity=91.2,
        provider="apilogy",
    )
    assert sync_res["synced"] is True
    assert sync_res["mode"] == "webhook"
    assert len(webhook_payloads) == 1
    assert webhook_payloads[0]["employee_id"] == "EMP-001"
    assert webhook_payloads[0]["status"] == "Hadir"
    csv_path = tmp_path / "data" / "attendance" / "attendance_log.csv"
    assert csv_path.exists()
    assert "Budi Santoso" in csv_path.read_text(encoding="utf-8")


def test_locate_daftar_hadir_matrix_matches_it_support_sheet(tmp_path: Path):
    rows = [
        [""] * 12,
        ["", "DAILY REPORT", "", "", "", "", "", "", "Daftar Hadir", "", ""],
        [""] * 12,
        [""] * 12,
        ["", "No", "Tanggal", "Kegiatan", "Progres", "Keterangan", "Lokasi", "", "Tanggal", "Eko Prasetyo Adi Nugroho", "Alamsyah Sahlan"],
        ["", "1", "10/12/2026", "Setup", "Done", "OK", "HO", "", "10/12/2026", "Hadir", "Hadir"],
        ["", "2", "10/13/2026", "Maintenance", "Done", "OK", "HO", "", "10/13/2026", "", "Hadir"],
    ]
    mat = locate_daftar_hadir_matrix(rows)
    assert mat["found"] is True
    assert mat["header_row_idx"] == 4
    assert mat["header_row_num"] == 5
    assert mat["date_col_idx"] == 8  # Column I (0-based 8)
    assert mat["date_col_letter"] == "I"
    assert mat["employees"] == [
        {"name": "Eko Prasetyo Adi Nugroho", "col_index": 9, "col_letter": "J"},
        {"name": "Alamsyah Sahlan", "col_index": 10, "col_letter": "K"},
    ]
    assert mat["last_filled_col"] == 10


def test_apilogy_liveness_v3_parses_real_and_spoof_payloads():
    captured_urls = []

    def make_client(payload):
        def handler(request: httpx.Request) -> httpx.Response:
            captured_urls.append(str(request.url))
            return httpx.Response(200, json=payload)

        return ApilogyClient(
            api_key="k",
            base_url="https://bigvision.api.apilogy.id/bigvision-fr-prod/1.0.0",
            transport=httpx.MockTransport(handler),
        )

    live_res = make_client({"results": [{"liveness": "real", "confidence": "0.73105845"}]}).check_liveness(b"jpg")
    assert captured_urls[-1] == "https://bigvision.api.apilogy.id/bigvision-fr-prod/1.0.0/analytics/fr/face-liveness/v3"
    assert live_res.passed is True
    assert live_res.score == 73.11
    assert live_res.label == "real"

    spoof_res = make_client({"results": [{"liveness": "spoof", "confidence": "0.915"}]}).check_liveness(b"jpg")
    assert spoof_res.passed is False
    assert spoof_res.score == 91.5
    assert spoof_res.label == "spoof"

    empty_res = make_client({"results": []}).check_liveness(b"jpg")
    assert empty_res.passed is False


def test_apilogy_handles_face_not_detected_cleanly():
    live_client = ApilogyClient(
        api_key="k",
        transport=httpx.MockTransport(
            lambda r: httpx.Response(400, json={"message": "image face not detected"})
        ),
    )
    live_res = live_client.check_liveness(b"jpg")
    assert live_res.passed is False
    assert live_res.score == 0.0
    assert live_res.label == "face_not_detected"

    sim_client = ApilogyClient(
        api_key="k",
        transport=httpx.MockTransport(
            lambda r: httpx.Response(
                200,
                json={"results": {"status": "image_1 face not detected", "percentage": 0}},
            )
        ),
    )
    sim_res = sim_client.compare_faces(b"1", b"2", threshold=70)
    assert sim_res.matched is False
    assert sim_res.similarity == 0.0


def test_sync_new_employee_column_writes_name_and_initial_status(tmp_path: Path):
    captured = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(200, json={"ok": True})

    settings = AppSettings(
        sheets_mode="webhook",
        sheets_webhook_url="https://script.google.com/macros/s/fake-id/exec",
        summary_tab_name="IT Support",
        sheet_gid="0",
    )
    sheets = GoogleSheetsClient(base_dir=tmp_path, settings=settings, transport=httpx.MockTransport(handler))
    res = sheets.sync_new_employee_column(name="Rina Putri", department="IT Support")
    assert res["synced"] is True
    assert len(captured) == 1
    assert captured[0]["action"] == "attendance"
    assert captured[0]["name"] == "Rina Putri"
    assert captured[0]["status"] == "Belum Hadir"
    assert captured[0]["date"]


def test_apps_script_error_with_http_200_is_not_reported_as_synced(tmp_path: Path):
    bodies = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(200, json={"ok": False, "error": "unauthorized"})

    settings = AppSettings(
        sheets_mode="webhook",
        sheets_webhook_url="https://script.google.com/macros/s/fake-id/exec",
        sheets_webhook_token="rahasia-bersama",
    )
    sheets = GoogleSheetsClient(base_dir=tmp_path, settings=settings, transport=httpx.MockTransport(handler))
    res = sheets.mark_attendance(employee_id="EMP-001", name="Budi", department="IT", status="Hadir", similarity=90.0, provider="local")
    assert res["synced"] is False
    assert "unauthorized" in res["detail"]
    assert bodies[0]["token"] == "rahasia-bersama"
    assert "rahasia-bersama" not in json.dumps(res)
    assert "rahasia-bersama" not in (tmp_path / "data" / "attendance" / "attendance_log.csv").read_text(encoding="utf-8")

    new_col = sheets.sync_new_employee_column(name="Rina Putri", department="IT")
    assert new_col["synced"] is False and "unauthorized" in new_col["error"]
