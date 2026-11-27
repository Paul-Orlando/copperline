from decimal import Decimal

from app import metrics
from app.metrics import Holdings, Position

D = Decimal
EVAL_HOLDINGS = Holdings(
    cash=D("550"),
    positions=(
        Position("AAPL", D("10"), D("185")),
        Position("NVDA", D("5"), D("760")),
        Position("JPM", D("20"), D("190")),
    ),
)
PRICES = {"AAPL": D("190"), "NVDA": D("800"), "JPM": D("195")}


def test_eval_portfolio_figures():
    m = metrics.compute(EVAL_HOLDINGS, PRICES)
    assert m.cash == D("550.00")
    assert m.total_value == D("10350.00")
    assert m.positions_value == D("9800.00")
    assert m.unrealized_pnl == D("350.00")
    assert m.position("NVDA").weight_pct == D("38.65")
    assert m.position("JPM").weight_pct == D("37.68")
    assert m.position("AAPL").weight_pct == D("18.36")
    assert m.cash_weight_pct == D("5.31")


def test_eval_portfolio_position_pnl():
    m = metrics.compute(EVAL_HOLDINGS, PRICES)
    nvda = m.position("NVDA")
    assert nvda.value == D("4000.00")
    assert nvda.unrealized_pnl == D("200.00")
    assert nvda.unrealized_pnl_pct == D("5.26")
    assert m.position("JPM").unrealized_pnl_pct == D("2.63")
    assert m.position("AAPL").unrealized_pnl_pct == D("2.70")


def test_best_and_worst_ranked_by_percent_not_dollars():
    m = metrics.compute(EVAL_HOLDINGS, PRICES)
    # JPM gains $100 (+2.63%), AAPL $50 (+2.70%): by dollars AAPL would be worst.
    assert m.worst.ticker == "JPM"
    assert m.best.ticker == "NVDA"


def test_positions_sorted_by_value():
    m = metrics.compute(EVAL_HOLDINGS, PRICES)
    assert [p.ticker for p in m.positions] == ["NVDA", "JPM", "AAPL"]


def test_empty_portfolio():
    m = metrics.compute(Holdings(cash=D("10000")), PRICES)
    assert m.total_value == D("10000.00")
    assert m.cash_weight_pct == D("100.0")
    assert m.unrealized_pnl == D("0.00")
    assert m.unrealized_pnl_pct == D("0.0")
    assert m.best is None and m.worst is None
    assert m.positions == ()


def test_loss_is_negative():
    h = Holdings(cash=D("0"), positions=(Position("AAPL", D("2"), D("200")),))
    m = metrics.compute(h, PRICES)
    assert m.unrealized_pnl == D("-20.00")
    assert m.position("AAPL").unrealized_pnl_pct == D("-5.0")


def test_as_dict_is_json_ready():
    d = metrics.compute(EVAL_HOLDINGS, PRICES).as_dict()
    assert d["total_value"] == 10350.0
    assert d["worst"] == {"ticker": "JPM", "unrealized_pnl_pct": 2.63}
    assert {p["ticker"] for p in d["positions"]} == {"AAPL", "NVDA", "JPM"}
