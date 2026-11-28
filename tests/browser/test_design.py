"""Identity and design: themes, the first-visit tour, navigation, the footer and the skip link."""

import re

import pytest
from playwright.sync_api import expect

from tests.browser.conftest import DESKTOP, PHONE, Visitor

pytestmark = pytest.mark.browser

FOOTER = (
    "Copperline Markets, Inc. (fictional)",
    "1400 Larkspur Avenue, Suite 610, Charlotte, NC 28202",
    "Main line (704) 555-0140",
    "Client support (704) 555-0188, Mon–Fri 8 am–8 pm ET, Sat 9 am–1 pm ET",
    "support@copperline.example",
    "Simulated trading · not investment advice",
)


def theme(page) -> str:
    return page.evaluate("document.documentElement.dataset.theme")


def test_theme_follows_the_system_then_remembers_the_choice(browser, base_url):
    v = Visitor(browser, base_url, DESKTOP, color_scheme="light")
    try:
        page = v.open()
        assert theme(page) == "light"  # first visit: the system setting
        toggle = page.locator(".topbar .theme-toggle")
        label = page.locator(".topbar .theme-label")
        expect(label).to_have_text("Day mode")
        expect(toggle).to_have_accessible_name("Day mode (switch to night mode)")
        toggle.click()
        assert theme(page) == "dark"
        expect(label).to_have_text("Night mode")
        bg = page.evaluate("getComputedStyle(document.body).backgroundColor")
        assert bg == "rgb(17, 19, 21)"
        page.reload()
        assert theme(page) == "dark"  # the choice beats the system setting
        expect(page.locator(".topbar .theme-label")).to_have_text("Night mode")
        page.locator(".topbar .theme-toggle").click()
        page.reload()
        assert theme(page) == "light"
        bg = page.evaluate("getComputedStyle(document.body).backgroundColor")
        assert bg == "rgb(246, 243, 239)"
        assert v.errors == []
    finally:
        v.close()


def test_dark_is_the_default(visitor):
    page = visitor.open()
    assert theme(page) == "dark"
    expect(page.locator(".topbar .theme-label")).to_have_text("Night mode")


def test_tour_after_the_first_visit_card_with_skip_and_replay(visitor):
    page = visitor.open(tour=True)
    dialog = page.get_by_role("dialog", name="Watchlist")
    expect(dialog).to_be_visible()
    expect(dialog).to_contain_text("Step 1 of 3")
    expect(page.locator("#markets")).to_have_class(re.compile("tour-target"))
    expect(page.get_by_role("button", name="Back")).to_be_hidden()
    page.get_by_role("button", name="Next").click()
    expect(page.get_by_role("dialog", name="Order ticket")).to_contain_text("Step 2 of 3")
    expect(page.locator("#ticket")).to_be_visible()  # the ticket tab opens for this step
    page.get_by_role("button", name="Next").click()
    step3 = page.get_by_role("dialog", name="Copper")
    expect(step3).to_contain_text("Step 3 of 3")
    expect(page.get_by_role("button", name="Done")).to_be_visible()
    page.get_by_role("button", name="Back").click()
    expect(page.get_by_role("dialog", name="Order ticket")).to_be_visible()
    page.get_by_role("button", name="Skip tour").click()
    expect(page.locator("#tour")).to_be_hidden()
    expect(page.locator(".tour-target")).to_have_count(0)

    page.reload()  # once per browser
    expect(page.locator("#watchlist .watch-row").first).to_be_visible()
    expect(page.locator("#tour")).to_be_hidden()

    replay = page.locator(".topbar").get_by_role("button", name="Tour")
    replay.click()
    expect(page.get_by_role("dialog", name="Watchlist")).to_be_visible()
    for _ in range(2):
        page.get_by_role("button", name="Next").click()
    page.get_by_role("button", name="Done").click()
    expect(page.locator("#tour")).to_be_hidden()
    expect(replay).to_be_focused()  # focus goes back to the button that opened it
    page.locator(".topbar").get_by_role("button", name="Tour").click()
    page.keyboard.press("Escape")  # Escape skips too
    expect(page.locator("#tour")).to_be_hidden()
    assert visitor.errors == []


def test_navigation_between_screens(visitor):
    page = visitor.open()
    nav = page.get_by_role("navigation", name="Main")
    expect(nav.get_by_role("link", name="Trade")).to_have_attribute("aria-current", "page")
    nav.get_by_role("link", name=re.compile("Orders")).click()
    expect(page).to_have_url(re.compile("#orders$"))
    expect(page.get_by_role("heading", name="Orders & alerts", level=2)).to_be_focused()
    expect(page.locator("#watchlist")).to_be_hidden()
    expect(nav.get_by_role("link", name=re.compile("Orders"))).to_have_attribute(
        "aria-current", "page"
    )
    nav.get_by_role("link", name="Analytics").click()
    analytics = page.locator("#analytics-page")
    performance = analytics.get_by_role("heading", name="Performance", exact=True)
    expect(performance).to_be_visible()  # built in phase 8
    expect(page.get_by_role("heading", name=re.compile("^Analytics"))).to_be_focused()
    nav.get_by_role("link", name="Help & support").click()
    help_page = page.locator("#help-page")  # built in phase 9
    expect(help_page.get_by_role("heading", name="Support cases")).to_be_visible()
    page.go_back()
    expect(analytics).to_be_visible()  # the browser's Back button works
    nav.get_by_role("link", name="Trade").click()
    expect(page.locator("#watchlist")).to_be_visible()
    # A link straight to a screen opens it.
    page.goto("/#help")
    expect(page.locator("#help-page")).to_be_visible()
    assert visitor.errors == []


def test_right_column_tabs_share_ticket_and_copper(visitor):
    page = visitor.open()
    tabs = page.get_by_role("tablist", name="Order ticket and Copper")
    expect(tabs.get_by_role("tab", name=re.compile("Copper"))).to_have_attribute(
        "aria-selected", "true"
    )
    expect(page.locator("#copper-input")).to_be_visible()
    # Buy from the chart opens the ticket tab.
    tabs.get_by_role("tab", name="Order ticket").focus()
    page.keyboard.press("ArrowRight")
    expect(tabs.get_by_role("tab", name=re.compile("Copper"))).to_be_focused()
    tabs.get_by_role("tab", name="Order ticket").click()
    expect(page.locator("#ticket-submit")).to_be_visible()
    expect(page.locator("#copper-input")).to_be_hidden()


def test_footer_on_every_screen(visitor, phone_visitor):
    page = visitor.open()
    footer = page.get_by_role("contentinfo")
    for page_hash in ("#trade", "#orders", "#analytics", "#help"):
        page.goto(f"/{page_hash}")
        for part in FOOTER:
            expect(footer).to_contain_text(part)
        expect(footer).to_be_visible()
    expect(footer.get_by_role("link", name="support@copperline.example")).to_have_attribute(
        "href", "mailto:support@copperline.example"
    )
    # Phone: one line above the bottom tabs everywhere; the full details at the end of More
    # and of the Portfolio tab (after Orders & alerts).
    phone = phone_visitor.open()
    note = phone.get_by_role("complementary", name="Demo notice")
    for view in ("markets", "trade", "copper"):
        phone.locator(f'.tabbar button[data-view="{view}"]').click()
        expect(note).to_have_text("Simulated trading · not investment advice")
        expect(note).to_be_in_viewport()
        expect(phone.get_by_role("contentinfo")).to_be_hidden()
    for view in ("more", "portfolio"):
        phone.locator(f'.tabbar button[data-view="{view}"]').click()
        details = phone.get_by_role("contentinfo")
        details.scroll_into_view_if_needed()
        for part in FOOTER:
            expect(details).to_contain_text(part)
        expect(details).to_be_visible()


def test_logo_favicon_and_app_icons(visitor):
    page = visitor.open()
    brand = page.get_by_role("heading", level=1)
    expect(brand).to_have_text("Copperline")
    expect(brand.locator("svg.logo-mark")).to_be_visible()
    for path in (
        "/favicon.svg",
        "/icons/apple-touch-icon.png",
        "/icons/icon-192.png",
        "/icons/icon-512.png",
        "/manifest.webmanifest",
    ):
        res = page.request.get(path)
        assert res.status == 200, path
    manifest = page.request.get("/manifest.webmanifest").json()
    assert manifest["short_name"] == "Copperline"
    assert page.locator('link[rel="icon"][href="/favicon.svg"]').count() == 1


def test_skip_link_moves_focus_to_the_main_content(visitor):
    page = visitor.open()
    page.reload()  # the first Tab on a fresh page
    expect(page.locator("#watchlist .watch-row").first).to_be_visible()
    page.keyboard.press("Tab")
    skip = page.get_by_role("link", name="Skip to main content")
    expect(skip).to_be_focused()
    expect(skip).to_be_in_viewport()
    page.keyboard.press("Enter")
    expect(page.locator("#main")).to_be_focused()
    expect(page.locator("#watchlist")).to_be_visible()  # still on the Trade screen


def test_phone_bottom_tabs_and_more(phone_visitor):
    page = phone_visitor.open()
    tabbar = page.get_by_role("navigation", name="Sections")
    expect(tabbar.get_by_role("button")).to_have_count(5)
    expect(page.get_by_role("navigation", name="Main")).to_be_hidden()
    tabbar.get_by_role("button", name="More").click()
    more = page.locator("#more")
    expect(more.get_by_role("link", name=re.compile("Analytics"))).to_contain_text("My performance")
    expect(more.get_by_role("link", name=re.compile("Help"))).to_contain_text("cases, callbacks")
    expect(more.locator(".theme-toggle")).to_be_visible()
    more.get_by_role("link", name=re.compile("Help")).click()
    expect(page.locator("#help-page")).to_be_visible()
    expect(tabbar.get_by_role("button", name="More")).to_have_attribute("aria-current", "page")
    tabbar.get_by_role("button", name="More").click()
    more.locator(".theme-toggle").click()
    assert theme(page) == "light"
    more.get_by_role("button", name="Take the tour").click()
    expect(page.get_by_role("dialog", name="Watchlist")).to_be_visible()
    page.get_by_role("button", name="Skip tour").click()
    assert page.evaluate("document.documentElement.scrollWidth") <= PHONE["width"]
    assert phone_visitor.errors == []
