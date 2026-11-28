"""Help & support content: the (fictional) contact details, the support team with what each
person handles, case topics and how they're routed, and the help articles.

The Help screen and the Copperline Support agent read the same content from here, so the agent
can't name the wrong person or invent a phone number: every name, number and article it may
use is in this file (docs/BUILD_PLAN.md, "Features" and "Support team (fictional)").
"""

COMPANY = "Copperline Markets, Inc."
ADDRESS = "1400 Larkspur Avenue, Suite 610, Charlotte, NC 28202"
MAIN_LINE = "(704) 555-0140"
SUPPORT_PHONE = "(704) 555-0188"
SUPPORT_HOURS = "Mon–Fri 8 am–8 pm ET, Sat 9 am–1 pm ET"
SUPPORT_EMAIL = "support@copperline.example"

CONTACT = {
    "company": COMPANY,
    "fictional": True,
    "address": ADDRESS,
    "main_line": MAIN_LINE,
    "support_phone": SUPPORT_PHONE,
    "support_hours": SUPPORT_HOURS,
    "support_email": SUPPORT_EMAIL,
}

# The four fictional staff (the plan's "Support team" table).
TEAM = (
    {
        "key": "escalations",
        "name": "Dana Whitfield",
        "role": "Head of Client Support",
        "handles": "Escalations and feedback",
    },
    {
        "key": "orders",
        "name": "Marcus Bell",
        "role": "Senior Support Specialist",
        "handles": "Orders, alerts and portfolio questions",
    },
    {
        "key": "app",
        "name": "Priya Raman",
        "role": "Support Specialist",
        "handles": "App problems, accessibility, phone and tablet",
    },
    {
        "key": "learning",
        "name": "Tomás Ortega",
        "role": "Learning Coach",
        "handles": "Trading basics and practice sessions",
    },
)
TEAM_BY_KEY = {m["key"]: m for m in TEAM}
TEAM_NAMES = tuple(m["name"] for m in TEAM)

# Case and callback topics, each routed to the team member who handles it.
TOPICS = {
    "Orders and alerts": "orders",
    "Portfolio": "orders",
    "App problem": "app",
    "Accessibility": "app",
    "Phone and tablet": "app",
    "Trading basics": "learning",
    "Practice session": "learning",
    "Feedback": "escalations",
    "Something else": "escalations",
}


def owner(topic: str) -> dict:
    """The team member who handles a topic (anything unknown goes to escalations)."""
    return TEAM_BY_KEY[TOPICS.get(topic, "escalations")]


ARTICLES = (
    {
        "id": "getting-started",
        "title": "Getting started",
        "body": (
            "Copperline is a practice simulator: you start with $10,000 of virtual money, and "
            "every price is simulated. Pick a stock in the watchlist to see its chart, then use "
            "the order ticket to buy or sell by shares or by dollars. Your positions, cash and "
            "profit or loss update as simulated prices move. Nothing here is investment advice, "
            "and no real accounts or orders are involved.",
            "Take the tour (Tour in the top bar, or More on a phone) for a quick look at the "
            "watchlist, the order ticket and Copper.",
        ),
    },
    {
        "id": "order-types",
        "title": "Order types",
        "body": (
            "A market order fills straight away at the current simulated price. A limit order "
            "waits for a better price: a buy limit below the current price, a sell limit above "
            "it. A stop order waits until the price reaches your stop, then fills there; a sell "
            "stop below the price is often used to limit a loss. A stop-limit order becomes a "
            "limit order once its stop is reached.",
            "Choose the order type in the order ticket. Open orders appear under Orders & alerts, "
            "where you can cancel them. Trailing stops aren't available.",
        ),
    },
    {
        "id": "alerts",
        "title": "Price alerts",
        "body": (
            "To set a price alert, open Orders & alerts, enter a ticker, choose Above or Below, "
            "enter the price and select Add alert. You can also ask Copper to set one up as a "
            "card for you to approve.",
            "An alert triggers once, with a message on screen and for screen readers. Alerts "
            "never trade. Delete an alert from the same list.",
        ),
    },
    {
        "id": "analytics",
        "title": "Reading your analytics",
        "body": (
            "Analytics shows your performance against a simulated benchmark (VOO), your "
            "allocation by holding and by sector with a concentration level, realised and "
            "unrealised profit or loss, trading stats such as win rate and largest drawdown, "
            "and how Copper's trades compare with yours.",
            "Every figure is worked out by the Copperline server from your simulated trades. "
            "Each chart has a data table for screen readers, and you can export your trade "
            "history as a CSV file.",
        ),
    },
    {
        "id": "reset",
        "title": "Resetting your portfolio",
        "body": (
            "To reset, select Reset portfolio in the top bar (More on a phone), then confirm in "
            "the dialog. Your portfolio goes back to $10,000 of virtual cash with the default "
            "watchlist; positions, open orders, alerts and order history are cleared.",
            "Nobody can reset it for you, including the support team and Copperline Support. "
            "The limit of 40 trades an hour keeps counting after a reset.",
        ),
    },
    {
        "id": "accessibility",
        "title": "Accessibility",
        "body": (
            "Copperline works with a keyboard and screen readers: there's a skip link, every "
            "chart has a text alternative or data table, and price changes are shown with words "
            "and arrows, not colour alone. Night and day mode both meet contrast guidelines, and "
            "reduced motion is respected.",
            "Priya Raman looks after accessibility questions. Open a case with the topic "
            "Accessibility, or call client support.",
        ),
    },
    {
        "id": "copper",
        "title": "How Copper works",
        "body": (
            "Copper, the AI assistant on the Trade screen, answers questions about your "
            "portfolio from the server's figures and sets up order cards. Nothing changes until "
            "you approve a card; Edit opens it in the order ticket and Decline changes nothing.",
            "Auto-execute is off by default. When you turn it on, Copper can carry out market "
            "orders up to $2,500 each, at most 3 per message, after the Risk check; everything "
            "else still waits for you. Every reply has a Details link, 'Why did Copper do "
            "that?', showing what Copper was given, the AI call, the checks and what changed.",
        ),
    },
)
ARTICLES_BY_ID = {a["id"]: a for a in ARTICLES}
