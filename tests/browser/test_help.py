"""Help & support in the browser: opening a case (and its labelled simulated reply), requesting a
callback, a support chat handoff, the screen's content, and axe in both themes and on a phone."""

import re

import pytest
from playwright.sync_api import TimeoutError as PlaywrightTimeout
from playwright.sync_api import expect

from app import support
from app.db import connect
from app.main import app
from app.settings import get_settings
from tests.browser.conftest import DESKTOP, PHONE, Visitor, axe_violations

pytestmark = pytest.mark.browser


def open_help(page) -> None:
    page.get_by_role("navigation", name="Main").get_by_role("link", name="Help & support").click()
    expect(page.locator("#team-list .team-card")).to_have_count(4)


def answer_due_cases() -> None:
    """What the simulator loop does every second: the simulated team replies to due cases."""
    conn = connect(app.dependency_overrides[get_settings]().db_path)
    try:
        support.answer_due(conn)
    finally:
        conn.close()


def test_help_screen_content(visitor):
    page = visitor.open()
    open_help(page)
    contact = page.locator("#contact-list")
    expect(contact).to_contain_text("(704) 555-0188")
    expect(contact).to_contain_text("Mon–Fri 8 am–8 pm ET, Sat 9 am–1 pm ET")
    expect(contact.get_by_role("link", name="support@copperline.example")).to_be_visible()
    expect(contact).to_contain_text("1400 Larkspur Avenue, Suite 610, Charlotte, NC 28202")
    expect(page.locator("#team-list")).to_contain_text("Priya Raman")
    expect(page.locator("#team-list")).to_contain_text(
        "App problems, accessibility, phone and tablet"
    )
    articles = page.locator("#articles-list details")
    expect(articles).to_have_count(7)
    page.get_by_text("How Copper works").click()
    expect(page.locator("#article-copper")).to_contain_text("Why did Copper do that?")
    status = page.locator("#status-list")
    expect(status).to_contain_text("Price feed")
    expect(status.locator(".status-item").first).to_contain_text("Operational")
    expect(status).to_contain_text("Degraded")  # no AI key in tests: the scripted assistant answers
    assert visitor.errors == []


def test_open_a_case_and_see_the_simulated_reply(visitor):
    page = visitor.open()
    open_help(page)
    page.get_by_label("Topic").first.select_option("Accessibility")
    page.get_by_role("button", name="Open a case").click()
    expect(page.locator("#case-message")).to_have_text("Describe the problem in a sentence or two.")
    page.get_by_role("textbox", name="What's happening?").fill(
        "The chart is hard to read zoomed in"
    )
    page.get_by_role("button", name="Open a case").click()
    expect(page.locator("#case-message")).to_contain_text(re.compile(r"Case CL-\d{4}-\d{4} opened"))
    case = page.locator("#cases-list .case-item").first
    expect(case).to_contain_text("Priya Raman")

    answer_due_cases()  # the toast arrives over the price stream, and the list reloads
    expect(page.locator(".toast").last).to_contain_text(
        "Simulated reply on case CL-", timeout=10_000
    )
    case = page.locator("#cases-list .case-item").first
    expect(case).to_contain_text("Answered")
    expect(case.locator(".case-label")).to_have_text("Simulated reply")
    expect(case).to_contain_text("Simulated reply from Priya Raman")
    case.get_by_role("button", name=re.compile(r"^Close case CL-")).click()
    expect(page.locator("#cases-list .case-item").first).to_contain_text("Closed")
    expect(page.locator("#cases-heading")).to_be_focused()
    assert visitor.errors == []


def test_request_a_callback(visitor):
    page = visitor.open()
    open_help(page)
    form = page.locator("#callback-form")
    form.get_by_role("button", name="Request a callback").click()
    expect(page.locator("#callback-message")).to_have_text("Enter the name we should ask for.")
    form.get_by_role("textbox", name="Name").fill("Sam")
    form.get_by_role("textbox", name="Preferred time").fill("Weekdays after 5 pm ET")
    form.get_by_label("Topic").select_option("Trading basics")
    form.get_by_role("button", name="Request a callback").click()
    expect(page.locator("#callback-message")).to_contain_text(
        re.compile(
            r"Callback requested \(CB-\d{4}-\d{4}\) for Weekdays after 5 pm ET with Tomás Ortega"
        )
    )
    expect(page.locator("#callbacks-list")).to_contain_text("no real call is made")
    assert visitor.errors == []


def test_support_chat_handoff(visitor):
    page = visitor.open()
    open_help(page)
    page.get_by_role("button", name="I want to talk to a person").click()
    reply = page.locator("#support-log .msg-copper").last
    expect(reply).to_contain_text("(704) 555-0188")
    expect(reply.locator(".support-action")).to_have_text(
        "Handed off to Dana Whitfield: call (704) 555-0188."
    )
    reply.get_by_role("button", name="Details: why did Support do that?").click()
    dialog = page.get_by_role("dialog", name="Why did Support do that?")
    expect(dialog).to_contain_text("The handoff counts")
    dialog.get_by_role("button", name="Close").click()
    # Focus comes back to the Details button (on the dialog's close event) before we type on.
    expect(reply.get_by_role("button", name="Details: why did Support do that?")).to_be_focused()

    box = page.get_by_role("textbox", name="Message Copperline Support")
    box.fill("Open a case: my order disappeared")
    expect(box).to_be_focused()
    # The message must go out and succeed. This has failed in CI with no reply shown, so the test
    # says which step failed: the request not sent, no response, or an error response.
    state = page.evaluate(
        "({value: document.getElementById('support-input').value,"
        " sendDisabled: document.getElementById('support-send').disabled,"
        " focused: document.activeElement && document.activeElement.id})"
    )
    is_message = lambda r: r.url.endswith("/api/support/messages") and r.method == "POST"  # noqa: E731
    try:
        with page.expect_request(is_message, timeout=10_000) as request_info:
            box.press("Enter")
    except PlaywrightTimeout as exc:
        after = page.evaluate(
            "({value: document.getElementById('support-input').value,"
            " sendDisabled: document.getElementById('support-send').disabled,"
            " focused: document.activeElement && document.activeElement.id})"
        )
        raise AssertionError(f"Enter sent no request. Before: {state}. After: {after}.") from exc
    response = request_info.value.response()  # waits for the answer
    assert response is not None, f"Request sent but no response (before Enter: {state})"
    assert response.status == 200, f"{response.status}: {response.text()[:500]}"
    reply = page.locator("#support-log .msg-copper").last
    expect(reply).to_contain_text(re.compile(r"Your case reference is CL-\d{4}-\d{4}"))
    expect(page.locator("#cases-list .case-item").first).to_contain_text("my order disappeared")
    assert visitor.errors == []


def test_help_on_the_phone(phone_visitor):
    page = phone_visitor.open()
    page.get_by_role("navigation", name="Sections").get_by_role("button", name="More").click()
    page.locator("#more").get_by_role("link", name=re.compile("Help")).click()
    expect(page.get_by_role("heading", name="Support cases")).to_be_attached()
    expect(page.get_by_role("heading", name=re.compile("^Copperline Support"))).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth") <= PHONE["width"]
    assert phone_visitor.errors == []


@pytest.mark.parametrize("theme", ("dark", "light"))
def test_help_has_no_axe_violations(browser, base_url, theme):
    found = {}
    v = Visitor(browser, base_url, DESKTOP, color_scheme=theme)
    try:
        page = v.open()
        open_help(page)
        expect(page.locator("#status-list .status-item")).to_have_count(3)
        found["help"] = axe_violations(page)
        page.get_by_role("button", name="I want to talk to a person").click()
        expect(page.locator("#support-log .support-action")).to_be_visible()
        page.get_by_role("textbox", name="What's happening?").fill("Zoom")
        page.get_by_role("button", name="Open a case").click()
        expect(page.locator("#cases-list .case-item")).to_have_count(1)
        page.locator("#callback-form").get_by_role("button", name="Request a callback").click()
        page.get_by_text("Order types").click()
        answer_due_cases()
        page.reload()
        open_help(page)
        expect(page.locator("#cases-list .case-label")).to_have_count(1)
        found["help with a chat, an answered case and an error"] = axe_violations(page)
        page.locator("#support-log .details-link").last.click()
        expect(page.get_by_role("dialog", name="Why did Support do that?")).to_be_visible()
        found["support details dialog"] = axe_violations(page)
    finally:
        v.close()
    phone = Visitor(browser, base_url, PHONE, color_scheme=theme, is_mobile=True, has_touch=True)
    try:
        page = phone.open()
        page.goto("/#help")
        expect(page.locator("#team-list .team-card")).to_have_count(4)
        found["phone help"] = axe_violations(page)
    finally:
        phone.close()
    problems = [f"[{state}] {line}" for state, lines in found.items() for line in lines]
    assert not problems, "\n".join(problems)
