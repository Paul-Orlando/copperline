DEMO_NOTICE = (
    "Demo only: simulated prices, virtual money, not investment advice.",
    "Copperline Markets, Inc. is fictional.",
)


def test_home_page_served_with_demo_notice(client):
    res = client.get("/")
    assert res.status_code == 200
    assert "text/html" in res.headers["content-type"]
    text = " ".join(res.text.split())  # collapse line breaks
    assert "Copperline" in text
    assert "in development" in text
    for part in DEMO_NOTICE:
        assert part in text


def test_static_assets_served(client):
    assert client.get("/styles.css").status_code == 200
    assert client.get("/app.js").status_code == 200
