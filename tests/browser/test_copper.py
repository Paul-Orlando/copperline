"""Copper in the browser, with a fake model: approve, decline, edit, auto-execute, details."""

import re

import pytest
from playwright.sync_api import expect

from tests.browser.conftest import open_orders_page

pytestmark = pytest.mark.browser


def ask(page, message: str):
    box = page.get_by_role("textbox", name="Message Copper")
    box.fill(message)
    box.press("Enter")
    reply = page.locator("#copper-log .msg-copper").last
    expect(reply).to_be_visible()
    return reply


def test_approve_a_trade_card(visitor):
    page = visitor.open()
    reply = ask(page, "Buy 2 AAPL")
    expect(reply).to_contain_text("I've set up a card to buy AAPL")
    card = reply.get_by_role("article", name="Order card: Buy 2 AAPL")
    expect(card).to_contain_text("$380.00")
    expect(card).to_contain_text("Risk check passed")
    expect(card).to_contain_text("Waiting for your approval")
    # Nothing has changed yet.
    expect(page.locator("#positions-empty")).to_be_visible()
    expect(page.locator("#total-value")).to_have_text("$10,000.00")

    card.get_by_role("button", name="Approve: Buy 2 AAPL").click()
    card = page.locator("#copper-log .order-card").last
    expect(card).to_contain_text(re.compile(r"Approved · order #\d+"))
    expect(card.get_by_role("button")).to_have_count(0)
    expect(page.locator("#announcer")).to_have_text("Bought 2 AAPL at $190.00 ($380.00).")
    expect(page.locator("#positions-body")).to_contain_text("AAPL")
    expect(page.locator("#ticket-cash")).to_have_text("$9,620.00")
    open_orders_page(page)
    expect(page.locator("#history-body")).to_contain_text("Buy AAPL")
    expect(page.locator("#history-body")).to_contain_text("Filled")
    assert visitor.errors == []


def test_decline_changes_nothing(visitor):
    page = visitor.open()
    reply = ask(page, "Buy $500 of NVDA")
    card = reply.locator(".order-card")
    expect(card).to_contain_text("NVIDIA Corporation")
    expect(card).to_contain_text("$500.00")
    card.get_by_role("button", name=re.compile(r"^Decline")).click()
    card = page.locator("#copper-log .order-card").last
    expect(card).to_contain_text("Declined: nothing changed")
    expect(page.locator("#announcer")).to_have_text("Declined. Nothing was changed.")
    expect(page.locator("#positions-empty")).to_be_visible()
    expect(page.locator("#ticket-cash")).to_have_text("$10,000.00")
    # Still declined after a reload: cards are stored on the server.
    page.reload()
    expect(page.locator("#copper-log .order-card").last).to_contain_text("Declined")
    assert visitor.errors == []


def test_edit_opens_the_ticket_prefilled(visitor):
    page = visitor.open()
    reply = ask(page, "Sell 1 JPM")
    expect(reply.locator(".card-risk")).to_contain_text("Risk would reject this")
    reply.get_by_role("button", name="Edit: Sell 1 JPM").click()
    expect(page.locator("#ticket-symbol")).to_have_text("JPM")
    expect(page.locator("#side-sell")).to_be_checked()
    expect(page.get_by_role("textbox", name="Shares", exact=True)).to_have_value("1")
    expect(page.get_by_role("textbox", name="Shares", exact=True)).to_be_focused()


def test_watchlist_card_and_suggested_prompt(visitor):
    page = visitor.open()
    reply = ask(page, "Add PYPL")
    reply.get_by_role("button", name="Approve: Add PYPL to watchlist").click()
    expect(page.locator('#watchlist .watch-row[data-ticker="PYPL"]')).to_be_visible()

    page.get_by_role("button", name="How am I doing?").click()
    # A real summary from the server's figures, not a placeholder.
    expect(page.locator("#copper-log .msg-copper").last).to_contain_text("$10,000.00 in cash")


def test_auto_execute_switch(visitor):
    page = visitor.open()
    switch = page.get_by_role("switch", name="Auto-execute")
    expect(switch).to_have_attribute("aria-checked", "false")
    switch.click()
    expect(switch).to_have_attribute("aria-checked", "true")
    expect(page.locator("#auto-execute-help")).to_contain_text("up to $2,500 each, 3 per message")
    reply = ask(page, "Buy 1 MSFT")
    expect(reply.locator(".order-card")).to_contain_text("Done by auto-execute")
    expect(page.locator("#positions-body")).to_contain_text("MSFT")
    switch.click()
    expect(switch).to_have_attribute("aria-checked", "false")


def test_why_did_copper_do_that(visitor):
    page = visitor.open()
    reply = ask(page, "Buy 1 TSLA")
    reply.get_by_role("button", name="Details: why did Copper do that?").click()
    dialog = page.get_by_role("dialog", name="Why did Copper do that?")
    expect(dialog).to_be_visible()
    expect(dialog).to_contain_text("served by Cerebras")
    expect(dialog).to_contain_text("Every figure in the reply matched")
    expect(dialog).to_contain_text("Buy 1 TSLA (about $250.00): waiting for your approval")
    dialog.get_by_role("button", name="Close").click()
    expect(dialog).to_be_hidden()
    expect(reply.get_by_role("button", name="Details: why did Copper do that?")).to_be_focused()


def test_copper_tab_on_phone(phone_visitor):
    page = phone_visitor.open()
    page.locator('.tabbar button[data-view="copper"]').click()
    expect(page.get_by_role("heading", name="Copper AI assistant")).to_be_visible()
    reply = ask(page, "Buy 1 AAPL")
    card = reply.get_by_role("article", name="Order card: Buy 1 AAPL")
    expect(card).to_be_visible()
    card.get_by_role("button", name="Approve: Buy 1 AAPL").click()
    expect(page.locator("#copper-log .order-card").last).to_contain_text("Approved")
    box = page.locator("#copper-log .order-card").last.bounding_box()
    assert box and box["width"] <= 390
    assert phone_visitor.errors == []
