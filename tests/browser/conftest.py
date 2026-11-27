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
        _env_file=None, db_path=str(db), session_secret="browser-tests", openrouter_api_key=""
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

    def __init__(self, browser: Browser, base_url: str, viewport: dict):
        self.context = browser.new_context(viewport=viewport, base_url=base_url)
        self.page: Page = self.context.new_page()
        self.errors: list[str] = []
        self.page.on("console", lambda m: self.errors.append(m.text) if m.type == "error" else None)
        self.page.on("pageerror", lambda e: self.errors.append(str(e)))

    def open(self, acknowledge: bool = True) -> Page:
        self.page.goto("/")
        if acknowledge:
            dialog = self.page.get_by_role("dialog", name="Before you start")
            expect(dialog).to_be_visible()
            dialog.get_by_role("button", name="I understand").click()
            expect(dialog).to_be_hidden()
        expect(self.page.locator("#watchlist .watch-row").first).to_be_visible()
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
