"""Render the PNG app icons from the logo mark in static/favicon.svg.

uv run python -m scripts.icons
"""

from pathlib import Path

from playwright.sync_api import sync_playwright

STATIC = Path(__file__).resolve().parent.parent / "static"
OUT = STATIC / "icons"
SIZES = {"icon-32.png": 32, "apple-touch-icon.png": 180, "icon-192.png": 192, "icon-512.png": 512}


def page_html(svg: str, size: int, maskable: bool) -> str:
    # A maskable icon keeps the mark inside the central safe zone on a full-bleed background.
    """A page that draws the logo at `size` (maskable icons keep a safe margin)."""
    inner = int(size * (0.62 if maskable else 1))
    background = "#111315" if maskable else "transparent"
    return (
        f"<html><body style='margin:0;width:{size}px;height:{size}px;display:grid;"
        f"place-items:center;background:{background}'>"
        f"<div style='width:{inner}px;height:{inner}px'>{svg}</div></body></html>"
    )


def main() -> None:
    """Render every PNG icon from static/favicon.svg."""
    OUT.mkdir(exist_ok=True)
    svg = (STATIC / "favicon.svg").read_text(encoding="utf-8")
    svg = svg.replace("<svg ", "<svg width='100%' height='100%' ", 1)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        jobs = [(name, size, False) for name, size in SIZES.items()]
        jobs.append(("icon-maskable-512.png", 512, True))
        for name, size, maskable in jobs:
            page = browser.new_page(viewport={"width": size, "height": size})
            page.set_content(page_html(svg, size, maskable))
            page.screenshot(path=OUT / name, omit_background=not maskable)
            page.close()
            print(f"Wrote {OUT / name}")
        browser.close()


if __name__ == "__main__":
    main()
