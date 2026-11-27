import pytest
from fastapi.testclient import TestClient

from app.copper_api import copper_client
from app.main import app
from app.market import Market, get_market
from app.settings import Settings, get_settings
from eval.fixture import EVAL_PRICES
from tests.fakes import FakeModel, ai_settings, scripted_respond


@pytest.fixture
def market() -> Market:
    """A seeded market frozen at the evaluation prices."""
    m = Market(seed=7)
    m.freeze(EVAL_PRICES)
    return m


@pytest.fixture
def make_client(tmp_path, market):
    """Build a test client whose settings point at a throwaway database.

    Each client has its own cookie jar, so two clients are two separate visitors.
    """

    def _make(raise_server_exceptions: bool = True, **overrides) -> TestClient:
        values = {
            "db_path": str(tmp_path / "test.db"),
            "openrouter_api_key": "",
            "session_secret": "test-secret",
        }
        values.update(overrides)
        settings = Settings(_env_file=None, **values)
        app.dependency_overrides[get_settings] = lambda: settings
        app.dependency_overrides[get_market] = lambda: market
        return TestClient(app, raise_server_exceptions=raise_server_exceptions)

    yield _make
    app.dependency_overrides.clear()


@pytest.fixture
def client(make_client) -> TestClient:
    return make_client()


def buy(client: TestClient, ticker: str, shares=None, amount=None):
    body = {"ticker": ticker, "side": "buy"}
    if shares is not None:
        body["shares"] = shares
    if amount is not None:
        body["amount"] = amount
    return client.post("/api/orders", json=body)


def sell(client: TestClient, ticker: str, shares):
    return client.post("/api/orders", json={"ticker": ticker, "side": "sell", "shares": shares})


@pytest.fixture
def eval_client(client, market) -> TestClient:
    """A visitor holding the evaluation test portfolio, built through the real engine.

    10 AAPL (avg $185), 5 NVDA (avg $760), 20 JPM (avg $190), cash $550; then prices move to
    AAPL $190, NVDA $800, JPM $195.
    """
    market.freeze({"AAPL": 185, "NVDA": 760, "JPM": 190})
    for ticker, qty in (("AAPL", 10), ("NVDA", 5), ("JPM", 20)):
        assert buy(client, ticker, shares=qty).status_code == 200
    market.freeze(EVAL_PRICES)
    return client


@pytest.fixture
def copper_model(make_client) -> FakeModel:
    """A fake model behind Copper's API (installed after make_client sets the overrides)."""
    model = FakeModel(respond=scripted_respond)
    app.dependency_overrides[copper_client] = lambda: model.client(ai_settings())
    return model
