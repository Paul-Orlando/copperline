"""Save desktop and phone screenshots of the trade screen to docs/screenshots/.

    uv run python -m scripts.screenshots

Takes desktop (1440 x 900) and phone (390 x 844) shots in night (dark) and day (light) mode.
Runs the app on a local port with a throwaway database and a seeded (simulated) market, buys a
few positions as a guest visitor, places a limit order and an alert, injects two simulated
market events, then captures each screen. Copper talks to the tests' scripted
fake model (tests/fakes.py), so nothing calls the real AI and the replies are the same every time.
"""

import re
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
MARKET: Market | None = None  # the screenshots' frozen market (set by serve)


def _free_port() -> int:
    """A free local port for the screenshot server."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def serve(db_path: str) -> tuple[uvicorn.Server, threading.Thread, str]:
    """Run the app on a local port with a throwaway database and a frozen market."""
    settings = Settings(
        _env_file=None,
        db_path=db_path,
        session_secret="screenshots",
        openrouter_api_key="",
        support_reply_seconds=0,  # the simulated case reply is ready for the shots
    )
    global MARKET
    market = MARKET = Market(seed=5)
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


def open_ticket(page: Page) -> None:
    """Show the order ticket tab."""
    page.get_by_role("tab", name="Order ticket").click()


def place_limit_and_alert(page: Page) -> None:
    """Place a limit order and set an alert, for Orders & alerts."""
    page.locator('#watchlist .watch-row[data-ticker="AMZN"] .watch-select').click()
    open_ticket(page)
    page.get_by_label("Order type").select_option("limit")
    page.get_by_role("textbox", name="Shares", exact=True).fill("3")
    page.get_by_role("textbox", name="Limit price").fill("170")
    page.get_by_role("button", name="Buy AMZN").click()
    expect(page.locator("#ticket-message")).to_contain_text("Limit order placed")
    page.get_by_label("Order type").select_option("market")
    page.goto("/#orders")
    page.get_by_role("combobox", name="Ticker", exact=True).fill("TSLA")
    page.get_by_role("textbox", name="Price", exact=True).fill("275")
    page.get_by_role("button", name="Add alert").click()
    expect(page.locator("#alerts-list")).to_contain_text("TSLA")
    page.goto("/#trade")


def open_page(page: Page) -> None:
    """Open the app as a new visitor, past the first-visit card and the tour."""
    page.goto("/")
    page.get_by_role("button", name="I understand").click()
    page.get_by_role("button", name="Skip tour").click()
    expect(page.locator("#watchlist .watch-row").first).to_be_visible()


def buy_positions(page: Page) -> None:
    """Buy the demo positions with the order ticket."""
    open_ticket(page)
    for ticker, qty in BUYS:
        page.locator(f'#watchlist .watch-row[data-ticker="{ticker}"] .watch-select').click()
        page.get_by_role("textbox", name="Shares", exact=True).fill(qty)
        page.get_by_role("button", name=f"Buy {ticker}").click()
        expect(page.locator("#ticket-message")).to_contain_text("Bought")


def sell_some_aapl_higher(page: Page) -> None:
    """A closed trade with a real (simulated) gain, so Analytics has a win rate and P&L."""
    MARKET.freeze({"AAPL": 196.4})
    page.locator('#watchlist .watch-row[data-ticker="AAPL"] .watch-select').click()
    open_ticket(page)
    page.locator('label[for="side-sell"]').click()
    page.get_by_role("textbox", name="Shares", exact=True).fill("3")
    page.get_by_role("button", name="Sell AAPL").click()
    expect(page.locator("#ticket-message")).to_contain_text("Sold")
    page.locator('label[for="side-buy"]').click()


def use_help(page: Page) -> None:
    """A support chat handoff, a case (answered by the simulated team) and a callback."""
    page.goto("/#help")
    expect(page.locator("#team-list .team-card")).to_have_count(4)
    page.get_by_role("button", name="I want to talk to a person").click()
    expect(page.locator("#support-log .support-action")).to_be_visible()
    page.get_by_label("Topic").first.select_option("Accessibility")
    page.get_by_role("textbox", name="What's happening?").fill(
        "The chart labels are small when I zoom in"
    )
    page.get_by_role("button", name="Open a case").click()
    expect(page.locator("#cases-list .case-item")).to_have_count(1)
    form = page.locator("#callback-form")
    form.get_by_role("textbox", name="Name").fill("Sam")
    form.get_by_role("textbox", name="Preferred time").fill("Weekdays after 5 pm ET")
    form.get_by_role("button", name="Request a callback").click()
    expect(page.locator("#callbacks-list .case-item")).to_have_count(1)
    page.goto("/#trade")


def approve_last_card(page: Page) -> None:
    """Approve Copper's latest card."""
    card = page.locator("#copper-log .order-card").last
    card.get_by_role("button", name=re.compile("^Approve")).click()
    expect(page.locator("#copper-log .order-card").last).to_contain_text("Approved")


def ask_copper(page: Page, message: str) -> None:
    """Send Copper a message and wait for the reply."""
    page.get_by_role("tab", name="Copper").click()
    box = page.get_by_role("textbox", name="Message Copper")
    box.fill(message)
    box.press("Enter")
    expect(page.locator("#copper-log .msg-copper").last).to_be_visible()


def shoot(page: Page, name: str, full_page: bool = False) -> None:
    """Save one screenshot (pointer moved away, motion settled)."""
    page.mouse.move(0, 0)  # no chart crosshair under a resting pointer
    page.wait_for_timeout(400)
    page.screenshot(path=OUT / name, full_page=full_page)
    print(f"Wrote {OUT / name}")


def main() -> None:
    """Take every screenshot: desktop and phone, night and day."""
    OUT.mkdir(parents=True, exist_ok=True)
    for old in OUT.glob("*.png"):
        old.unlink()
    with tempfile.TemporaryDirectory() as tmp:
        server, thread, base_url = serve(str(Path(tmp) / "shots.db"))
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch()
                desktop = browser.new_context(viewport=DESKTOP, base_url=base_url)
                page = desktop.new_page()
                open_page(page)
                buy_positions(page)
                sell_some_aapl_higher(page)
                place_limit_and_alert(page)
                ask_copper(page, "Buy 2 JPM")
                approve_last_card(page)
                ask_copper(page, "How am I doing?")
                ask_copper(page, "Buy $500 of MSFT")
                use_help(page)
                page.locator('#watchlist .watch-row[data-ticker="NVDA"] .watch-select').click()
                state = desktop.storage_state()

                # Each theme is a fresh browser that only shares the visitor's cookie, so the
                # first visit follows the system setting (the colour scheme here).
                for theme in ("dark", "light"):
                    ctx = browser.new_context(
                        viewport=DESKTOP,
                        base_url=base_url,
                        color_scheme=theme,
                        storage_state={"cookies": state["cookies"], "origins": []},
                    )
                    page = ctx.new_page()
                    page.goto("/")
                    page.locator('#watchlist .watch-row[data-ticker="NVDA"] .watch-select').click()
                    shoot(page, f"desktop-{theme}.png")
                    page.goto("/#orders")
                    shoot(page, f"desktop-orders-{theme}.png")
                    page.goto("/#analytics")
                    expect(page.locator("#trades-table tbody tr").first).to_be_visible()
                    shoot(page, f"desktop-analytics-{theme}.png", full_page=True)
                    page.goto("/#help")
                    expect(page.locator("#cases-list .case-label")).to_have_count(1)
                    expect(page.locator("#status-list .status-item")).to_have_count(3)
                    shoot(page, f"desktop-help-{theme}.png", full_page=True)
                    page.goto("/#trade")
                    page.get_by_role("button", name="Tour").click()
                    shoot(page, f"desktop-tour-{theme}.png")
                    page.get_by_role("button", name="Skip tour").click()
                    ctx.close()

                    phone = browser.new_context(
                        viewport=PHONE,
                        base_url=base_url,
                        color_scheme=theme,
                        storage_state={"cookies": state["cookies"], "origins": []},
                        is_mobile=True,
                        has_touch=True,
                    )
                    page = phone.new_page()
                    page.goto("/")
                    expect(page.locator("#watchlist .watch-row").first).to_be_visible()
                    for view in ("markets", "trade", "portfolio", "copper", "more"):
                        page.locator(f'.tabbar button[data-view="{view}"]').click()
                        shoot(page, f"phone-{view}-{theme}.png")
                    page.goto("/#analytics")
                    expect(page.locator("#trades-table tbody tr").first).to_be_attached()
                    # A screen-sized shot: a full-page capture would draw the fixed bottom tabs
                    # in the middle of the image.
                    shoot(page, f"phone-analytics-{theme}.png")
                    page.goto("/#help")
                    expect(page.locator("#team-list .team-card")).to_have_count(4)
                    shoot(page, f"phone-help-{theme}.png")
                    phone.close()
                browser.close()
        finally:
            server.should_exit = True
            thread.join(5)
            app.dependency_overrides.clear()


if __name__ == "__main__":
    main()
