import logging

from app.main import app
from app.market import get_market


class BrokenMarket:
    def snapshot(self):
        raise RuntimeError("internal detail: db password hunter2")


def test_unexpected_error_is_logged_not_sent(make_client, caplog):
    client = make_client(raise_server_exceptions=False)
    app.dependency_overrides[get_market] = lambda: BrokenMarket()
    with caplog.at_level(logging.ERROR, logger="copperline"):
        res = client.get("/api/prices")
    assert res.status_code == 500
    assert res.json() == {
        "error": "Something went wrong on our side. Nothing was changed. Please try again."
    }
    assert "hunter2" not in res.text and "Traceback" not in res.text
    assert "hunter2" in caplog.text


def test_unknown_api_route_is_json(client):
    res = client.get("/api/nope")
    assert res.status_code == 404
    assert "error" in res.json()
