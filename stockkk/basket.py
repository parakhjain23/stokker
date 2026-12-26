"""Monthly momentum basket: tradelab's FIP reference rule, ported as written there
(config/strategies/fip.yaml, packages/backtest/src/fip.ts, packages/data/src/asof.ts; read 2026-12-23).

Month-end: from the 300 most traded shares take the 100 with the highest 12-1 month return, hold the 30 that rose
most steadily, keep a holding while it stays in the top 45. Buy and sell at the next session's open with slippage
and Indian charges. When the Nifty 50 ends the month below its 200-day average, hold cash.

Differences from tradelab, all from the data we have: prices are Yahoo's (split-adjusted, no dead companies, so the
past looks better than it was), and there is no surveillance list to exclude stocks by.
ponytail: the paper basket is this same simulation replayed from BASKET["start"] on today's price history, not a
stored ledger; a later split re-fetch can move an old fill by rounding. Store the fills if real money ever follows it.
"""
import json
import logging
import math

import numpy as np
import pandas as pd

from stockkk import config, costs, db

log = logging.getLogger(__name__)
B = config.BASKET
RULE = (f"On the last trading day of each month: from the {B['universe']} most traded shares, take the {B['pool']} "
        f"that rose most over 12 months (skipping the last month), hold the {B['holdings']} that rose most steadily, "
        f"and keep a holding while it stays in the top {B['buffer']}. Trade at the next open. "
        f"If the Nifty 50 is below its {B['sma']}-day average, hold cash.")


def month_ends(idx: pd.DatetimeIndex) -> list[int]:
    """Row numbers of each month's last session that has a next session to trade on."""
    return [i for i in range(len(idx) - 1) if idx[i].month != idx[i + 1].month]


def features(prices, symbols, idx: pd.DatetimeIndex, rows: list[int]) -> dict:
    """Per stock, as known at the close of each row in `rows`: median traded value over 126 sessions, the 12-1 month
    return, and information discreteness (share of down days minus share of up days over those 11 months, signed
    by the return; lower = a steadier climb). NaN where the stock does not qualify that day."""
    symbols = sorted(symbols)
    out = {k: np.full((len(rows), len(symbols)), np.nan) for k in ("med", "ret", "idv")}
    window = lambda x: x.rolling(231, min_periods=1).sum().shift(21)  # noqa: E731 - sessions 21..251 back
    for j, s in enumerate(symbols):
        p = prices[s]
        if len(p) < 253:
            continue
        c = p["close"].reindex(idx)
        med = (p["close"] * p["volume"]).reindex(idx).rolling(126, min_periods=B["min_sessions"]).median()
        ret = c.ffill().shift(21) / c.ffill(limit=10).shift(252) - 1
        r = p["close"].pct_change().reindex(idx)
        n = window(r.notna().astype(float))
        idv = np.sign(ret) * (window((r < 0).astype(float)) - window((r > 0).astype(float))) / n.where(n > 0)
        ok = (c.notna() & med.notna() & ret.notna() & idv.notna()).to_numpy()[rows]  # must have traded that day
        for k, x in (("med", med), ("ret", ret), ("idv", idv)):
            out[k][:, j] = np.where(ok, x.to_numpy()[rows], np.nan)
    return {"symbols": symbols, "rows": {r: k for k, r in enumerate(rows)}, **out}


def day_shares(close: pd.Series, idx: pd.DatetimeIndex) -> dict:
    """For the page: the latest close, and the share of up and down days in the window the steadiness score uses
    (sessions 21 to 251 back, as in features())."""
    r = close.pct_change().reindex(idx).iloc[-252:-21].dropna()
    return {"last": round(float(close.iloc[-1]), 2), "up_days_pct": round(float((r > 0).mean() * 100), 1),
            "down_days_pct": round(float((r < 0).mean() * 100), 1)}


def select(f: dict, row: int, held: list[str]) -> dict:
    """The basket at one month-end. Pure: the same features and holdings give the same answer."""
    k = f["rows"][row]
    df = pd.DataFrame({"med": f["med"][k], "ret": f["ret"][k], "idv": f["idv"][k]}, index=f["symbols"]).dropna()
    uni = df.sort_values("med", ascending=False, kind="stable").head(B["universe"])
    pool = uni[uni.ret > 0].sort_index().sort_values("ret", ascending=False, kind="stable").head(B["pool"])
    smooth = pool.sort_index().sort_values("idv", kind="stable")
    rank = {s: i + 1 for i, s in enumerate(smooth.index)}
    kept = [h for h in held if rank.get(h, math.inf) <= B["buffer"]][:B["holdings"]]
    picked = kept + [s for s in smooth.index if s not in kept][:B["holdings"] - len(kept)]
    return {"picked": picked, "kept": kept, "rank": rank, "med": uni.med.to_dict(), "smooth": smooth,
            "universe": len(uni), "pool": len(pool)}


def trend(nifty: pd.Series | None, day) -> tuple[bool, str]:
    last = None if nifty is None else nifty[:day].tail(B["sma"])
    if last is None or len(last) < B["sma"]:
        return True, "not enough Nifty history; trend treated as up"
    return bool(last.iloc[-1] > last.mean()), f"Nifty 50 {last.iloc[-1]:,.0f} vs its {B['sma']}-day average {last.mean():,.0f}"


def run(prices, f: dict, idx: pd.DatetimeIndex, nifty: pd.Series | None, start=None) -> dict:
    """Trade the rule day by day from `start` (default: as early as the data allows). Returns nav, trades, holdings."""
    signal_by_exec = {i + 1: i for i in month_ends(idx) if i >= 253 and i in f["rows"]
                      and (start is None or idx[i] >= pd.Timestamp(start))}
    cash, pos, pending, trades, nav, rebalances = float(B["capital"]), {}, set(), [], [], []
    off = written_off = 0
    cache = {}

    def bar(s, t):  # open, high, low, close, volume on session t; NaN when the stock did not trade
        if s not in cache:
            cache[s] = prices[s][["open", "high", "low", "close", "volume"]].reindex(idx).to_numpy(float)
        return cache[s][t]

    tradable = lambda b: not np.isnan(b[3]) and b[4] > 0 and not (b[0] == b[1] == b[2])  # noqa: E731
    worth = lambda: cash + sum(p["qty"] * p["last"] for p in pos.values())  # noqa: E731
    day = lambda t: str(idx[t].date())  # noqa: E731

    for t in range(min(signal_by_exec, default=len(idx)), len(idx)):
        sel = on = None
        if t in signal_by_exec:
            sel = select(f, signal_by_exec[t], list(pos))
            on, note = trend(nifty, idx[signal_by_exec[t]])
            off += not on
            target = sel["picked"] if on else []
            pending = {s for s in pos if s not in target}
        for s in sorted(pending):  # exits first: they free the cash
            b, p = bar(s, t), pos[s]
            if tradable(b):
                price = max(b[2], b[0] * (1 - costs.slippage(p["qty"] * b[0], None)))
                fee = costs.charges("sell", p["qty"] * price)
                cash += p["qty"] * price - fee
                trades.append({"date": day(t), "symbol": s, "side": "sell", "qty": p["qty"], "price": round(price, 2),
                               "charges": round(fee, 2), "pnl_pct": round((price / p["price"] - 1) * 100, 2)})
                del pos[s]
                pending.discard(s)
        total = worth()  # what is known at the open: cash after the exits, holdings at their previous close
        for s, p in list(pos.items()):
            b = bar(s, t)
            if not np.isnan(b[3]):
                p["last"], p["missing"] = b[3], 0
            else:
                p["missing"] += 1
                if p["missing"] >= 10:  # stopped trading: written off at its last price
                    cash += p["qty"] * p["last"]
                    written_off += 1
                    trades.append({"date": day(t), "symbol": s, "side": "written off", "qty": p["qty"],
                                   "price": round(p["last"], 2), "charges": 0.0,
                                   "pnl_pct": round((p["last"] / p["price"] - 1) * 100, 2)})
                    del pos[s]
                    pending.discard(s)
        if sel is not None:
            skipped = []
            for s in sel["picked"] if on else []:
                if s in pos:
                    continue
                b, med = bar(s, t), sel["med"][s]
                budget = min(total / B["holdings"], med * B["participation"], cash * 0.995)
                price = min(b[1], b[0] * (1 + costs.slippage(budget, med))) if tradable(b) else math.nan
                qty = math.floor(budget / price) if price > 0 else 0
                fee = costs.charges("buy", qty * price) if qty > 0 else 0.0
                if qty <= 0 or qty * price + fee > cash:
                    skipped.append(s)
                    continue
                cash -= qty * price + fee
                pos[s] = {"qty": qty, "price": price, "bought": day(t), "last": b[3], "missing": 0}
                trades.append({"date": day(t), "symbol": s, "side": "buy", "qty": qty, "price": round(price, 2),
                               "charges": round(fee, 2), "pnl_pct": None})
            rebalances.append({"signal": day(signal_by_exec[t]), "traded": day(t), "trend_up": on, "note": note,
                               "held": sorted(pos), "skipped": skipped})
        nav.append((idx[t], worth(), cash))
    return {"nav": nav, "trades": trades, "rebalances": rebalances, "months_in_cash": off, "written_off": written_off,
            "cash": cash, "holdings": [{"symbol": s, "qty": p["qty"], "bought": p["bought"], "price": round(p["price"], 2),
                                        "last": round(p["last"], 2), "value": round(p["qty"] * p["last"]),
                                        "pnl_pct": round((p["last"] / p["price"] - 1) * 100, 2)}
                                       for s, p in sorted(pos.items())]}


def summary(res: dict, nifty: pd.Series | None) -> dict | None:
    """Growth a year, worst fall and year-by-year results against the Nifty 50 (price only), after charges."""
    if len(res["nav"]) < 2:
        return None
    v = pd.Series([n[1] for n in res["nav"]], index=[n[0] for n in res["nav"]])
    years = max((v.index[-1] - v.index[0]).days, 1) / 365.25  # calendar years: India has about 247 sessions a year
    r = v.pct_change().dropna()
    grow = lambda s: (s.iloc[-1] / s.iloc[0]) ** (1 / years) - 1  # noqa: E731
    fall = lambda s: float((s / s.cummax() - 1).min())  # noqa: E731
    out = {"from": str(v.index[0].date()), "to": str(v.index[-1].date()), "years": round(years, 1),
           "growth_pct": round(((v.iloc[-1] / B["capital"]) ** (1 / years) - 1) * 100, 1),
           "worst_fall_pct": round(fall(v) * 100, 1), "sharpe": round(r.mean() / r.std() * math.sqrt(252), 2) if r.std() else 0,
           "final": round(v.iloc[-1]), "trades": len(res["trades"]), "charges": round(sum(t["charges"] for t in res["trades"])),
           "months": len(res["rebalances"]), "months_in_cash": res["months_in_cash"], "written_off": res["written_off"]}
    n = None if nifty is None else nifty.reindex(v.index).ffill().bfill()
    if n is not None and n.notna().all():
        out |= {"nifty_growth_pct": round(grow(n) * 100, 1), "nifty_worst_fall_pct": round(fall(n) * 100, 1)}
        both = pd.DataFrame({"basket": v, "nifty": n})
        ends = both.groupby(both.index.year).last()
        yearly = (ends / ends.shift(1).fillna(both.iloc[0]) - 1) * 100
        out["yearly"] = [{"year": int(y), "basket_pct": round(row.basket, 1), "nifty_pct": round(row.nifty, 1)}
                         for y, row in yearly.iterrows()]
        if years > 4:  # the newest 2 years on their own: the long average hides a weak recent stretch
            new = both[both.index >= both.index[-1] - pd.DateOffset(years=2)]
            out["recent"] = {"from": str(new.index[0].date()), "to": str(new.index[-1].date()),
                             **{f"{k}growth_pct": round(((new[c].iloc[-1] / new[c].iloc[0]) ** 0.5 - 1) * 100, 1)
                                for k, c in (("", "basket"), ("nifty_", "nifty"))},
                             "worst_fall_pct": round(fall(new.basket) * 100, 1)}
        monthly = both.groupby([both.index.year, both.index.month]).last()
        out["curve"] = [{"month": f"{y}-{m:02d}", "basket": round(row.basket), "nifty": round(row.nifty / n.iloc[0] * B["capital"])}
                        for (y, m), row in monthly.iterrows()]
    return out


def refresh(con, frames) -> str:
    """Rebuild the basket page's data: the rule on all history (the track record), the paper basket since
    BASKET['start'], today's ranking, and tomorrow's orders on a month's last session."""
    idx, prices = frames.idx, frames.prices
    last = len(idx) - 1
    f = features(prices, frames.symbols, idx, sorted({*month_ends(idx), last}))
    nifty = prices["^NSEI"]["close"] if "^NSEI" in prices else None
    paper = run(prices, f, idx, nifty, start=B["start"])
    today = select(f, last, [h["symbol"] for h in paper["holdings"]])
    up, note = trend(nifty, idx[last])
    ranking = [{"rank": today["rank"][s], "symbol": s, "ret_12_1_pct": round(row.ret * 100, 1),
                "smoothness": round(row.idv, 3), "traded_cr": round(row.med / 1e7, 1), "in_basket": s in today["picked"],
                **day_shares(prices[s]["close"], idx)}
               for s, row in today["smooth"].head(B["buffer"]).iterrows()]
    held = {h["symbol"] for h in paper["holdings"]}
    month_end = (idx[last] + pd.offsets.BDay()).month != idx[last].month  # ponytail: no holiday calendar; a holiday on
    target = set(today["picked"]) if up else set()                        # the month's last weekday hides the preview only
    orders = {"buy": sorted(target - held), "sell": sorted(held - target), "keep": sorted(held & target)} if month_end else None
    payload = {"as_of": str(idx[last].date()), "rule": RULE, "start": B["start"], "capital": B["capital"],
               "trend_up": up, "trend_note": note, "universe": today["universe"], "pool": today["pool"],
               "ranking": ranking, "orders": orders, "history": summary(run(prices, f, idx, nifty), nifty),
               "paper": {"value": round(paper["cash"] + sum(h["value"] for h in paper["holdings"])), "cash": round(paper["cash"]),
                         "holdings": paper["holdings"], "trades": paper["trades"][-200:], "rebalances": paper["rebalances"][-24:],
                         "result": summary(paper, nifty)}}
    db.set_meta(con, "basket", json.dumps(payload, default=str))
    h = payload["history"]
    return f"{len(paper['holdings'])} held" + (f", history {h['growth_pct']:+.1f}%/yr vs Nifty {h.get('nifty_growth_pct')}%" if h else "")
