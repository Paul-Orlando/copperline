"""Orders & alerts in the browser: place and cancel a limit order, an alert toast, the news
strip of simulated headlines, and the view on the phone's Portfolio tab."""

import re

import pytest
from playwright.sync_api import expect

from app import orders
from app.db import connect
from app.main import app
from app.settings import get_settings
from eval.fixture import EVAL_PRICES
from tests.browser.conftest import open_orders_page, open_ticket, select_ticker

pytestmark = pytest.mark.browser


def run_order_check(market, prices: dict) -> None:
    """Move prices and run the check the simulator runs on every tick."""
    market.freeze(prices)
    conn = connect(app.dependency_overrides[get_settings]().db_path)
    try:
        orders.process(conn, market)
    finally:
        conn.close()


def test_place_and_cancel_a_limit_order(visitor):
    page = visitor.open()
    select_ticker(page, "AMZN")
    open_ticket(page)
    page.get_by_label("Order type").select_option("limit")
    expect(page.get_by_role("textbox", name="Limit price")).to_be_visible()
    expect(page.get_by_role("textbox", name="Stop price")).to_be_hidden()
    expect(page.locator("#ticket-type-help")).to_contain_text(
        "waits until the price reaches your limit"
    )
    page.get_by_role("textbox", name="Shares", exact=True).fill("2")

    # Plain validation: no limit price yet, then one on the wrong side of the price.
    page.get_by_role("button", name="Buy AMZN").click()
    expect(page.locator("#ticket-message")).to_have_text("Enter a limit price.")
    expect(page.get_by_role("textbox", name="Limit price")).to_be_focused()
    page.get_by_role("textbox", name="Limit price").fill("190")
    expect(page.locator("#ticket-message")).to_contain_text(
        "A buy limit must be below the current price ($185.00)"
    )

    page.get_by_role("textbox", name="Limit price").fill("180")
    expect(page.locator("#ticket-estimate")).to_contain_text("$360.00 for 2 shares")
    page.get_by_role("button", name="Buy AMZN").click()
    expect(page.locator("#ticket-message")).to_contain_text(
        "Limit order placed: buy 2 AMZN at $180.00 or lower."
    )
    expect(page.locator("#ticket-cash")).to_have_text("$10,000.00")  # nothing filled

    nav = page.get_by_role("navigation", name="Main")
    expect(nav.get_by_role("link", name=re.compile("Orders"))).to_contain_text("(1)")
    open_orders_page(page)
    row = page.locator("#open-orders-body tr")
    expect(row).to_have_count(1)
    expect(row).to_contain_text("Buy AMZN")
    expect(row).to_contain_text("Limit")
    expect(row).to_contain_text("$180.00")

    page.get_by_role("button", name="Cancel order: buy 2 AMZN at $180.00 or lower").click()
    expect(page.locator("#announcer")).to_have_text("Cancelled: buy 2 AMZN at $180.00 or lower.")
    expect(page.locator("#open-orders-empty")).to_be_visible()
    history = page.locator("#history-body")
    expect(history).to_contain_text("Buy AMZN (limit)")
    expect(history).to_contain_text("Cancelled")
    assert visitor.errors == []


def test_alert_toast(visitor, market):
    page = visitor.open()
    open_orders_page(page)
    page.get_by_role("combobox", name="Ticker", exact=True).fill("TSLA")
    page.get_by_label("When the price is").select_option("above")
    page.get_by_role("textbox", name="Price", exact=True).fill("260")
    page.get_by_role("button", name="Add alert").click()
    expect(page.locator("#alert-message")).to_have_text(
        "Alert set: TSLA above $260.00. It triggers once."
    )
    expect(page.locator("#alerts-list")).to_contain_text("TSLA above $260.00: waiting")

    try:
        run_order_check(market, {"TSLA": 261})
        toast = page.locator(".toast").last
        message = "Price alert: TSLA is above $260.00 ($261.00 now, simulated)."
        expect(toast).to_contain_text(message, timeout=10_000)
        expect(page.locator("#announcer")).to_have_text(message)
        expect(page.locator("#alerts-list")).to_contain_text("triggered at $261.00")
        toast.get_by_role("button", name="Dismiss").click()
        expect(page.locator(".toast")).to_have_count(0)
        # It triggers once: another check sends nothing new.
        run_order_check(market, {"TSLA": 262})
        page.wait_for_timeout(1500)
        expect(page.locator(".toast")).to_have_count(0)
    finally:
        market.freeze(EVAL_PRICES)
    assert visitor.errors == []


def test_news_strip_shows_simulated_headlines(visitor, market):
    page = visitor.open()
    expect(page.locator("#news-heading")).to_contain_text("simulated headlines, not real news")
    try:
        market.apply_event("JPM", -3.0, "Simulated selling pulls JPM down 3%")
        item = page.locator("#news-list .news-item").first
        expect(item).to_contain_text("Simulated headline", timeout=10_000)
        expect(item).to_contain_text("Simulated selling pulls JPM down 3%")
        expect(item).to_contain_text("3.00%")
        item.get_by_role("button", name="Show JPM").click()
        expect(page.locator("#ticker-symbol")).to_have_text("JPM")
        expect(page.locator("#chart")).to_have_attribute(
            "aria-label", re.compile(r"with 1 simulated headline marked")
        )
    finally:
        market.freeze(EVAL_PRICES)
    assert visitor.errors == []


def test_orders_and_alerts_on_the_phone(phone_visitor):
    page = phone_visitor.open()
    page.locator('.tabbar button[data-view="portfolio"]').click()
    expect(page.get_by_role("heading", name="Orders & alerts")).to_be_visible()
    expect(page.get_by_role("heading", name="Open orders")).to_be_visible()
    expect(page.get_by_role("heading", name="Price alerts")).to_be_visible()
    expect(page.get_by_role("heading", name="Order history")).to_be_visible()
    box = page.locator("#alert-form").bounding_box()
    assert box and box["width"] <= 390
    assert phone_visitor.errors == []


def test_headlines_never_widen_the_phone_page(phone_visitor, market):
    page = phone_visitor.open()
    try:
        market.apply_event("NVDA", 3.4, "NVDA rises 3.4% in simulated trading on heavy buying")
        market.apply_event("JPM", -2.6, "JPM slips 2.6% as simulated sellers step in")
        page.locator('.tabbar button[data-view="trade"]').click()
        newest = page.locator("#news-list .news-item").first
        expect(newest).to_contain_text(
            "JPM slips 2.6% as simulated sellers step in", timeout=10_000
        )
        assert page.evaluate("document.documentElement.scrollWidth") <= 390
        expect(page.locator('.tabbar button[data-view="copper"]')).to_be_in_viewport()
        page.locator('.tabbar button[data-view="copper"]').click()
        expect(page.get_by_role("heading", name="Copper AI assistant")).to_be_visible()
    finally:
        market.freeze(EVAL_PRICES)
