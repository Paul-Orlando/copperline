"""axe-core on every screen and state, in night (dark) and day (light) mode: no violations of
any severity. Covers the first-visit card, each tour step, the trade screen with Copper's order
cards, the order ticket, dialogs, Orders & alerts, Analytics, Help, and every phone tab."""

import re

import pytest
from playwright.sync_api import expect

from eval.fixture import EVAL_PRICES
from tests.browser.conftest import DESKTOP, PHONE, Visitor, axe_violations

pytestmark = pytest.mark.browser
THEMES = ("dark", "light")


class Audit:
    def __init__(self, page):
        self.page = page
        self.found: dict[str, list[str]] = {}
        self.checked: list[str] = []

    def check(self, state: str) -> None:
        self.checked.append(state)
        problems = axe_violations(self.page)
        if problems:
            self.found[state] = problems

    def report(self) -> str:
        return "\n".join(
            f"[{state}] {line}" for state, lines in self.found.items() for line in lines
        )


def ask(page, message: str) -> None:
    box = page.get_by_role("textbox", name="Message Copper")
    box.fill(message)
    box.press("Enter")
    expect(page.locator("#copper-log .msg-copper").last).to_be_visible()


@pytest.mark.parametrize("theme", THEMES)
def test_desktop_screens_have_no_axe_violations(browser, base_url, market, theme):
    v = Visitor(browser, base_url, DESKTOP, color_scheme=theme)
    page = v.page
    audit = Audit(page)
    try:
        page.goto("/")
        expect(page.get_by_role("dialog", name="Before you start")).to_be_visible()
        assert page.evaluate("document.documentElement.dataset.theme") == theme
        audit.check("first-visit card")
        page.get_by_role("button", name="I understand").click()
        for step in ("Watchlist", "Order ticket", "Copper"):
            expect(page.get_by_role("dialog", name=step)).to_be_visible()
            audit.check(f"tour: {step}")
            page.get_by_role("button", name=re.compile("^(Next|Done)$")).click()
        expect(page.locator("#tour")).to_be_hidden()

        # Trade screen with a position, an open order, a headline and Copper's cards.
        market.apply_event("NVDA", 3.4, "NVDA rises 3.4% in simulated trading on heavy buying")
        page.get_by_role("tab", name="Order ticket").click()
        page.get_by_role("textbox", name="Shares", exact=True).fill("1")
        page.get_by_role("button", name="Buy AAPL").click()
        expect(page.locator("#ticket-message")).to_contain_text("Bought")
        audit.check("order ticket after a fill")
        page.get_by_label("Order type").select_option("stop_limit")
        page.get_by_role("textbox", name="Shares", exact=True).fill("1")
        page.get_by_role("textbox", name="Stop price").fill("100")
        page.get_by_role("textbox", name="Limit price").fill("120")
        expect(page.locator("#ticket-message")).to_contain_text("must be above the current price")
        audit.check("order ticket: stop-limit with an error")
        page.get_by_label("Order type").select_option("market")
        page.get_by_role("tab", name=re.compile("Copper")).click()
        ask(page, "Buy 2 AAPL")
        ask(page, "Add PYPL")
        ask(page, "How am I doing?")
        expect(page.locator("#news-list .news-item").first).to_be_visible(timeout=10_000)
        audit.check("trade screen with Copper cards")
        page.locator("#copper-log .order-card").first.get_by_role(
            "button", name=re.compile("^Approve")
        ).click()
        expect(page.locator("#copper-log .order-card").first).to_contain_text("Approved")
        audit.check("Copper card approved")
        page.locator("#copper-log .details-link").last.click()
        expect(page.get_by_role("dialog", name="Why did Copper do that?")).to_be_visible()
        page.locator("#details-body details summary").click()
        audit.check("details dialog")
        page.get_by_role("button", name="Close").click()
        page.locator("#reset-open").click()
        audit.check("reset dialog")
        page.get_by_role("button", name="Cancel").click()

        page.goto("/#orders")
        page.get_by_role("combobox", name="Ticker", exact=True).fill("TSLA")
        page.get_by_role("textbox", name="Price", exact=True).fill("240")
        page.get_by_role("button", name="Add alert").click()
        expect(page.locator("#alert-message")).to_contain_text("already")
        page.get_by_role("textbox", name="Price", exact=True).fill("275")
        page.get_by_role("button", name="Add alert").click()
        expect(page.locator("#alerts-list")).to_contain_text("TSLA")
        audit.check("orders and alerts")
        page.goto("/#analytics")
        audit.check("analytics (coming soon)")
        page.goto("/#help")
        audit.check("help and support (coming soon)")
        page.goto("/#trade")
        page.get_by_role("tab", name=re.compile("Copper")).click()
    finally:
        market.freeze(EVAL_PRICES)
        v.close()
    assert len(audit.checked) == 13
    assert not audit.found, audit.report()


@pytest.mark.parametrize("theme", THEMES)
def test_phone_screens_have_no_axe_violations(browser, base_url, theme):
    v = Visitor(browser, base_url, PHONE, color_scheme=theme, is_mobile=True, has_touch=True)
    page = v.open()
    audit = Audit(page)
    try:
        tabbar = page.get_by_role("navigation", name="Sections")
        audit.check("markets")
        tabbar.get_by_role("button", name="Trade").click()
        audit.check("trade")
        page.locator("#chart-panel").get_by_role("button", name="Buy").click()
        expect(page.locator("#ticket")).to_be_visible()
        audit.check("order ticket sheet")
        page.get_by_role("button", name="Close the order ticket").click()
        tabbar.get_by_role("button", name="Copper").click()
        ask(page, "Buy 1 AAPL")
        audit.check("copper with a card")
        tabbar.get_by_role("button", name="Portfolio").click()
        audit.check("portfolio with orders and alerts")
        tabbar.get_by_role("button", name="More").click()
        audit.check("more")
        page.locator("#more").get_by_role("link", name=re.compile("Analytics")).click()
        audit.check("analytics")
        tabbar.get_by_role("button", name="More").click()
        page.locator("#more").get_by_role("button", name="Take the tour").click()
        for step in ("Watchlist", "Order ticket", "Copper"):
            expect(page.get_by_role("dialog", name=step)).to_be_visible()
            audit.check(f"tour: {step}")
            page.get_by_role("button", name=re.compile("^(Next|Done)$")).click()
    finally:
        v.close()
    assert len(audit.checked) == 10
    assert not audit.found, audit.report()
