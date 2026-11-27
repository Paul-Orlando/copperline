"""Save desktop and phone screenshots of the trade screen to docs/screenshots/.

    uv run python -m scripts.screenshots

Runs the app on a local port with a throwaway database and a seeded (simulated) market, buys a
few positions as a guest visitor, places a limit order and an alert, injects two simulated
market events, then captures each screen. Copper talks to the tests' scripted
fake model (tests/fakes.py), so nothing calls the real AI and the replies are the same every time.
"""

import socket
import tempfile
import threading
import time
from pathlib import Path

import uvicorn
from playwright.sync_api import Page, expect, sync_playwright

from app.copper_api import copper_client
from app.main import app
from app.market import Market, get_market
from app.settings import Settings, get_settings
from tests.fakes import FakeModel, ai_settings, scripted_respond

OUT = Path(__file__).resolve().parent.parent / "docs" / "screenshots"
DESKTOP = {"width": 1440, "height": 900}
PHONE = {"width": 390, "height": 844}
BUYS = (("NVDA", "2"), ("AAPL", "8"), ("JPM", "6"))


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def serve(db_path: str) -> tuple[uvicorn.Server, threading.Thread, str]:
    settings = Settings(
        _env_file=None, db_path=db_path, session_secret="screenshots", openrouter_api_key=""
    )
    market = Market(seed=5)
    market.freeze()  # still prices, so every screenshot shows the same figures
    market.apply_event("NVDA", 3.4, "NVDA rises 3.4% in simulated trading on heavy buying")
    market.apply_event("JPM", -2.6, "JPM slips 2.6% as simulated sellers step in")
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_market] = lambda: market
    fake = FakeModel(respond=scripted_respond).client(ai_settings())
    app.dependency_overrides[copper_client] = lambda: fake
    port = _free_port()
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", lifespan="off")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.05)
    return server, thread, f"http://127.0.0.1:{port}"


def place_limit_and_alert(page: Page) -> None:
    page.locator('#watchlist .watch-row[data-ticker="AMZN"] .watch-select').click()
    page.get_by_label("Order type").select_option("limit")
    page.get_by_role("textbox", name="Shares", exact=True).fill("3")
    page.get_by_role("textbox", name="Limit price").fill("170")
    page.get_by_role("button", name="Buy AMZN").click()
    expect(page.locator("#ticket-message")).to_contain_text("Limit order placed")
    page.get_by_label("Order type").select_option("market")
    page.get_by_role("tab", name="Orders & alerts").click()
    page.get_by_role("combobox", name="Ticker", exact=True).fill("TSLA")
    page.get_by_role("textbox", name="Price", exact=True).fill("275")
    page.get_by_role("button", name="Add alert").click()
    expect(page.locator("#alerts-list")).to_contain_text("TSLA")


def open_page(page: Page) -> None:
    page.goto("/")
    page.get_by_role("button", name="I understand").click()
    expect(page.locator("#watchlist .watch-row").first).to_be_visible()


def buy_positions(page: Page) -> None:
    for ticker, qty in BUYS:
        page.locator(f'#watchlist .watch-row[data-ticker="{ticker}"] .watch-select').click()
        page.get_by_role("textbox", name="Shares", exact=True).fill(qty)
        page.get_by_role("button", name=f"Buy {ticker}").click()
        expect(page.locator("#ticket-message")).to_contain_text("Bought")


def ask_copper(page: Page, message: str) -> None:
    box = page.get_by_role("textbox", name="Message Copper")
    box.fill(message)
    box.press("Enter")
    expect(page.locator("#copper-log .msg-copper").last).to_be_visible()


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        server, thread, base_url = serve(str(Path(tmp) / "shots.db"))
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch()
                desktop = browser.new_context(viewport=DESKTOP, base_url=base_url)
                page = desktop.new_page()
                open_page(page)
                buy_positions(page)
                place_limit_and_alert(page)
                ask_copper(page, "How am I doing?")
                ask_copper(page, "Buy $500 of MSFT")
                page.locator('#watchlist .watch-row[data-ticker="NVDA"] .watch-select').click()
                page.wait_for_timeout(500)
                page.screenshot(path=OUT / "desktop.png")
                print(f"Wrote {OUT / 'desktop.png'}")
                page.get_by_role("tab", name="Orders & alerts").click()
                page.wait_for_timeout(300)
                page.screenshot(path=OUT / "desktop-orders.png")
                print(f"Wrote {OUT / 'desktop-orders.png'}")

                # The phone shares the desktop visitor's cookie, so it shows the same portfolio.
                phone = browser.new_context(
                    viewport=PHONE,
                    base_url=base_url,
                    storage_state=desktop.storage_state(),
                    is_mobile=True,
                    has_touch=True,
                )
                page = phone.new_page()
                page.goto("/")
                expect(page.locator("#watchlist .watch-row").first).to_be_visible()
                page.wait_for_timeout(300)
                for view in ("markets", "portfolio", "trade", "copper"):
                    page.locator(f'.tabbar button[data-view="{view}"]').click()
                    page.wait_for_timeout(300)
                    path = OUT / f"phone-{view}.png"
                    page.screenshot(path=path)
                    print(f"Wrote {path}")
                page.locator('.tabbar button[data-view="portfolio"]').click()
                page.get_by_role("tab", name="Orders & alerts").click()
                page.wait_for_timeout(300)
                page.screenshot(path=OUT / "phone-orders.png", full_page=True)
                print(f"Wrote {OUT / 'phone-orders.png'}")
                browser.close()
        finally:
            server.should_exit = True
            thread.join(5)
            app.dependency_overrides.clear()


if __name__ == "__main__":
    main()
