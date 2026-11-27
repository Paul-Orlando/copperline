import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.settings import Settings, get_settings


@pytest.fixture
def make_client(tmp_path):
    """Build a test client whose settings point at a throwaway database."""

    def _make(**overrides) -> TestClient:
        values = {"db_path": str(tmp_path / "test.db"), "openrouter_api_key": ""}
        values.update(overrides)
        settings = Settings(_env_file=None, **values)
        app.dependency_overrides[get_settings] = lambda: settings
        return TestClient(app)

    yield _make
    app.dependency_overrides.clear()


@pytest.fixture
def client(make_client) -> TestClient:
    return make_client()
