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
# is what the evaluation grades; visitors approve or decline them in the Copper panel.
# auto_execute: the per-visitor switch, with its caps (phase 5).
# orders_alerts: limit, stop and stop-limit orders, alerts and cancels, as cards (phase 6).
# market_events: simulated events with fictional headlines, in Copper's context (phase 6).
# analytics: My performance and Copper's analytics summary (phase 8).
# support_agent: Copperline Support, cases, callbacks and the Help screen (phase 9).
BUILT = frozenset(
    {
        "none",
        "order_cards",
        "auto_execute",
        "orders_alerts",
        "market_events",
        "analytics",
        "support_agent",
    }
)


def is_built(tag: str) -> bool:
    """True if a feature is built (the evaluation skips questions that need one that isn't)."""
    if tag not in ALL:
        raise ValueError(f"Unknown feature tag: {tag}")
    return tag in BUILT
