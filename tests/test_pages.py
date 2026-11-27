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


def test_trade_screen_regions_and_labels(client):
    html = client.get("/").text
    for region in (
        'aria-labelledby="watch-heading"',
        'aria-labelledby="ticker-heading"',
        'aria-labelledby="portfolio-heading"',
        'aria-labelledby="ticket-heading"',
        'aria-labelledby="copper-heading"',
        'aria-label="Sections"',
    ):
        assert region in html
    # The Copper panel: conversation log, labelled input, auto-execute switch, details dialog.
    for part in (
        'role="log" aria-label="Conversation with Copper"',
        '<label for="copper-input" class="visually-hidden">Message Copper</label>',
        'role="switch" aria-checked="false"',
        "Auto-execute is off: every trade waits for your approval.",
        'aria-labelledby="details-heading"',
        "Why did Copper do that?",
    ):
        assert part in html, part
    assert "No positions yet. Pick a ticker and use the order ticket." in html
    assert "Before you start" in html
    assert 'aria-live="polite"' in html and 'role="alert"' in html


def test_every_input_has_a_label(client):
    import re

    html = client.get("/").text
    for input_id in re.findall(r'<input[^>]*\bid="([^"]+)"', html):
        assert f'for="{input_id}"' in html, input_id


def test_js_modules_served(client):
    for name in ("api", "chart", "dialogs", "format", "portfolio", "state", "ticket", "watchlist"):
        res = client.get(f"/js/{name}.js")
        assert res.status_code == 200, name
        assert "javascript" in res.headers["content-type"]
