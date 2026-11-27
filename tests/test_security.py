import pytest


@pytest.mark.parametrize("path", ["/", "/api/health"])
def test_security_headers_present(client, path):
    headers = client.get(path).headers
    assert headers["X-Content-Type-Options"] == "nosniff"
    assert headers["X-Frame-Options"] == "DENY"
    assert headers["Referrer-Policy"] == "strict-origin-when-cross-origin"

    csp = headers["Content-Security-Policy"]
    assert "default-src 'self'" in csp
    assert "frame-ancestors 'none'" in csp
    assert "object-src 'none'" in csp
    assert "'unsafe-inline'" not in csp
    assert "'unsafe-eval'" not in csp


PINNED_CHART_SCRIPT = (
    "https://cdn.jsdelivr.net/npm/lightweight-charts@5.3.0/dist/"
    "lightweight-charts.standalone.production.js"
)


def test_csp_scripts_only_self_and_pinned_cdn(client):
    # Narrowed in phase 4 from the whole CDN to the one pinned chart file.
    csp = client.get("/").headers["Content-Security-Policy"]
    script_src = next(d for d in csp.split(";") if d.strip().startswith("script-src"))
    sources = script_src.split()[1:]
    assert sources == ["'self'", PINNED_CHART_SCRIPT]


def test_page_loads_the_pinned_script_with_integrity(client):
    html = client.get("/").text
    assert f'src="{PINNED_CHART_SCRIPT}"' in html
    assert 'integrity="sha384-' in html and 'crossorigin="anonymous"' in html
    for line in html.splitlines():
        if "<script" in line and "src=" in line and "http" in line:
            assert PINNED_CHART_SCRIPT in line, line


def test_no_inline_scripts_or_styles(client):
    html = client.get("/").text.lower()
    assert "<style" not in html
    assert " style=" not in html
    assert " onclick=" not in html and " onload=" not in html
    import re

    for tag in re.findall(r"<script[^>]*>", html):
        assert "src=" in tag, tag
