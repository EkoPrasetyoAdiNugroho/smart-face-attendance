import pytest
from fastapi.testclient import TestClient

from src.security import AdminAuth

ADMIN_PASSWORD = "test-admin-password"
CLEAN_ENV = (
    "APILOGY_API_KEY",
    "APILOGY_BASE_URL",
    "SHEETS_MODE",
    "SHEETS_WEBHOOK_URL",
    "SHEETS_WEBHOOK_TOKEN",
    "GOOGLE_SHEET_ID",
    "GOOGLE_SHEET_GID",
    "GOOGLE_SERVICE_ACCOUNT_JSON",
    "EMPLOYEE_STORE",
    "RECOGNITION_MODE",
    "DATA_ROOT",
    "VERCEL",
)


@pytest.fixture(autouse=True)
def admin_session(monkeypatch):
    """Env bersih dan login admin otomatis untuk setiap TestClient.

    Klien anonim dibuat dengan TestClient(app, headers={}). Hasil fixture memuat password dan token yang dipakai.
    """
    for name in CLEAN_ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("ADMIN_PASSWORD", ADMIN_PASSWORD)
    token = AdminAuth(ADMIN_PASSWORD).issue_token()
    original_init = TestClient.__init__

    def init(self, *args, **kwargs):
        kwargs.setdefault("headers", {"Authorization": f"Bearer {token}"})
        original_init(self, *args, **kwargs)

    monkeypatch.setattr(TestClient, "__init__", init)
    return {"password": ADMIN_PASSWORD, "token": token}
