"""Demo limits on screen: the remaining-messages notes for Copper and Copperline Support, the
"trades left" sentence on the order ticket, and the demo-saver note.

The test server's limits are lowered for each test (the server runs in this process, so the
settings override applies at once) and put back afterwards.
"""

import re

import pytest
from playwright.sync_api import expect

from app import limits
from app.db import connect, now_iso
from app.main import app
from app.settings import get_settings
from tests.browser.conftest import open_ticket, select_ticker

pytestmark = pytest.mark.browser

SAVER_MARKER = "demo-saver browser test"


@pytest.fixture
def low_limits():
    """4 messages an hour to each agent, 6 trades an hour, for one test."""
    original = app.dependency_overrides[get_settings]
    low = original().model_copy(
        update={"copper_messages_per_hour": 4, "support_messages_per_hour": 4, "trades_per_hour": 6}
    )
    app.dependency_overrides[get_settings] = lambda: low
    yield low
    app.dependency_overrides[get_settings] = original


def unexpected(errors: list[str]) -> list[str]:
    """Console errors other than the browser's own line for a 429, which these tests cause."""
    return [e for e in errors if "status of 429 (Too Many Requests)" not in e]


def send(page, box_name: str, log: str, message: str) -> None:
    """Send one chat message and wait for its reply (or its error) to arrive."""
    before = page.locator(f"{log} .msg-copper, {log} .msg-error").count()
    box = page.get_by_role("textbox", name=box_name)
    box.fill(message)
    box.press("Enter")
    expect(page.locator(f"{log} .msg-copper, {log} .msg-error")).to_have_count(before + 1)


def test_copper_counts_down_and_stops_at_the_limit(visitor, low_limits):
    page = visitor.open()
    note = page.locator("#copper-limit")
    expect(note).to_be_hidden()  # 4 left is more than the 3 that show a note

    send(page, "Message Copper", "#copper-log", "What is AAPL trading at?")
    expect(note).to_be_visible()
    expect(note).to_have_text("3 messages to Copper left this hour.")
    send(page, "Message Copper", "#copper-log", "How much cash do I have?")
    expect(note).to_have_text("2 messages to Copper left this hour.")
    send(page, "Message Copper", "#copper-log", "What is MSFT trading at?")
    expect(note).to_have_text("1 message to Copper left this hour.")
    send(page, "Message Copper", "#copper-log", "What is JPM trading at?")
    expect(note).to_have_text("You've used all 4 messages to Copper this hour.")

    # The fifth is refused by the server, in plain words, and isn't put back in the box.
    send(page, "Message Copper", "#copper-log", "What is TSLA trading at?")
    error = page.locator("#copper-log .msg-error").last
    expect(error).to_have_text(
        "You've reached the limit of 4 messages to Copper an hour. You can still trade with "
        "the order ticket; Copper will be back within the hour."
    )
    expect(page.get_by_role("textbox", name="Message Copper")).to_have_value("")
    expect(page.locator("#alerter")).to_contain_text("reached the limit of 4 messages")  # urgent

    # The note comes from the server's count, so it's still there after a reload.
    page.reload()
    expect(page.locator("#copper-limit")).to_have_text(
        "You've used all 4 messages to Copper this hour."
    )
    assert unexpected(visitor.errors) == []


def test_support_counts_down_separately(visitor, low_limits):
    page = visitor.open()
    send(page, "Message Copper", "#copper-log", "How much cash do I have?")
    expect(page.locator("#copper-limit")).to_have_text("3 messages to Copper left this hour.")

    page.get_by_role("navigation", name="Main").get_by_role("link", name="Help & support").click()
    note = page.locator("#support-limit")
    expect(note).to_be_hidden()  # Copper's messages don't count against Support's
    send(page, "Message Copperline Support", "#support-log", "How do I set a price alert?")
    expect(note).to_have_text("3 messages to Copperline Support left this hour.")
    for _ in range(3):
        send(page, "Message Copperline Support", "#support-log", "How do I reset?")
    expect(note).to_have_text("You've used all 4 messages to Copperline Support this hour.")
    send(page, "Message Copperline Support", "#support-log", "How do I reset?")
    expect(page.locator("#support-log .msg-error").last).to_contain_text(
        "You can still open a case, request a callback or call (704) 555-0188."
    )
    assert unexpected(visitor.errors) == []


def test_ticket_says_how_many_trades_are_left(visitor, low_limits):
    page = visitor.open()
    select_ticker(page, "AAPL")
    open_ticket(page)
    shares = page.get_by_role("textbox", name="Shares", exact=True)
    shares.fill("1")
    page.get_by_role("button", name="Buy AAPL").click()
    # 6 an hour: 5 left after the first, which is when the ticket starts saying so.
    expect(page.locator("#ticket-message")).to_have_text(
        "Bought 1 AAPL at $190.00 ($190.00). Cash is now $9,810.00. 5 trades left this hour."
    )
    for left in (4, 3, 2, 1):
        shares.fill("1")
        page.get_by_role("button", name="Buy AAPL").click()
        expect(page.locator("#ticket-message")).to_contain_text(f"{left} trade")
    shares.fill("1")
    page.get_by_role("button", name="Buy AAPL").click()
    expect(page.locator("#ticket-message")).to_contain_text("That was your last trade this hour.")
    shares.fill("1")
    page.get_by_role("button", name="Buy AAPL").click()
    expect(page.locator("#ticket-message")).to_contain_text(re.compile("limit of 6 trades"))
    assert unexpected(visitor.errors) == []


def test_demo_saver_note(visitor, low_limits):
    """Once today's AI spend reaches the daily budget, both panels say demo-saver mode."""
    conn = connect(low_limits.db_path)
    # Just above what earlier tests' fake AI calls have already spent today.
    spent = limits.todays_ai_spend(conn)
    budget = low_limits.model_copy(update={"daily_ai_budget_usd": round(spent + 0.01, 6)})
    app.dependency_overrides[get_settings] = lambda: budget
    page = visitor.open()
    expect(page.locator("#copper-limit")).to_be_hidden()
    try:
        with conn:  # one logged AI call, by any visitor, that costs more than the whole budget
            someone = conn.execute("SELECT user_id FROM users LIMIT 1").fetchone()[0]
            conn.execute(
                "INSERT INTO copper_turns (user_id, address, message, status, cost_usd, "
                "created_at) VALUES (?, '10.0.0.1', ?, 'done', 0.02, ?)",
                (someone, SAVER_MARKER, now_iso()),
            )
        page.reload()
        expect(page.locator("#copper-limit")).to_have_text(
            "Copper is in demo-saver mode for the rest of the day; simple requests still work."
        )
        page.get_by_role("navigation", name="Main").get_by_role(
            "link", name="Help & support"
        ).click()
        expect(page.locator("#support-limit")).to_have_text(
            "Copperline Support is in demo-saver mode for the rest of the day; simple questions "
            "still work."
        )
    finally:
        with conn:
            conn.execute("DELETE FROM copper_turns WHERE message = ?", (SAVER_MARKER,))
        conn.close()
    assert visitor.errors == []
