import numpy as np
import pandas as pd
import pytest

from stockkk import basket, costs, engine

B = basket.B


def test_charges_match_tradelabs_worked_example():
    assert costs.charges("buy", 100_000) == pytest.approx(100 + 15 + 2.97 + 0.1 + 20 + (20 + 2.97 + 0.1) * 0.18)
    assert costs.charges("sell", 100_000) == pytest.approx(100 + 2.97 + 0.1 + 20 + 20 + (20 + 2.97 + 0.1 + 20) * 0.18)
    assert costs.charges("buy", 100_000, costs.INTRADAY) < costs.charges("sell", 100_000, costs.INTRADAY)  # no buy STT
    assert costs.slippage(1e5, None) == pytest.approx(0.0015) and costs.slippage(1e5, 1e7) == pytest.approx(0.0006)
    assert costs.round_trip(10_000, 1e7) > costs.round_trip(100_000, 1e7)  # fixed charges weigh on a small trade


def _features(n):
    """n stocks: A000 has the highest turnover and return, and the least steady rise; the last has the reverse."""
    syms = [f"A{i:03d}" for i in range(n)]
    return {"symbols": syms, "rows": {0: 0}, "med": np.array([[1e9 - i for i in range(n)]]),
            "ret": np.array([[1.0 - i / 1000 for i in range(n)]]), "idv": np.array([[-i / 1000 for i in range(n)]])}


def test_select_takes_the_steadiest_of_the_strongest_and_keeps_holdings_inside_the_buffer():
    f = _features(400)
    s = basket.select(f, 0, [])
    assert (s["universe"], s["pool"]) == (B["universe"], B["pool"])
    assert s["picked"] == [f"A{i:03d}" for i in range(99, 69, -1)]  # pool = A000..A099; steadiest first
    assert s["rank"]["A099"] == 1 and "A100" not in s["rank"] and "A300" not in s["med"]
    kept = basket.select(f, 0, ["A055", "A054", "A000"])  # ranks 45, 46 and 100
    assert kept["kept"] == ["A055"] and kept["picked"][0] == "A055" and len(kept["picked"]) == B["holdings"]
    f["ret"][0, 99] = -0.1  # a falling stock never enters the pool
    assert "A099" not in basket.select(f, 0, [])["picked"]


def _world(nifty_drift):
    idx = pd.bdate_range("2024-01-01", periods=520)
    rng = np.random.default_rng(1)
    prices = {}
    for i in range(40):
        c = 100 * np.exp(np.cumsum(rng.normal(0.001 + i * 2e-5, 0.01, len(idx))))
        prices[f"S{i:02d}"] = pd.DataFrame({"open": c, "high": c * 1.01, "low": c * 0.99, "close": c, "volume": 1e6}, idx)
    n = 20000 * np.exp(np.cumsum(np.full(len(idx), nifty_drift)))
    return idx, prices, pd.Series(n, idx)


def test_run_buys_at_the_next_open_pays_charges_and_goes_to_cash_when_the_trend_turns_down():
    idx, prices, nifty = _world(0.0005)
    rows = basket.month_ends(idx)
    f = basket.features(prices, prices, idx, rows)
    res = basket.run(prices, f, idx, nifty)
    first = res["rebalances"][0]
    assert first["trend_up"] and len(first["held"]) == B["holdings"]
    assert idx[idx.get_loc(first["signal"]) + 1] == pd.Timestamp(first["traded"])  # trades the session after the signal
    buy = res["trades"][0]
    assert buy["side"] == "buy" and buy["price"] > prices[buy["symbol"]].open[buy["date"]] and buy["charges"] > 0
    assert res["nav"][0][1] < B["capital"]  # charges and slippage are paid on day one
    assert basket.summary(res, nifty)["trades"] == len(res["trades"])

    falling = basket.run(prices, f, idx, pd.Series(nifty.to_numpy()[::-1].copy(), idx))
    assert not falling["rebalances"][-1]["trend_up"] and falling["holdings"] == [] and falling["months_in_cash"] > 0
    assert falling["nav"][-1][1] == pytest.approx(falling["cash"])

    late = basket.run(prices, f, idx, nifty, start=idx[-1] + pd.Timedelta(days=1))  # paper basket before its first month-end
    assert late["nav"] == [] and late["cash"] == B["capital"] and basket.summary(late, nifty) is None


def test_market_mode_follows_tradelabs_order():
    row = lambda **k: pd.Series({"trend_on": True, "above200": 0.5, "above50": 0.5, "highs": 9, "lows": 3, **k})  # noqa: E731
    assert engine.market_mode(row())[0] == "full"
    assert engine.market_mode(row(highs=3))[0] == "tired"
    assert engine.market_mode(row(above50=0.39, highs=3))[0] == "test small"
    assert engine.market_mode(row(above200=0.29, above50=0.39))[0] == "sit out"
    assert engine.market_mode(row(trend_on=False))[0] == "sit out"


def test_health_counts_families_and_weak_blocks_a_call():
    good = {"roe": 0.2, "revenue_growth": 0.15, "earnings_growth": 0.2, "debt_to_equity": 10}
    assert engine.health(good)[0] == "strong"
    assert engine.health({**good, "roe": 0.05, "revenue_growth": -0.1, "earnings_growth": -0.2})[0] == "weak"
    assert engine.health({**good, "debt_to_equity": 150})[0] == "ok"
    assert engine.health({"roe": 0.05, "debt_to_equity": 150, "sector": "Financial Services"})[0] == "unknown"  # lender
    assert engine.health({"roe": None})[0] == "unknown"


def test_day_shares_counts_the_same_window_as_the_steadiness_score():
    idx = pd.bdate_range("2024-01-01", periods=300)
    close = pd.Series(100.0 + np.arange(300), idx)  # up every day
    close.iloc[-10:] = 50  # the newest month is left out, so this drop must not count
    d = basket.day_shares(close, idx)
    assert d == {"last": 50.0, "up_days_pct": 100.0, "down_days_pct": 0.0}
