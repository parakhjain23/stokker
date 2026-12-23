"""Indian equity charges and slippage, per order. Same formulas and numbers as tradelab's config/costs.yaml
(read 2026-12-23). Verify against a current contract note: these change in budgets.
"""
import math

DELIVERY = {
    "stt_pct": 0.1,            # each side
    "stamp_buy_pct": 0.015,
    "exchange_pct": 0.00297,   # each side
    "sebi_pct": 0.0001,        # each side
    "brokerage_pct": 0.1,      # per order, capped below
    "brokerage_cap": 20,       # rupees per order
    "gst_pct": 18,             # on brokerage + exchange + SEBI + DP charge
    "dp_charge_sell": 20,      # rupees per stock per sell day, before GST
}
INTRADAY = {**DELIVERY, "stt_pct": 0.025, "stamp_buy_pct": 0.003, "dp_charge_sell": 0}  # STT on the sell side only
SLIPPAGE_BASE_PCT = 0.05
SLIPPAGE_IMPACT_PCT = 0.10     # x sqrt(order value / median daily traded value)


def charges(side: str, value: float, c: dict = DELIVERY) -> float:
    """Rupees charged on one order of `value` rupees. side: 'buy' or 'sell'."""
    stt = 0.0 if c is INTRADAY and side == "buy" else value * c["stt_pct"] / 100
    stamp = value * c["stamp_buy_pct"] / 100 if side == "buy" else 0.0
    exchange = value * c["exchange_pct"] / 100
    sebi = value * c["sebi_pct"] / 100
    brokerage = min(value * c["brokerage_pct"] / 100, c["brokerage_cap"])
    dp = c["dp_charge_sell"] if side == "sell" else 0.0
    gst = (brokerage + exchange + sebi + dp) * c["gst_pct"] / 100
    return stt + stamp + exchange + sebi + brokerage + gst + dp


def slippage(value: float, median_turnover: float | None) -> float:
    """Fraction of the price lost to the market on one order. Unknown turnover is treated as a full day's worth."""
    impact = math.sqrt(value / median_turnover) if median_turnover and median_turnover > 0 else 1.0
    return (SLIPPAGE_BASE_PCT + SLIPPAGE_IMPACT_PCT * impact) / 100


def round_trip(value: float, median_turnover: float, c: dict = DELIVERY) -> float:
    """Charges and slippage of buying then selling `value` rupees of a stock, as a fraction of `value`."""
    return (charges("buy", value, c) + charges("sell", value, c)) / value + 2 * slippage(value, median_turnover)
