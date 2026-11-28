"""Playwright fixtures: the real app served on a local port with frozen prices.

Each test gets a fresh browser context, so a new guest visitor with $10,000.
"""

import re
import socket
import threading
import time

import pytest
import uvicorn
from playwright.sync_api import Browser, Page, expect, sync_playwright

from app.copper_api import copper_client
from app.main import app
from app.market import Market, get_market
from app.settings import Settings, get_settings
from eval.fixture import EVAL_PRICES
from tests.fakes import FakeModel, ai_settings, scripted_respond

DESKTOP = {"width": 1440, "height": 900}
PHONE = {"width": 390, "height": 844}


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="session")
def market() -> Market:
    m = Market(seed=21)
    m.freeze(EVAL_PRICES)
    return m


@pytest.fixture(scope="session")
def base_url(tmp_path_factory, market) -> str:
    db = tmp_path_factory.mktemp("browser") / "browser.db"
    settings = Settings(
        _env_file=None,
        db_path=str(db),
        session_secret="browser-tests",
        openrouter_api_key="",
        support_reply_seconds=0,  # the simulated team reply is due straight away in tests
        # Every browser visitor comes from 127.0.0.1, so the per-address backstop (30 AI
        # messages an hour in production) would count the whole suite as one network. It has
        # its own tests in tests/test_limits.py; the per-visitor limits stay at their defaults.
        ai_messages_per_address_per_hour=1000,
    )
    # Copper talks to a fake model: browser tests never call the real AI.
    model = FakeModel(respond=scripted_respond)
    client = model.client(ai_settings())
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_market] = lambda: market
    app.dependency_overrides[copper_client] = lambda: client
    port = _free_port()
    config = uvicorn.Config(
        app,
        host="127.0.0.1",
        port=port,
        log_level="warning",
        lifespan="off",
        timeout_graceful_shutdown=1,
    )
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + 15
    while not server.started:
        if time.time() > deadline:
            raise RuntimeError("Test server didn't start")
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(5)
    app.dependency_overrides.clear()


@pytest.fixture(scope="session")
def browser():
    with sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


class Visitor:
    """One visitor's page, with console errors and CSP violations collected."""

    def __init__(
        self, browser: Browser, base_url: str, viewport: dict, color_scheme: str = "dark", **extra
    ):
        self.context = browser.new_context(
            viewport=viewport, base_url=base_url, color_scheme=color_scheme, **extra
        )
        self.page: Page = self.context.new_page()
        self.errors: list[str] = []
        self.page.on("console", lambda m: self.errors.append(m.text) if m.type == "error" else None)
        self.page.on("pageerror", lambda e: self.errors.append(str(e)))

    def open(self, acknowledge: bool = True, tour: bool = False, path: str = "/") -> Page:
        self.page.goto(path)
        if acknowledge:
            dialog = self.page.get_by_role("dialog", name="Before you start")
            expect(dialog).to_be_visible()
            dialog.get_by_role("button", name="I understand").click()
            expect(dialog).to_be_hidden()
            tour_dialog = self.page.locator("#tour")
            expect(tour_dialog).to_be_visible()  # the first-visit tour follows the card
            if not tour:
                tour_dialog.get_by_role("button", name="Skip tour").click()
                expect(tour_dialog).to_be_hidden()
                expect(self.page.locator("#main")).to_be_focused()  # focus comes back
        expect(self.page.locator("#watchlist .watch-row").first).to_be_attached()
        return self.page

    def close(self):
        self.context.close()


@pytest.fixture
def visitor(browser, base_url):
    v = Visitor(browser, base_url, DESKTOP)
    yield v
    v.close()


@pytest.fixture
def phone_visitor(browser, base_url):
    v = Visitor(browser, base_url, PHONE)
    yield v
    v.close()


def select_ticker(page: Page, ticker: str) -> None:
    page.locator(f'#watchlist .watch-row[data-ticker="{ticker}"] .watch-select').click()
    expect(page.locator("#ticker-symbol")).to_have_text(ticker)


def money_text(value: str) -> re.Pattern:
    return re.compile(re.escape(value))


def open_ticket(page: Page) -> None:
    """On wider screens the order ticket shares the right column with Copper, behind a tab."""
    tab = page.get_by_role("tab", name="Order ticket")
    if tab.is_visible():
        tab.click()
    expect(page.locator("#ticket-submit")).to_be_visible()


def open_orders_page(page: Page) -> None:
    page.get_by_role("navigation", name="Main").get_by_role(
        "link", name=re.compile("Orders")
    ).click()
    expect(page.get_by_role("heading", name="Orders & alerts", level=2)).to_be_visible()


_AXE = None


def axe_violations(page: Page) -> list[str]:
    """Every axe-core violation on the page, of any severity, as readable lines."""
    global _AXE
    from axe_playwright_python.sync_playwright import Axe

    _AXE = _AXE or Axe()
    page.wait_for_timeout(250)  # let transitions settle
    results = _AXE.run(page).response
    lines = []
    for v in results["violations"]:
        targets = "; ".join(str(n["target"]) for n in v["nodes"][:4])
        lines.append(f"{v['id']} ({v['impact']}): {v['help']} -> {targets}")
    return lines
