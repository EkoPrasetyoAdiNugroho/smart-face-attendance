from __future__ import annotations

from contextlib import contextmanager
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

import cv2
import numpy as np
from playwright.sync_api import sync_playwright


PROJECT_ROOT = Path(__file__).resolve().parent.parent
FACE_FIXTURE = Path(__file__).resolve().parent / "fixtures" / "faces" / "EKOP-001.jpg"
ADMIN_PASSWORD = "browser-test-password-2026"


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait_for_server(url: str, process: subprocess.Popen) -> None:
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        if process.poll() is not None:
            output, _ = process.communicate()
            raise RuntimeError(f"Test server exited with status {process.returncode}: {output.strip()}")
        try:
            with urllib.request.urlopen(url, timeout=1) as response:
                if response.status == 200:
                    return
        except (OSError, urllib.error.URLError):
            time.sleep(0.2)
    raise RuntimeError("Test server did not become ready")


@contextmanager
def _running_server(tmp_path: Path):
    port = _free_port()
    base_url = f"http://127.0.0.1:{port}"
    env = os.environ.copy()
    env.update(
        {
            "ADMIN_PASSWORD": ADMIN_PASSWORD,
            "DATA_ROOT": str(tmp_path / "server-data"),
            "ENABLE_YOLO": "false",
            "APILOGY_API_KEY": "",
            "SHEETS_WEBHOOK_URL": "",
            "SHEETS_WEBHOOK_TOKEN": "",
            "GOOGLE_SHEET_ID": "",
            "EMPLOYEE_STORE": "local",
            "SHEETS_MODE": "local_only",
        }
    )
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "src.app:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--log-level",
            "error",
        ],
        cwd=PROJECT_ROOT,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    try:
        _wait_for_server(f"{base_url}/api/health", process)
        yield base_url
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=10)


def _write_y4m(path: Path, frame_bgr: np.ndarray, frames: int = 15) -> None:
    """Video mentah untuk kamera palsu Chromium (--use-file-for-fake-video-capture)."""
    height, width = frame_bgr.shape[:2]
    yuv = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2YUV_I420).tobytes()
    with path.open("wb") as handle:
        handle.write(f"YUV4MPEG2 W{width} H{height} F15:1 Ip A1:1\n".encode())
        for _ in range(frames):
            handle.write(b"FRAME\n")
            handle.write(yuv)


def test_kiosk_oval_guide_warns_when_face_is_too_far(tmp_path: Path):
    far_frame = np.full((720, 1280, 3), 205, dtype=np.uint8)
    face = cv2.imread(str(FACE_FIXTURE))
    far_frame[300:560, 510:770] = cv2.resize(face, (260, 260), interpolation=cv2.INTER_AREA)
    video_file = tmp_path / "far-face.y4m"
    _write_y4m(video_file, far_frame)

    with _running_server(tmp_path) as base_url, sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            headless=True,
            args=[
                "--use-fake-ui-for-media-stream",
                "--use-fake-device-for-media-stream",
                f"--use-file-for-fake-video-capture={video_file}",
            ],
        )
        try:
            context = browser.new_context(viewport={"width": 1280, "height": 900}, permissions=["camera"])
            page = context.new_page()
            page_errors: list[str] = []
            page.on("pageerror", lambda error: page_errors.append(str(error)))
            page.goto(base_url, wait_until="networkidle")
            guide = page.locator("#faceGuide")
            hint = page.locator("#guideHint")
            assert not guide.is_visible()

            page.get_by_role("button", name="Nyalakan kamera").click()
            page.get_by_role("button", name="Matikan kamera").wait_for()
            deadline = time.monotonic() + 10
            while page.evaluate("document.getElementById('cameraVideo').readyState") < 2:
                assert time.monotonic() < deadline, "fake camera never produced a frame"
                time.sleep(0.1)
            assert guide.is_visible()
            assert hint.inner_text() == "Dekatkan wajah sampai mengisi oval"

            page.get_by_role("button", name="Periksa sekarang").click()
            page.get_by_role("heading", name="Wajah terlalu jauh").wait_for()
            assert "is-far" in (guide.get_attribute("class") or "")
            assert hint.inner_text() == "Terlalu jauh — mendekat ke kamera"
            page.screenshot(path=str(tmp_path / "kiosk-far.png"))
            assert page_errors == []
        finally:
            browser.close()


def test_admin_and_kiosk_browser_flows(tmp_path: Path):
    with _running_server(tmp_path) as base_url:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            context = browser.new_context(viewport={"width": 360, "height": 800})
            page = context.new_page()
            page_errors: list[str] = []
            settings_posts: list[dict] = []
            page.on("pageerror", lambda error: page_errors.append(str(error)))
            page.on(
                "request",
                lambda request: settings_posts.append(request.post_data_json)
                if request.url.endswith("/api/settings") and request.method == "POST"
                else None,
            )

            try:
                page.add_init_script(
                    """Object.defineProperty(navigator, "mediaDevices", {
                      configurable: true,
                      value: { getUserMedia: () => Promise.reject(
                        new DOMException("Permission denied", "NotAllowedError")
                      ) }
                    });"""
                )
                page.goto(base_url, wait_until="networkidle")
                page.get_by_role("button", name="Nyalakan kamera").click()
                page.get_by_role("heading", name="Izin kamera diperlukan").wait_for()

                page.goto(f"{base_url}/admin", wait_until="networkidle")
                assert page.locator("#adminLogin").is_visible()
                page.get_by_label("Password admin").fill(ADMIN_PASSWORD)
                page.get_by_role("button", name="Masuk").click()
                page.locator("#adminApp").wait_for(state="visible")
                assert page.get_by_role("heading", name="Ringkasan absensi", exact=True).is_visible()
                assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")
                employee_nav = page.locator('.admin-nav-button[data-view="employees"]')
                employee_nav.focus()
                page.keyboard.press("Enter")
                assert page.locator("#view-employees").is_visible()
                page.locator('.admin-nav-button[data-view="overview"]').focus()
                page.keyboard.press("Enter")
                page.screenshot(path=str(tmp_path / "admin-mobile.png"), full_page=True)

                page.get_by_role("button", name="Daftar karyawan").click()
                page.get_by_label("Nama lengkap").fill("Browser E2E Staff")
                page.get_by_label("ID karyawan").fill("PW-E2E-001")
                page.get_by_label("Divisi / tab Sheet").fill("Test")
                page.locator("#employeePhoto").set_input_files(FACE_FIXTURE)
                page.get_by_role("button", name="Daftarkan karyawan").click()
                page.get_by_text("Karyawan Browser E2E Staff berhasil didaftarkan tanpa retrain model!").wait_for()

                page.locator('.admin-nav-button[data-view="employees"]').click()
                delete_button = page.get_by_role("button", name="Hapus karyawan Browser E2E Staff")
                delete_button.wait_for()
                page.once("dialog", lambda dialog: dialog.accept())
                delete_button.click()
                page.get_by_text("Browser E2E Staff", exact=True).wait_for(state="detached")

                page.get_by_role("button", name="Daftar karyawan").click()
                page.get_by_label("Nama lengkap").fill("Large Image Probe")
                page.get_by_label("ID karyawan").fill("PW-LARGE-001")
                page.evaluate(
                    """() => {
                      const originalFetch = window.fetch.bind(window);
                      window.fetch = (url, options = {}) => {
                        if (String(url) === "/api/employees" && options.method === "POST") {
                          const photo = options.body.get("photo");
                          window.__compressedPhoto = { size: photo.size, type: photo.type };
                          return Promise.resolve(new Response(
                            JSON.stringify({ detail: "Test intercepted" }),
                            { status: 400, headers: { "Content-Type": "application/json" } }
                          ));
                        }
                        return originalFetch(url, options);
                      };
                    }"""
                )
                noisy_image = np.random.default_rng(2026).integers(0, 256, (1800, 1800, 3), dtype=np.uint8)
                ok, encoded_image = cv2.imencode(".png", noisy_image)
                assert ok
                assert len(encoded_image) > 4 * 1024 * 1024
                page.locator("#employeePhoto").set_input_files(
                    {
                        "name": "large-photo.png",
                        "mimeType": "image/png",
                        "buffer": encoded_image.tobytes(),
                    }
                )
                page.get_by_role("button", name="Daftarkan karyawan").click()
                page.get_by_text("Test intercepted").wait_for()
                compressed = page.evaluate("window.__compressedPhoto")
                assert compressed["type"] == "image/jpeg"
                assert compressed["size"] <= 4 * 1024 * 1024

                page.add_init_script(
                    "HTMLCanvasElement.prototype.toBlob = function (callback) { "
                    "if (typeof callback === 'function') callback(null); };"
                )
                page.reload(wait_until="networkidle")
                page.locator("#adminApp").wait_for(state="visible")
                page.get_by_role("button", name="Daftar karyawan").click()
                page.get_by_label("Nama lengkap").fill("Encoding Failure Probe")
                page.get_by_label("ID karyawan").fill("PW-ENCODE-001")
                page.locator("#employeePhoto").set_input_files(FACE_FIXTURE)
                page.get_by_role("button", name="Daftarkan karyawan").click()
                page.locator("#employeeMessage.is-error").wait_for()
                assert page.locator("#employeeMessage").inner_text() == (
                    "Browser gagal mengubah foto ke JPEG. Pilih JPG atau PNG lain."
                )

                page.get_by_role("button", name="Pengaturan").click()
                page.get_by_role("button", name="Simpan pengaturan").click()
                page.get_by_text("Pengaturan berhasil disimpan.").wait_for()
                assert settings_posts
                assert "apilogy_api_key" not in settings_posts[-1]
                assert "sheets_webhook_url" not in settings_posts[-1]
                assert "sheets_webhook_token" not in settings_posts[-1]

                malicious_name = '<img src=x onerror="alert(1)">'
                page.route(
                    "**/api/employees",
                    lambda route: route.fulfill(
                        status=200,
                        content_type="application/json",
                        body=json.dumps(
                            {
                                "employees": [
                                    {
                                        "employee_id": "SAFE-001",
                                        "name": malicious_name,
                                        "department": "Test",
                                        "status": "Hadir",
                                    }
                                ]
                            }
                        ),
                    ),
                )
                page.reload(wait_until="networkidle")
                page.locator('.admin-nav-button[data-view="employees"]').click()
                assert page.locator("#employeesTable img").count() == 0
                assert malicious_name in page.locator("#employeesTable").inner_text()
                assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")

                page.set_viewport_size({"width": 1280, "height": 900})
                assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")
                page.screenshot(path=str(tmp_path / "admin-desktop.png"), full_page=True)
                assert page_errors == []
            finally:
                context.close()
                browser.close()
