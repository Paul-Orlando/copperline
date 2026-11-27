def tickers(res) -> list[str]:
    return [w["ticker"] for w in res.json()["watchlist"]]


def test_watchlist_has_sim_prices(client):
    body = client.get("/api/watchlist").json()
    assert body["simulated"] is True and body["label"] == "SIM"
    aapl = next(w for w in body["watchlist"] if w["ticker"] == "AAPL")
    assert aapl["price"] == 190.0


def test_add_ticker(client):
    res = client.post("/api/watchlist", json={"ticker": "pypl"})
    assert res.status_code == 201
    assert "PYPL" in tickers(res)
    assert res.json()["message"] == "PYPL was added to your watchlist."


def test_add_existing_ticker_makes_no_duplicate(client):
    res = client.post("/api/watchlist", json={"ticker": "AAPL"})
    assert res.status_code == 200
    assert tickers(res).count("AAPL") == 1
    assert res.json()["message"] == "AAPL is already on your watchlist."


def test_remove_ticker(client):
    res = client.delete("/api/watchlist/NFLX")
    assert res.status_code == 200
    assert "NFLX" not in tickers(res)


def test_remove_ticker_not_on_list(client):
    res = client.delete("/api/watchlist/DIS")
    assert res.status_code == 404
    assert res.json()["error"] == "DIS isn't on your watchlist."


def test_unknown_ticker_refused(client):
    for res in (
        client.post("/api/watchlist", json={"ticker": "ZZZZZ"}),
        client.delete("/api/watchlist/ZZZZZ"),
    ):
        assert res.status_code == 400
        assert res.json()["error"].startswith("ZZZZZ isn't available")
    assert "ZZZZZ" not in tickers(client.get("/api/watchlist"))


def test_add_two(client):
    client.post("/api/watchlist", json={"ticker": "DIS"})
    res = client.post("/api/watchlist", json={"ticker": "F"})
    assert {"DIS", "F"} <= set(tickers(res))
