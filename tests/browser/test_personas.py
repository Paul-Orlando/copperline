"""The simulated user test (docs/user_test/summary_simulated.md) as regression tests.

Three personas each buy with the order ticket, ask Copper to buy and approve the card, set an
alert, read Analytics and open a support case:

- a first-time investor on a phone with a throttled connection (touch only, quick taps);
- a keyboard-only power user (no mouse at all);
- a screen-reader user (roles and names only, checking what the live regions say, and axe).
"""

import re

import pytest
from playwright.sync_api import Page, expect

from app import support
from app.db import connect
from app.main import app
from app.settings import get_settings
from tests.browser.conftest import DESKTOP, PHONE, Visitor, axe_violations

pytestmark = pytest.mark.browser

# Every visible control under 44 x 44 px (radio buttons are drawn by their labels).
SMALL_TARGETS = """
() => [...document.querySelectorAll('a, button, input, select, textarea, summary')]
  .filter(el => el.type !== 'radio' && el.type !== 'checkbox')
  .filter(el => getComputedStyle(el).visibility !== 'hidden')
  .filter(el => getComputedStyle(el).opacity !== '0')
  .map(el => [el, el.getBoundingClientRect()])
  .filter(([el, r]) => r.width && r.height && r.bottom > 0 && r.top < innerHeight)
  .filter(([el, r]) => r.width < 44 || r.height < 44)
  .filter(([el]) => !el.closest('footer, .demo-strip, .chart-credit, .skip-link'))
  .map(([el, r]) => (el.getAttribute('aria-label') || el.textContent.trim().slice(0, 30) || el.id)
       + ` ${Math.round(r.width)}x${Math.round(r.height)}`)
"""

FOCUSED = "document.activeElement && document.activeElement.id"


def answer_due_cases() -> None:
    """What the simulator loop does every second: the simulated team replies to due cases."""
    conn = connect(app.dependency_overrides[get_settings]().db_path)
    try:
        support.answer_due(conn)
    finally:
        conn.close()


def no_small_targets(page: Page) -> None:
    small = page.evaluate(SMALL_TARGETS)
    assert small == [], "touch targets under 44 px:\n" + "\n".join(small)


def slow_connection(page: Page) -> None:
    """About 'Slow 3G': 400 ms round trip, 400 kbit/s each way, and a 4x slower CPU."""
    cdp = page.context.new_cdp_session(page)
    cdp.send("Network.enable")
    cdp.send(
        "Network.emulateNetworkConditions",
        {"offline": False, "latency": 400, "downloadThroughput": 51200, "uploadThroughput": 51200},
    )
    cdp.send("Emulation.setCPUThrottlingRate", {"rate": 4})


def test_first_time_investor_on_a_throttled_phone(browser, base_url):
    v = Visitor(browser, base_url, PHONE, is_mobile=True, has_touch=True)
    page = v.page
    slow_connection(page)
    page.goto("/")
    card = page.get_by_role("dialog", name="Before you start")
    expect(card).to_be_visible(timeout=30_000)
    no_small_targets(page)
    card.get_by_role("button", name="I understand").tap()
    page.locator("#tour").get_by_role("button", name="Skip tour").tap()
    expect(page.locator("#watchlist .watch-row").first).to_be_attached(timeout=30_000)
    no_small_targets(page)
    # 16 px text in every form field, so iOS Safari doesn't zoom in on a tap.
    assert (
        page.evaluate(
            "[...document.querySelectorAll('input, select, textarea')]"
            ".filter(e => parseFloat(getComputedStyle(e).fontSize) < 16).map(e => e.id)"
        )
        == []
    )

    # 1. The ticket, straight away, for a ticker that isn't the default (AAPL), tapping Buy
    # straight after typing (no wait for the estimate). The page may still be loading: it must
    # neither switch the ticket to AAPL nor wipe the confirmation when it finishes.
    page.get_by_role("button", name="Trade TSLA").tap()
    expect(page.locator("#ticket")).to_be_visible()
    page.get_by_role("textbox", name="Shares", exact=True).fill("1")
    page.get_by_role("button", name="Buy TSLA").tap()
    expect(page.locator("#ticket-message")).to_have_text(
        "Bought 1 TSLA at $250.00 ($250.00). Cash is now $9,750.00.", timeout=30_000
    )
    page.wait_for_timeout(3000)  # the rest of the page finishes loading
    expect(page.locator("#ticket-message")).to_contain_text("Bought 1 TSLA")
    expect(page.locator("#ticket-symbol")).to_have_text("TSLA")
    expect(page.locator("#ticket-held")).to_have_text("1 share")
    page.get_by_role("button", name="Close the order ticket").tap()

    # 2. Copper: ask, then approve the card.
    tabs = page.get_by_role("navigation", name="Sections")
    tabs.get_by_role("button", name="Copper").tap()
    box = page.get_by_role("textbox", name="Message Copper")
    box.fill("Buy 1 MSFT")
    box.press("Enter")
    card = page.get_by_role("article", name="Order card: Buy 1 MSFT")
    expect(card).to_be_visible(timeout=30_000)
    no_small_targets(page)
    card.get_by_role("button", name="Approve: Buy 1 MSFT").tap()
    expect(page.locator("#copper-log .order-card").last).to_contain_text("Approved", timeout=30_000)

    # 3. An alert, from the Portfolio tab.
    tabs.get_by_role("button", name="Portfolio").tap()
    page.get_by_role("combobox", name="Ticker", exact=True).fill("TSLA")
    page.get_by_label("When the price is").select_option("above")
    page.get_by_role("textbox", name="Price", exact=True).fill("260")
    page.get_by_role("button", name="Add alert").tap()
    expect(page.locator("#alert-message")).to_have_text(
        "Alert set: TSLA above $260.00. It triggers once.", timeout=30_000
    )

    # 4. Analytics, from More.
    tabs.get_by_role("button", name="More").tap()
    page.locator("#more").get_by_role("link", name=re.compile("Analytics")).tap()
    expect(page.locator("#trades-table tbody tr")).to_have_count(2, timeout=30_000)
    assert page.evaluate("document.documentElement.scrollWidth") <= PHONE["width"]

    # 5. A support case, from More.
    tabs.get_by_role("button", name="More").tap()
    page.locator("#more").get_by_role("link", name=re.compile("Help")).tap()
    page.get_by_role("textbox", name="What's happening?").fill("I can't find my MSFT order")
    page.get_by_role("button", name="Open a case").tap()
    expect(page.locator("#case-message")).to_contain_text(
        re.compile(r"Case CL-\d{4}-\d{4} opened"), timeout=30_000
    )
    # The simulated team reply arrives as a toast; its Dismiss button is a touch target too.
    answer_due_cases()
    toast = page.locator(".toast").last
    expect(toast).to_contain_text("Simulated reply on case CL-", timeout=30_000)
    no_small_targets(page)
    toast.get_by_role("button", name="Dismiss").tap()
    expect(page.locator(".toast")).to_have_count(0)
    assert v.errors == []
    v.close()


def tab_until(page: Page, element_id: str, limit: int = 40, key: str = "Tab") -> int:
    """Press Tab until the element with this id has focus; how many presses it took."""
    for presses in range(1, limit + 1):
        page.keyboard.press(key)
        if page.evaluate(FOCUSED) == element_id:
            return presses
    raise AssertionError(f"#{element_id} not reached in {limit} presses of {key}")


def tab_to_name(page: Page, pattern: str, limit: int = 40, key: str = "Tab") -> int:
    """Press Tab until the focused element's text or label matches the pattern."""
    for presses in range(1, limit + 1):
        page.keyboard.press(key)
        name = page.evaluate(
            "(document.activeElement.getAttribute('aria-label') || "
            "document.activeElement.textContent || '').trim()"
        )
        if re.search(pattern, name):
            return presses
    raise AssertionError(f"{pattern!r} not reached in {limit} presses of {key}")


def test_keyboard_only_power_user(browser, base_url):
    v = Visitor(browser, base_url, DESKTOP)
    page = v.page
    page.goto("/")
    expect(page.get_by_role("dialog", name="Before you start")).to_be_visible()
    assert page.evaluate(FOCUSED) == "welcome-ok"  # focus starts on the card's button
    page.keyboard.press("Enter")
    expect(page.locator("#tour")).to_be_visible()
    page.keyboard.press("Escape")  # Escape closes the tour
    expect(page.locator("#tour")).to_be_hidden()
    expect(page.locator("#main")).to_be_focused()

    # 1. The ticket: the skip link goes straight to the Shares box.
    page.keyboard.press("Shift+Tab")
    tab_to_name(page, "^Skip to the order ticket$", key="Shift+Tab")
    page.keyboard.press("Enter")
    expect(page.get_by_role("textbox", name="Shares", exact=True)).to_be_focused()
    page.keyboard.type("1")
    page.keyboard.press("Enter")
    expect(page.locator("#ticket-message")).to_contain_text("Bought 1 ")

    # 2. Copper, by its skip link, then approve the card with the keyboard.
    tab_to_name(page, "^Skip to Copper$", limit=80)
    page.keyboard.press("Enter")
    expect(page.get_by_role("textbox", name="Message Copper")).to_be_focused()
    page.keyboard.type("Buy 1 MSFT")
    page.keyboard.press("Enter")
    expect(page.get_by_role("article", name="Order card: Buy 1 MSFT")).to_be_visible()
    expect(page.get_by_role("textbox", name="Message Copper")).to_be_focused()
    assert tab_to_name(page, "^Approve: Buy 1 MSFT$", key="Shift+Tab") <= 8
    page.keyboard.press("Enter")
    expect(page.locator("#copper-log .order-card").last).to_contain_text("Approved")
    assert page.evaluate("document.activeElement !== document.body")  # focus isn't lost

    # 3. An alert: the Orders link puts focus on the screen's heading, then the form is next.
    tab_to_name(page, "^Orders & alerts", limit=80)
    page.keyboard.press("Enter")
    expect(page.locator("#orders-heading")).to_be_focused()
    tab_until(page, "alert-ticker")
    page.keyboard.type("TSLA")
    tab_until(page, "alert-price", limit=3)  # past "When the price is" (above, by default)
    page.keyboard.type("260")
    page.keyboard.press("Enter")
    expect(page.locator("#alert-message")).to_have_text(
        "Alert set: TSLA above $260.00. It triggers once."
    )

    # 4. Analytics.
    tab_to_name(page, "^Analytics$", limit=80, key="Shift+Tab")
    page.keyboard.press("Enter")
    expect(page.locator("#analytics-heading")).to_be_focused()
    page.keyboard.press("Tab")
    expect(page.get_by_role("button", name="1H", exact=True)).to_be_focused()

    # 5. A support case.
    tab_to_name(page, "^Help & support$", limit=80, key="Shift+Tab")
    page.keyboard.press("Enter")
    expect(page.locator("#help-heading")).to_be_focused()
    tab_until(page, "case-description")
    page.keyboard.type("My MSFT order is missing")
    page.keyboard.press("Tab")
    expect(page.get_by_role("button", name="Open a case")).to_be_focused()
    page.keyboard.press("Enter")
    expect(page.locator("#case-message")).to_contain_text(re.compile(r"Case CL-\d{4}-\d{4}"))
    assert v.errors == []
    v.close()


def test_screen_reader_user(browser, base_url):
    """Roles and names only; after each step, what the polite and urgent live regions say."""
    v = Visitor(browser, base_url, DESKTOP)
    page = v.open()
    announcer, alerter = page.locator("#announcer"), page.locator("#alerter")
    expect(announcer).to_have_attribute("aria-live", "polite")
    expect(alerter).to_have_attribute("role", "alert")
    unnamed = page.evaluate(
        """[...document.querySelectorAll('button, a, input, select, textarea')]
          .filter(e => e.offsetParent !== null && e.type !== 'hidden')
          .filter(e => !(e.getAttribute('aria-label') || e.getAttribute('aria-labelledby')
                         || (e.labels && e.labels.length) || e.textContent.trim() || e.title))
          .map(e => e.outerHTML.slice(0, 80))"""
    )
    assert unnamed == []
    found = {"trade": axe_violations(page)}

    # 1. The ticket.
    page.get_by_role("button", name=re.compile(r"^AAPL\b")).click()
    page.get_by_role("tab", name="Order ticket").click()
    page.get_by_role("textbox", name="Shares", exact=True).fill("1")
    page.get_by_role("button", name="Buy AAPL").click()
    expect(announcer).to_have_text("Bought 1 AAPL at $190.00 ($190.00). Cash is now $9,810.00.")

    # 2. Copper: the reply and the waiting card are announced; approving is announced too.
    page.get_by_role("tab", name="Copper AI assistant").click()
    page.get_by_role("textbox", name="Message Copper").fill("Buy 1 MSFT")
    page.get_by_role("textbox", name="Message Copper").press("Enter")
    expect(announcer).to_contain_text("1 order card waiting for approval")
    card = page.get_by_role("article", name="Order card: Buy 1 MSFT")
    card.get_by_role("button", name="Approve: Buy 1 MSFT").click()
    expect(announcer).to_have_text("Bought 1 MSFT at $420.00 ($420.00).")
    found["trade with a card"] = axe_violations(page)

    # 3. An alert.
    page.get_by_role("navigation", name="Main").get_by_role(
        "link", name=re.compile("Orders")
    ).click()
    expect(page.get_by_role("heading", name="Orders & alerts", level=2)).to_be_focused()
    page.get_by_role("combobox", name="Ticker", exact=True).fill("TSLA")
    page.get_by_label("When the price is").select_option("above")
    page.get_by_role("textbox", name="Price", exact=True).fill("260")
    page.get_by_role("button", name="Add alert").click()
    expect(announcer).to_have_text("Alert set: TSLA above $260.00. It triggers once.")
    found["orders"] = axe_violations(page)

    # 4. Analytics: the chart is an image with a summary, and its data is in a table.
    page.get_by_role("navigation", name="Main").get_by_role("link", name="Analytics").click()
    expect(page.get_by_role("heading", name=re.compile("^Analytics"), level=2)).to_be_focused()
    expect(page.get_by_role("img", name=re.compile("^Performance chart"))).to_be_attached()
    expect(page.get_by_role("table", name="Every fill")).to_be_attached()
    found["analytics"] = axe_violations(page)

    # 5. A support case.
    page.get_by_role("navigation", name="Main").get_by_role("link", name="Help & support").click()
    page.get_by_role("textbox", name="What's happening?").fill("My MSFT order is missing")
    page.get_by_role("button", name="Open a case").click()
    # (The test server answers cases at once, so the simulated reply's announcement can follow
    # within a second; in production it comes after SUPPORT_REPLY_SECONDS, 20 by default.)
    expect(page.locator("#case-message")).to_contain_text(re.compile(r"Case CL-\d{4}-\d{4} opened"))
    expect(announcer).to_contain_text(re.compile(r"case CL-\d{4}-\d{4}", re.IGNORECASE))
    expect(alerter).to_have_text("")  # nothing went wrong, so nothing urgent was said
    found["help"] = axe_violations(page)

    problems = [f"[{state}] {line}" for state, lines in found.items() for line in lines]
    assert not problems, "\n".join(problems)
    assert v.errors == []
    v.close()
