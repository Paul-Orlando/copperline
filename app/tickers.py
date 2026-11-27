"""The tradeable tickers.

Only these symbols can be priced, traded or watched; anything else is refused. Prices are
simulated (labelled SIM everywhere), so only the symbol and sector are kept, no company names.
"""

from dataclasses import dataclass

# Annualised volatility by sector, used by the price simulator.
SECTOR_VOLATILITY = {
    "Technology": 0.35,
    "Communication": 0.32,
    "Consumer Discretionary": 0.34,
    "Consumer Staples": 0.16,
    "Financials": 0.25,
    "Health Care": 0.20,
    "Energy": 0.28,
    "Industrials": 0.30,
    "ETF": 0.15,
}


@dataclass(frozen=True)
class Ticker:
    symbol: str
    sector: str
    start_price: float
    volatility: float


def _ticker(symbol: str, sector: str, start_price: float, volatility: float | None = None):
    return Ticker(symbol, sector, start_price, volatility or SECTOR_VOLATILITY[sector])


TICKERS: dict[str, Ticker] = {
    t.symbol: t
    for t in [
        _ticker("AAPL", "Technology", 190.00),
        _ticker("MSFT", "Technology", 420.00),
        _ticker("NVDA", "Technology", 800.00, 0.50),
        _ticker("AMD", "Technology", 160.00, 0.48),
        _ticker("INTC", "Technology", 35.00),
        _ticker("CRM", "Technology", 290.00),
        _ticker("ORCL", "Technology", 140.00),
        _ticker("GOOGL", "Communication", 175.00),
        _ticker("META", "Communication", 500.00, 0.40),
        _ticker("NFLX", "Communication", 650.00, 0.38),
        _ticker("DIS", "Communication", 110.00),
        _ticker("AMZN", "Consumer Discretionary", 185.00),
        _ticker("TSLA", "Consumer Discretionary", 250.00, 0.55),
        _ticker("NKE", "Consumer Discretionary", 95.00),
        _ticker("F", "Consumer Discretionary", 12.00),
        _ticker("JPM", "Financials", 195.00),
        _ticker("BAC", "Financials", 40.00),
        _ticker("V", "Financials", 280.00),
        _ticker("MA", "Financials", 470.00),
        _ticker("PYPL", "Financials", 65.00, 0.38),
        _ticker("JNJ", "Health Care", 155.00),
        _ticker("PFE", "Health Care", 28.00),
        _ticker("UNH", "Health Care", 520.00),
        _ticker("KO", "Consumer Staples", 62.00),
        _ticker("PEP", "Consumer Staples", 170.00),
        _ticker("WMT", "Consumer Staples", 68.00),
        _ticker("COST", "Consumer Staples", 850.00),
        _ticker("XOM", "Energy", 115.00),
        _ticker("BA", "Industrials", 180.00),
        _ticker("VOO", "ETF", 480.00),
        _ticker("QQQ", "ETF", 440.00),
    ]
}

DEFAULT_WATCHLIST = ("AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "TSLA", "JPM", "NFLX", "META", "VOO")


def normalize(raw: str) -> str:
    return raw.strip().upper()


def is_tradeable(symbol: str) -> bool:
    return normalize(symbol) in TICKERS


def unknown_ticker_message(raw: str) -> str:
    """Plain reason for refusing a ticker; echoes it only if it looks like a ticker."""
    symbol = normalize(raw)
    if symbol and len(symbol) <= 10 and symbol.replace(".", "").isalpha():
        return f"{symbol} isn't available in Copperline. Only the listed tickers can be traded."
    return "That ticker isn't available in Copperline. Only the listed tickers can be traded."
