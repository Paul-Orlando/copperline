"""The Analytics screen in the browser: figures, ranges, allocation, P&L, trade history with
sources, filters and CSV export, empty states, the phone view, and axe in both themes."""

import re

import pytest
from playwright.sync_api import expect

from tests.browser.conftest import DESKTOP, PHONE, Visitor, axe_violations, open_ticket

pytestmark = pytest.mark.browser


def trade(page, ticker: str, quantity: str, side: str = "buy") -> None:
    page.goto("/#trade")
    page.locator(f'#watchlist .watch-row[data-ticker="{ticker}"] .watch-select').click()
    open_ticket(page)
    page.locator(f'label[for="side-{side}"]').click()
    page.get_by_role("textbox", name="Shares", exact=True).fill(quantity)
    page.get_by_role("button", name=f"{'Buy' if side == 'buy' else 'Sell'} {ticker}").click()
    expect(page.locator("#ticket-message")).to_contain_text("Bought" if side == "buy" else "Sold")


def copper_buy(page, message: str) -> None:
    page.get_by_role("tab", name=re.compile("Copper")).click()
    box = page.get_by_role("textbox", name="Message Copper")
    box.fill(message)
    box.press("Enter")
    card = page.locator("#copper-log .order-card").last
    card.get_by_role("button", name=re.compile("^Approve")).click()
    expect(page.locator("#copper-log .order-card").last).to_contain_text("Approved")


def open_analytics(page) -> None:
    page.get_by_role("navigation", name="Main").get_by_role("link", name="Analytics").click()
    expect(page.locator("#trades-table")).to_be_attached()


def test_a_new_visitor_sees_teaching_empty_states(visitor):
    page = visitor.open()
    open_analytics(page)
    expect(page.locator("#trades-empty")).to_be_visible()
    expect(page.locator("#pnl-empty")).to_be_visible()
    expect(page.locator("#perf-summary")).to_contain_text(
        "stays at $10,000.00 until your first trade"
    )
    expect(page.locator("#stats-figures")).to_contain_text("No closed trades yet")
    expect(page.locator("#ai-rule")).to_contain_text("No cards yet")
    expect(page.locator("#alloc-concentration")).to_contain_text("You hold only cash")
    expect(page.locator("#alloc-table tbody tr")).to_have_count(1)  # cash, 100.00%
    expect(page.locator("#alloc-table")).to_contain_text("100.00%")
    assert visitor.errors == []


def test_analytics_with_trades(visitor):
    page = visitor.open()
    trade(page, "AAPL", "4")
    trade(page, "AAPL", "1", side="sell")
    copper_buy(page, "Buy 1 MSFT")
    open_analytics(page)

    perf = page.locator("#perf-figures")
    expect(perf).to_contain_text("Total value")
    expect(page.locator("#perf-bench-label")).to_have_text("Benchmark: VOO, simulated")
    expect(page.locator("#perf-chart canvas").first).to_be_attached()
    page.get_by_role("button", name="All", exact=True).click()
    expect(page.get_by_role("button", name="All", exact=True)).to_have_attribute(
        "aria-pressed", "true"
    )
    expect(page.locator("#perf-summary")).to_contain_text("since you started")
    page.get_by_text("Show the data").click()
    expect(page.locator("#perf-table tbody tr").first).to_be_visible()

    # Allocation: by holding, then by sector, with the concentration rule in words.
    alloc = page.locator("#alloc-table")
    expect(alloc).to_contain_text("AAPL")
    expect(alloc).to_contain_text("Cash")
    page.get_by_role("button", name="By sector").click()
    expect(alloc.locator("thead th").first).to_have_text("Sector")
    expect(alloc).to_contain_text("Technology")
    expect(page.locator("#alloc-concentration")).to_contain_text(
        "Low under 25%, Moderate from 25% to 40%"
    )

    expect(page.locator("#pnl-table")).to_contain_text("AAPL")
    expect(page.locator("#stats-figures")).to_contain_text("(0 of 1)")  # sold at the buy price

    rows = page.locator("#trades-table tbody tr")
    expect(rows).to_have_count(3)
    expect(page.locator("#trades-table")).to_contain_text("Copper (approved)")
    expect(page.locator("#trades-table")).to_contain_text("You")
    ai = page.locator("#ai-table")
    expect(ai.get_by_role("row", name=re.compile("^Trades"))).to_contain_text("2")
    expect(page.locator("#ai-cards")).to_contain_text("Approved by you")

    page.get_by_label("Source").select_option("copper")
    expect(rows).to_have_count(1)
    expect(page.locator("#trades-count")).to_have_text("Showing 1 of 3 fills.")
    expect(page.locator("#trades-csv")).to_have_attribute(
        "href", "/api/analytics/trades.csv?source=copper"
    )
    with page.expect_download() as download:
        page.get_by_role("link", name="Export CSV").click()
    path = download.value.path()
    text = open(path, encoding="utf-8").read()
    assert text.splitlines()[0].startswith("time_utc,ticker,side,shares")
    assert len(text.strip().splitlines()) == 2 and "MSFT" in text
    assert download.value.suggested_filename == "copperline-trades.csv"
    assert visitor.errors == []


def test_analytics_on_the_phone(phone_visitor):
    page = phone_visitor.open()
    tabbar = page.get_by_role("navigation", name="Sections")
    tabbar.get_by_role("button", name="More").click()
    page.locator("#more").get_by_role("link", name=re.compile("Analytics")).click()
    expect(page.get_by_role("heading", name="Performance", exact=True)).to_be_visible()
    expect(page.get_by_role("heading", name="Trade history")).to_be_attached()
    assert page.evaluate("document.documentElement.scrollWidth") <= PHONE["width"]
    assert phone_visitor.errors == []


@pytest.mark.parametrize("theme", ("dark", "light"))
def test_analytics_has_no_axe_violations(browser, base_url, theme):
    v = Visitor(browser, base_url, DESKTOP, color_scheme=theme)
    found = {}
    try:
        page = v.open()
        page.goto("/#analytics")
        expect(page.locator("#trades-empty")).to_be_visible()
        found["empty"] = axe_violations(page)
        trade(page, "NVDA", "2")
        trade(page, "NVDA", "1", side="sell")
        copper_buy(page, "Buy 2 AAPL")
        open_analytics(page)
        expect(page.locator("#trades-table tbody tr")).to_have_count(3)
        found["with trades"] = axe_violations(page)
        page.get_by_role("button", name="By sector").click()
        page.get_by_role("button", name="6H").click()
        page.get_by_text("Show the data").click()
        page.get_by_label("Side").select_option("sell")
        found["by sector, data shown, filtered"] = axe_violations(page)
    finally:
        v.close()
    problems = [f"[{state}] {line}" for state, lines in found.items() for line in lines]
    assert not problems, "\n".join(problems)

    phone = Visitor(browser, base_url, PHONE, color_scheme=theme, is_mobile=True, has_touch=True)
    try:
        page = phone.open()
        page.goto("/#analytics")
        expect(page.get_by_role("heading", name="Performance", exact=True)).to_be_visible()
        lines = axe_violations(page)
    finally:
        phone.close()
    assert not lines, "\n".join(lines)
