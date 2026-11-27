import re

import pytest
from playwright.sync_api import expect

from tests.browser.conftest import open_orders_page, open_ticket, select_ticker

pytestmark = pytest.mark.browser

NOTICE = "Demo only: simulated prices, virtual money, not investment advice"


def fill_ticket(page, quantity: str, side: str = "buy", mode: str = "shares"):
    open_ticket(page)
    page.locator(f'label[for="side-{side}"]').click()
    page.locator(f'label[for="mode-{mode}"]').click()
    label = "Shares" if mode == "shares" else "Dollar amount"
    page.get_by_role("textbox", name=label, exact=True).fill(quantity)


def test_page_loads_with_notice_and_first_visit_card(visitor):
    page = visitor.page
    page.goto("/")
    expect(page.get_by_role("note")).to_contain_text(NOTICE)
    dialog = page.get_by_role("dialog", name="Before you start")
    expect(dialog).to_be_visible()
    expect(dialog).to_contain_text("simulated")
    page.keyboard.press("Escape")  # can't be skipped
    expect(dialog).to_be_visible()
    dialog.get_by_role("button", name="I understand").click()
    expect(dialog).to_be_hidden()

    page.reload()  # remembered for this visitor
    expect(page.locator("#watchlist .watch-row").first).to_be_visible()
    expect(page.get_by_role("dialog", name="Before you start")).to_be_hidden()

    # Layout basics on a 1440 x 900 screen: everything important is above the fold.
    expect(page.get_by_role("heading", name="Copperline")).to_be_visible()
    expect(page.locator(".topbar .sim-badge")).to_have_text("SIM")
    expect(page.locator("#watchlist .watch-row")).to_have_count(10)
    expect(page.locator("#watchlist")).to_contain_text("Apple Inc.")
    expect(page.locator("#ticker-name")).to_have_text("Apple Inc.")
    expect(page.locator("#chart canvas").first).to_be_attached()
    expect(page.locator("#positions-empty")).to_have_text(
        "No positions yet. Pick a ticker and use the order ticket."
    )
    expect(page.get_by_role("heading", name="Copper AI assistant")).to_be_visible()
    expect(page.get_by_role("switch", name="Auto-execute")).to_have_attribute(
        "aria-checked", "false"
    )
    for selector in (
        "#copper-input",
        "#tab-ticket",
        ".main-nav",
        ".topbar .theme-toggle",
        "#reset-open",
        "#positions-empty",
        ".site-footer",
    ):
        box = page.locator(selector).bounding_box()
        assert box and box["y"] + box["height"] <= 900, selector
    assert visitor.errors == []


def test_buy_one_aapl(visitor):
    page = visitor.open()
    select_ticker(page, "AAPL")
    fill_ticket(page, "1")
    expect(page.locator("#ticket-estimate")).to_contain_text("$190.00")
    page.get_by_role("button", name="Buy AAPL").click()

    expect(page.locator("#ticket-message")).to_contain_text("Bought 1 AAPL at $190.00")
    expect(page.locator("#announcer")).to_contain_text("Bought 1 AAPL")
    row = page.locator("#positions-body tr")
    expect(row).to_have_count(1)
    expect(row).to_contain_text("AAPL")
    expect(page.locator("#ticket-cash")).to_have_text("$9,810.00")
    open_orders_page(page)
    expect(page.locator("#history-body tr").first).to_contain_text("Buy AAPL")
    assert visitor.errors == []


def test_rejected_order_shows_plain_risk_message(visitor):
    page = visitor.open()
    select_ticker(page, "AAPL")
    fill_ticket(page, "1000")
    expect(page.locator("#ticket-message")).to_contain_text("Not enough cash")  # preview
    page.get_by_role("button", name="Buy AAPL").click()
    message = page.locator("#ticket-message")
    expect(message).to_contain_text(
        "Not enough cash: this order costs $190,000.00 and you have $10,000.00."
    )
    expect(page.locator("#alerter")).to_contain_text("Order not placed")
    expect(page.locator("#positions-empty")).to_be_visible()


def test_dollar_order(visitor):
    page = visitor.open()
    select_ticker(page, "AMZN")
    fill_ticket(page, "200", mode="dollars")
    expect(page.locator("#ticket-estimate")).to_contain_text("1.0811 shares")
    page.get_by_role("button", name="Buy AMZN").click()
    expect(page.locator("#ticket-message")).to_contain_text("Bought 1.0811 AMZN")
    expect(page.locator("#positions-body tr")).to_contain_text("1.0811")
    expect(page.locator("#ticket-cash")).to_have_text("$9,800.00")


def test_add_and_remove_watchlist_ticker(visitor):
    page = visitor.open()
    search = page.get_by_label("Add a ticker")
    search.fill("PYPL")
    page.locator("#watch-add").get_by_role("button", name="Add").click()
    row = page.locator('#watchlist .watch-row[data-ticker="PYPL"]')
    expect(row).to_be_visible()
    expect(row).to_contain_text("PayPal Holdings, Inc.")
    expect(page.locator("#watch-message")).to_have_text("PYPL was added to your watchlist.")

    page.get_by_role("button", name="Remove PYPL from watchlist").click()
    expect(row).to_have_count(0)
    expect(page.locator("#watch-message")).to_have_text("PYPL was removed from your watchlist.")

    search.fill("Disney")  # by company name
    page.locator("#watch-add").get_by_role("button", name="Add").click()
    expect(page.locator('#watchlist .watch-row[data-ticker="DIS"]')).to_be_visible()

    search.fill("ZZZZZ")
    page.locator("#watch-add").get_by_role("button", name="Add").click()
    expect(page.locator("#watch-message")).to_contain_text("ZZZZZ isn't available")


def test_watchlist_remove_button_leaves_room_for_names(visitor):
    page = visitor.open()
    row = page.locator('#watchlist .watch-row[data-ticker="MSFT"]')
    remove = row.get_by_role("button", name="Remove MSFT from watchlist")
    expect(remove).to_have_text("×")
    expect(remove).to_have_css("opacity", "0")  # hidden until hover or focus on desktop
    row.hover()
    expect(remove).to_have_css("opacity", "1")
    page.mouse.move(700, 450)
    remove.focus()
    expect(remove).to_have_css("opacity", "1")
    # Company names fit without being cut off.
    for ticker in ("MSFT", "NVDA", "AMZN", "META"):
        name = page.locator(f'#watchlist .watch-row[data-ticker="{ticker}"] .w-name')
        assert name.evaluate("el => el.scrollWidth <= el.clientWidth"), ticker


def test_new_portfolio_day_change_is_plain_zero(visitor):
    page = visitor.open()
    day = page.locator("#day-change")
    expect(day).to_have_text("unchanged $0.00 (0.00%)")  # the first word is for screen readers
    expect(day).not_to_contain_text("–")
    expect(day).to_have_class(re.compile(r"\bflat\b"))


def test_reset_clears_the_portfolio(visitor):
    page = visitor.open()
    select_ticker(page, "MSFT")
    fill_ticket(page, "2")
    page.get_by_role("button", name="Buy MSFT").click()
    expect(page.locator("#positions-body tr")).to_have_count(1)

    page.get_by_role("button", name="Reset portfolio").click()
    dialog = page.get_by_role("dialog", name="Reset your portfolio?")
    expect(dialog).to_be_visible()
    dialog.get_by_role("button", name="Reset portfolio").click()
    expect(page.locator("#positions-empty")).to_be_visible()
    expect(page.locator("#total-value")).to_have_text("$10,000.00")
    expect(page.locator("#announcer")).to_contain_text("reset to $10,000")


def test_keyboard_focus_is_visible(visitor):
    page = visitor.open()
    seen = []
    for _ in range(6):
        page.keyboard.press("Tab")
        tag, outline = page.evaluate(
            "[document.activeElement.tagName,"
            " getComputedStyle(document.activeElement).outlineStyle]"
        )
        if tag != "BODY":
            seen.append(outline)
    assert len(seen) >= 4
    assert all(style != "none" for style in seen), seen


def test_phone_layout(phone_visitor):
    page = phone_visitor.open()
    tabs = page.get_by_role("navigation", name="Sections")
    expect(tabs).to_be_visible()
    for name in ("Markets", "Portfolio", "Trade", "Copper"):
        expect(tabs.get_by_role("button", name=name)).to_be_visible()

    def no_sideways_scroll():
        width = page.evaluate("document.documentElement.scrollWidth")
        assert width <= 390, f"page is {width}px wide"

    no_sideways_scroll()
    expect(page.locator("#ticket")).not_to_be_visible()

    # The order ticket opens as a bottom sheet from any ticker.
    page.get_by_role("button", name="Trade AAPL").click()
    expect(page.locator("#ticket")).to_be_visible()
    fill_ticket(page, "1")
    page.get_by_role("button", name="Buy AAPL").click()
    expect(page.locator("#ticket-message")).to_contain_text("Bought 1 AAPL")
    page.get_by_role("button", name="Close the order ticket").click()
    expect(page.locator("#ticket")).not_to_be_visible()

    for name in ("Portfolio", "Trade", "Copper", "Markets"):
        tabs.get_by_role("button", name=name).click()
        expect(tabs.get_by_role("button", name=name)).to_have_attribute("aria-current", "page")
        no_sideways_scroll()
    tabs.get_by_role("button", name="Portfolio").click()
    expect(page.locator("#positions-body tr")).to_contain_text("AAPL")

    # From the chart view too.
    tabs.get_by_role("button", name="Markets").click()
    page.locator('#watchlist .watch-row[data-ticker="NVDA"] .watch-select').click()
    expect(page.locator("#chart-panel")).to_be_visible()
    page.locator("#chart-panel").get_by_role("button", name="Sell").click()
    expect(page.locator("#ticket")).to_be_visible()
    expect(page.locator("#side-sell")).to_be_checked()
    expect(page.locator("#ticket-submit")).to_have_text("Sell NVDA")
    assert not [e for e in phone_visitor.errors if re.search("Content Security Policy", e)]
