"""Which features are built. The evaluation skips questions whose feature isn't built yet.

Each phase adds its tags here when the feature lands, with tests.
"""

ALL = (
    "none",
    "order_cards",
    "auto_execute",
    "orders_alerts",
    "support_agent",
    "analytics",
    "market_events",
)

# order_cards: agents return proposals (trade and watchlist cards with a Risk pre-check), which
# is what the evaluation grades. The Approve / Decline screen arrives in phase 5.
BUILT = frozenset({"none", "order_cards"})


def is_built(tag: str) -> bool:
    if tag not in ALL:
        raise ValueError(f"Unknown feature tag: {tag}")
    return tag in BUILT
