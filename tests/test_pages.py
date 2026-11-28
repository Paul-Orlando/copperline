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


def test_identity_navigation_and_footer(client):
    html = " ".join(client.get("/").text.split())
    assert 'class="logo-mark"' in html and '<span class="wordmark">Copperline</span>' in html
    assert '<nav class="main-nav" aria-label="Main">' in html
    for link in ("Trade", "Orders &amp; alerts", "Analytics", "Help &amp; support"):
        assert f">{link}" in html, link
    assert "Coming soon" not in html  # every screen is built (phase 9)
    for part in ("Copperline Support", "Support cases", "Request a callback", "System status"):
        assert part in html, part
    for part in (
        "Copperline Markets, Inc.</strong> (fictional)",
        "1400 Larkspur Avenue, Suite 610, Charlotte, NC 28202",
        'Main line <a href="tel:+17045550140">(704) 555-0140</a>',
        'Client support <a href="tel:+17045550188">(704) 555-0188</a>, Mon–Fri 8 am–8 pm ET, '
        "Sat 9 am–1 pm ET",
        "support@copperline.example",
        "Simulated trading · not investment advice",
    ):
        assert part in html, part
    assert '<a class="skip-link" href="#main">Skip to main content</a>' in html
    assert "fonts.googleapis" not in html and "fonts.gstatic" not in html  # no font host


def test_icons_and_manifest_served(client):
    assert client.get("/favicon.svg").headers["content-type"].startswith("image/svg+xml")
    for name in ("icon-32.png", "apple-touch-icon.png", "icon-192.png", "icon-512.png"):
        res = client.get(f"/icons/{name}")
        assert res.status_code == 200 and res.headers["content-type"] == "image/png", name
    manifest = client.get("/manifest.webmanifest")
    assert manifest.headers["content-type"].startswith("application/manifest+json")
    assert manifest.json()["name"] == "Copperline (demo)"
    assert client.get("/js/theme-init.js").status_code == 200
