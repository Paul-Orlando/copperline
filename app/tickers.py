"""The tradeable tickers: real US stocks and ETFs with their company names.

Only these symbols can be priced, traded or watched; anything else is refused. The names are
real, but every price is simulated and labelled SIM everywhere.
"""

from dataclasses import dataclass

# Annualised volatility by sector, used by the price simulator (daily moves are about this
# divided by 16: 0.35 gives a typical day of 1-3%). Market events (phase 6) add bigger moves.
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
    """A tradeable stock or fund: symbol, real company name, sector, start price, volatility."""

    symbol: str
    name: str
    sector: str
    start_price: float
    volatility: float


def _ticker(
    symbol: str, name: str, sector: str, start_price: float, volatility: float | None = None
) -> Ticker:
    """Build one Ticker (keeps the list below readable)."""
    return Ticker(symbol, name, sector, start_price, volatility or SECTOR_VOLATILITY[sector])


TICKERS: dict[str, Ticker] = {
    t.symbol: t
    for t in [
        _ticker("AAPL", "Apple Inc.", "Technology", 190.00),
        _ticker("MSFT", "Microsoft Corporation", "Technology", 420.00),
        _ticker("NVDA", "NVIDIA Corporation", "Technology", 800.00, 0.45),
        _ticker("AMD", "Advanced Micro Devices, Inc.", "Technology", 160.00, 0.45),
        _ticker("INTC", "Intel Corporation", "Technology", 35.00),
        _ticker("CRM", "Salesforce, Inc.", "Technology", 290.00),
        _ticker("ORCL", "Oracle Corporation", "Technology", 140.00),
        _ticker("GOOGL", "Alphabet Inc. Class A", "Communication", 175.00),
        _ticker("META", "Meta Platforms, Inc.", "Communication", 500.00, 0.40),
        _ticker("NFLX", "Netflix, Inc.", "Communication", 650.00, 0.38),
        _ticker("DIS", "The Walt Disney Company", "Communication", 110.00),
        _ticker("AMZN", "Amazon.com, Inc.", "Consumer Discretionary", 185.00),
        _ticker("TSLA", "Tesla, Inc.", "Consumer Discretionary", 250.00, 0.50),
        _ticker("NKE", "NIKE, Inc.", "Consumer Discretionary", 95.00),
        _ticker("F", "Ford Motor Company", "Consumer Discretionary", 12.00),
        _ticker("JPM", "JPMorgan Chase & Co.", "Financials", 195.00),
        _ticker("BAC", "Bank of America Corporation", "Financials", 40.00),
        _ticker("V", "Visa Inc.", "Financials", 280.00),
        _ticker("MA", "Mastercard Incorporated", "Financials", 470.00),
        _ticker("PYPL", "PayPal Holdings, Inc.", "Financials", 65.00, 0.38),
        _ticker("JNJ", "Johnson & Johnson", "Health Care", 155.00),
        _ticker("PFE", "Pfizer Inc.", "Health Care", 28.00),
        _ticker("UNH", "UnitedHealth Group Incorporated", "Health Care", 520.00),
        _ticker("KO", "The Coca-Cola Company", "Consumer Staples", 62.00),
        _ticker("PEP", "PepsiCo, Inc.", "Consumer Staples", 170.00),
        _ticker("WMT", "Walmart Inc.", "Consumer Staples", 68.00),
        _ticker("COST", "Costco Wholesale Corporation", "Consumer Staples", 850.00),
        _ticker("XOM", "Exxon Mobil Corporation", "Energy", 115.00),
        _ticker("BA", "The Boeing Company", "Industrials", 180.00),
        _ticker("VOO", "Vanguard S&P 500 ETF", "ETF", 480.00),
        _ticker("QQQ", "Invesco QQQ Trust", "ETF", 440.00),
    ]
}

DEFAULT_WATCHLIST = ("AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "TSLA", "JPM", "NFLX", "META", "VOO")


def normalize(raw: str) -> str:
    """A ticker in standard form: trimmed and upper-case."""
    return raw.strip().upper()


def is_tradeable(symbol: str) -> bool:
    """True if the ticker is on Copperline's list."""
    return normalize(symbol) in TICKERS


def unknown_ticker_message(raw: str) -> str:
    """Plain reason for refusing a ticker; echoes it only if it looks like a ticker."""
    symbol = normalize(raw)
    if symbol and len(symbol) <= 10 and symbol.replace(".", "").isalpha():
        return f"{symbol} isn't available in Copperline. Only the listed tickers can be traded."
    return "That ticker isn't available in Copperline. Only the listed tickers can be traded."
