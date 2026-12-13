from __future__ import annotations

from html.parser import HTMLParser
from pathlib import Path

from fastapi.testclient import TestClient

from src.app import create_app


class AttributeAudit(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.inline_attributes: list[str] = []
        self.inline_scripts = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        self.inline_attributes.extend(
            f"{tag}[{name}]"
            for name in values
            if name == "style" or name.lower().startswith("on")
        )
        if tag == "script" and not values.get("src"):
            self.inline_scripts += 1


def _client(tmp_path: Path) -> TestClient:
    return TestClient(create_app(base_dir=tmp_path, enable_yolo=False))


def test_public_home_is_a_kiosk_not_the_admin_dashboard(tmp_path: Path):
    response = _client(tmp_path).get("/")

    assert response.status_code == 200
    assert "lang=\"id\"" in response.text
    assert "AI Connect" in response.text
    assert "id=\"btnCamera\"" in response.text
    assert "<video" in response.text
    assert "settingsForm" not in response.text
    assert "enrollForm" not in response.text
    assert "employeesGrid" not in response.text


def test_admin_route_serves_a_login_surface(tmp_path: Path):
    response = _client(tmp_path).get("/admin")

    assert response.status_code == 200
    assert "adminLoginForm" in response.text
    assert "type=\"password\"" in response.text
    assert "id=\"adminApp\"" in response.text
    script = _client(tmp_path).get("/static/admin.js")
    assert script.status_code == 200
    assert "adminLoginForm" in script.text
    assert "innerHTML" not in script.text
    assert _client(tmp_path).get("/static/app.js").status_code == 404


def test_pages_use_external_scripts_and_no_inline_execution_or_styles(tmp_path: Path):
    client = _client(tmp_path)
    for path in ("/", "/admin"):
        page = client.get(path).text
        audit = AttributeAudit()
        audit.feed(page)

        assert audit.inline_attributes == []
        assert audit.inline_scripts == 0


def test_brand_assets_are_served_from_same_origin(tmp_path: Path):
    client = _client(tmp_path)
    for path in (
        "/static/assets/ai-connect.png",
        "/static/assets/ai-connect-white.png",
        "/static/assets/favicon.png",
    ):
        response = client.get(path)
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("image/")
        assert len(response.content) > 100
