"""Daily research run: setups -> candidates -> Gemini -> recommendations or NO TRADE."""
import json
import logging

from collections.abc import Mapping

import numpy as np
import pandas as pd

from stockkk import ai, config, data, db, indicators, news, setups

log = logging.getLogger(__name__)


class Frames(Mapping):
    """symbol -> indicator frame, built on access, plus the cross-sectional columns every setup can use:
    liquid   traded over MIN_TRADED_VALUE a day on THAT day (20-day average), so the backtest only takes
             trades that could have been found at the time
    rs_rank  percentile of 3-month return vs Nifty among that day's liquid stocks
    mom_pos  1 = strongest: rank of 6- and 12-month volatility-adjusted return among that day's
             MOM_UNIVERSE most-traded stocks
    breadth  share of liquid stocks above their 200-day EMA, the market regime gauge
    ponytail: frames are recomputed on every iteration instead of held; ~2000 frames do not fit in 512MB.
    Still missing: stocks delisted before today (survivorship), which flatters every long strategy."""

    def __init__(self, prices: Mapping[str, pd.DataFrame], symbols):
        self.prices = prices
        nifty = prices.get("^NSEI")
        nret = nifty["close"].pct_change(63) if nifty is not None else None
        symbols = [s for s in symbols if s in prices]
        idx = pd.DatetimeIndex([])
        for s in symbols:
            idx = idx.union(prices[s].index)
        # float32, filled in place and ranked in place: four of these matrices are all the host's memory allows
        raw = {k: np.full((len(idx), len(symbols)), np.nan, np.float32) for k in ("rs", "tv", "m6", "m12")}
        above, count = np.zeros(len(idx)), np.zeros(len(idx))
        self.symbols = []
        for s in symbols:
            p = prices[s]
            if len(p) < 60:
                continue
            d = indicators.add_all(p)
            liq = (d["tv20"] >= config.MIN_TRADED_VALUE).to_numpy()
            if not liq.any():
                continue  # never liquid: no setup can fire on it
            j, pos = len(self.symbols), idx.get_indexer(d.index)
            # ffill: the index feed sometimes misses a session the stocks have; one such day must not blank the ranks
            for k, x in (("rs", d["ret63"] - (nret.reindex(d.index, method="ffill") if nret is not None else 0)),
                         ("tv", d["tv20"]), ("m6", d["mom6v"]), ("m12", d["mom12v"])):
                raw[k][pos, j] = np.where(liq, x.to_numpy(np.float32), np.nan)
            above[pos] += (d["close"] > d["ema200"]).to_numpy() & liq
            count[pos] += d["ret63"].notna().to_numpy() & liq
            self.symbols.append(s)
        n = len(self.symbols)
        rs, mom = raw["rs"][:, :n], raw["m6"][:, :n]
        for i in range(0, len(idx), 200):  # chunks: pandas ranks in float64
            rows = slice(i, i + 200)
            rs[rows] = pd.DataFrame(rs[rows]).rank(axis=1, pct=True)
            top = pd.DataFrame(raw["tv"][rows, :n]).rank(axis=1, ascending=False) <= config.MOM_UNIVERSE
            z = 0
            for k in ("m6", "m12"):  # z-score each measure across the day's universe, capped at 3, then add
                m = pd.DataFrame(raw[k][rows, :n]).where(top)
                z = z + m.sub(m.mean(axis=1), axis=0).div(m.std(axis=1), axis=0).clip(-3, 3)
            mom[rows] = z.rank(axis=1, ascending=False)
        self.rs_rank = pd.DataFrame(rs, index=idx, columns=self.symbols, copy=False)
        self.mom_pos = pd.DataFrame(mom, index=idx, columns=self.symbols, copy=False)
        self.breadth = pd.Series(above / count.clip(min=1), index=idx)
        self.breadth_sma = self.breadth.rolling(20).mean()

    def __getitem__(self, s: str) -> pd.DataFrame:
        if s not in self.rs_rank.columns:
            raise KeyError(s)
        d = indicators.add_all(self.prices[s])
        d["liquid"] = d["tv20"] >= config.MIN_TRADED_VALUE
        d["rs_rank"] = self.rs_rank[s].reindex(d.index)
        d["mom_pos"] = self.mom_pos[s].reindex(d.index)
        d["breadth"] = self.breadth.reindex(d.index)
        d["breadth_sma"] = self.breadth_sma.reindex(d.index)
        return d

    def __iter__(self):
        return iter(self.symbols)

    def __len__(self):
        return len(self.symbols)


def build_frames(prices: Mapping[str, pd.DataFrame], symbols) -> Mapping[str, pd.DataFrame]:
    return Frames(prices, symbols)


def regime(frames: dict) -> dict:
    d = next(iter(frames.values()))
    b, b_sma = float(d["breadth"].iloc[-1]), float(d["breadth_sma"].iloc[-1])
    on = b > config.BREADTH_MIN and b > b_sma
    return {"risk_on": on, "breadth_pct": round(b * 100, 1), "breadth_20d_avg_pct": round(b_sma * 100, 1),
            "note": ("RISK-ON: most stocks are in uptrends and breadth is improving; trend strategies active."
                     if on else f"RISK-OFF: only {b:.0%} of stocks are above their 200-day average"
                     f"{' and breadth is falling' if b <= b_sma else ''}. Trend strategies stand aside.")}


def latest_date(frames: dict[str, pd.DataFrame]):
    return max(d.index[-1] for d in frames.values())


def _pct(a, b):
    return None if not b else round((a / b - 1) * 100, 2)


def market_overview(prices: dict, frames: dict, uni: pd.DataFrame) -> dict:
    idx = {}
    for sym, name in config.INDICES.items():
        d = prices.get(sym)
        if d is None or len(d) < 6:
            idx[name] = {"status": "unavailable"}
            continue
        c = d["close"]
        idx[name] = {"close": round(c.iloc[-1], 2), "chg_1d_pct": _pct(c.iloc[-1], c.iloc[-2]),
                     "chg_5d_pct": _pct(c.iloc[-1], c.iloc[-6]), "as_of": str(d.index[-1].date())}
    idx["GIFT Nifty"] = {"status": "unavailable (not in free data)"}
    as_of = latest_date(frames)
    reg = regime(frames)
    last = pd.DataFrame([{"symbol": s, "ret1": d["ret1"].iloc[-1], "ret20": d["ret20"].iloc[-1]}
                         for s, d in frames.items() if d.index[-1] == as_of])
    last = last.merge(uni, on="symbol")
    sectors = (last.groupby("industry")[["ret1", "ret20"]].median() * 100).round(2)
    return {
        "as_of": str(as_of.date()), "indices": idx, "regime": reg,
        "breadth": {"advancers": int((last["ret1"] > 0).sum()), "decliners": int((last["ret1"] < 0).sum())},
        "sectors": sectors.sort_values("ret20", ascending=False).reset_index().to_dict("records"),
    }


def _win_stats(st: dict) -> tuple[float, float]:
    """Backtest win probability and expectancy, blended with live results once there are enough.
    The weaker of the full 8 years and the last 2: the early years include a bull run that may not repeat."""
    p = min(st["hit_rate"], st.get("oos_hit_rate") or st["hit_rate"])
    r = min(st["avg_r"], st["avg_r"] if st.get("oos_avg_r") is None else st["oos_avg_r"])
    if (st.get("live_trades") or 0) >= config.BLEND_AFTER:
        p, r = (p + st["live_hit_rate"]) / 2, (r + st["live_avg_r"]) / 2
    return p, r


def find_candidates(frames: dict, uni: pd.DataFrame, stats: dict, as_of) -> dict[str, list[dict]]:
    """Every stock matching any backtested setup on the latest bar. Stale symbols are excluded (AE1)."""
    info = uni.drop_duplicates("symbol").set_index("symbol")
    live = [(s, st, *_win_stats(st)) for s in setups.SETUPS
            if (st := stats.get(s.name)) and st["hit_rate"] is not None]
    sector_ret, found = {}, []
    for sym, d in frames.items():  # one pass: building a frame costs far more than checking a setup on it
        if sym not in info.index:
            continue
        industry = info.at[sym, "industry"]
        sector_ret.setdefault(industry, []).append(d["ret20"].iloc[-1])
        if d.index[-1] != as_of:
            continue
        row = d.iloc[-1]
        for setup, st, p, r in live:
            if not bool(setups.signals(setup, d).iloc[-1]):
                continue
            lv = setup.levels(row)
            if not setups.valid_levels(lv):
                continue
            rr = None if lv["target"] is None else round(abs(lv["target"] - lv["entry"]) / abs(lv["entry"] - lv["stop"]), 2)
            found.append({
                "symbol": sym, "name": info.at[sym, "name"], "industry": industry,
                "setup": setup.name, "setup_rule": setup.description, "setup_proven": bool(st["enabled"]),
                "generation": setup.generation, "exit_note": setup.exit_note or "Fixed target and stop.",
                **lv, "rr": rr,
                "entry_type": "stop order: only if price trades through entry next session" if lv["trigger"]
                              else "market order at the next open",
                "backtest_win_prob": round(p, 3), "backtest_avg_r": round(r, 3), "backtest_trades": st["trades"],
                "indicators": indicators.snapshot(row), "horizon": setup.horizon,
            })
    out = {h: [] for h in config.HORIZONS}
    for c in found:
        c["sector_ret20_pct"] = round(pd.Series(sector_ret[c["industry"]]).median() * 100, 2)
        out[c.pop("horizon")].append(c)
    return out


def enrich(con, horizon: str, cands: list[dict]) -> list[dict]:
    """Attach fundamentals and news. Long-term needs a profitable company."""
    kept = []
    for c in cands:
        f = data.fundamentals(con, c["symbol"])
        if horizon == "longterm" and not (f.get("pe") and f["pe"] > 0):
            continue  # loss-making or P/E unavailable
        c["fundamentals"] = {k: f.get(k) for k in ("pe", "roe", "debt_to_equity", "earnings_growth",
                                                    "revenue_growth", "market_cap", "sector")}
        news.fetch_symbol_news(con, c["symbol"], c["name"])
        c["news"] = [f"{n['published_at'][:10]} [{n['source']}] {n['title']}" for n in news.recent(con, c["symbol"])]
        kept.append(c)
    return kept


def _insert(con, table: str, rec: dict) -> None:
    con.execute(f"INSERT INTO {table} ({','.join(rec)}) VALUES ({','.join('?' * len(rec))})", tuple(rec.values()))


def no_trade(con, horizon: str, reason: str, as_of: str) -> None:
    _insert(con, "recommendations", {"created_at": db.now(), "horizon": horizon, "status": "NO_TRADE",
                                     "reasoning": reason, "data_as_of": as_of})
    con.commit()


def score(c: dict, a) -> tuple[float, float]:
    """Final win probability (%) and expected R after the AI adjustment."""
    adj = a.confidence_adj if a else 0
    win = min(max(c["backtest_win_prob"] * 100 + adj, 0), 100)
    return round(win, 1), round(c["backtest_avg_r"] + adj / 100 * ((c["rr"] or 1.0) + 1), 2)


def publish(con, horizon: str, cands: list[dict], assessed: dict, as_of: str, regime_note: str = "") -> int:
    """Rank every candidate (1 = highest win chance) and store the list. Publish as tracked calls
    only those that clear the quality bar; if none do, publish NO TRADE (R11, R12)."""
    rows = []
    for c in cands:
        a = assessed.get(c["symbol"])
        win, exp_r = score(c, a)
        ok = (c["setup_proven"] and a is not None and a.verdict == "TAKE" and win >= config.MIN_WIN_PROB * 100
              and (c["rr"] is None or c["rr"] >= config.MIN_RR[horizon]) and exp_r >= config.MIN_EXPECTED_R)
        rows.append((c, a, win, exp_r, ok))
    rows.sort(key=lambda x: (x[2], x[3]), reverse=True)
    held = {r[0] for r in con.execute("SELECT symbol FROM recommendations WHERE horizon=? AND status='OPEN'", (horizon,))}
    n = repeats = 0
    for rank, (c, a, win, exp_r, ok) in enumerate(rows, 1):
        common = {"created_at": db.now(), "horizon": horizon, "symbol": c["symbol"], "name": c["name"],
                  "direction": c["direction"], "entry": c["entry"], "stop": c["stop"], "target": c["target"],
                  "rr": c["rr"], "hold_days": c["hold_days"], "trigger": int(c["trigger"]), "setup": c["setup"],
                  "exit_note": c["exit_note"], "reasoning": a.reasoning if a else "Not assessed by AI.",
                  "invalidation": a.invalidation if a else None, "data_as_of": as_of}
        _insert(con, "candidates", {**common, "rank": rank, "setup_proven": int(c["setup_proven"]),
                                    "win_prob": win, "expected_r": exp_r,
                                    "ai_verdict": a.verdict if a else "NOT ASSESSED", "recommended": int(ok)})
        if ok and c["symbol"] in held:
            repeats += 1  # already an open trade in the diary; a second entry would count the same bet twice
        elif ok:
            _insert(con, "recommendations", {**common, "confidence": win, "expected_r": exp_r,
                                             "technical": a.technical, "fundamental": a.fundamental, "news": a.news})
            n += 1
    con.commit()
    if n == 0 and repeats:
        no_trade(con, horizon, f"{repeats} stock(s) passed every test again today, but they are already open trades "
                 "in the diary, so nothing new is added. See 'Still open from earlier'.", as_of)
    elif n == 0:
        proven = any(c["setup_proven"] for c in cands)
        no_trade(con, horizon, f"{len(cands)} stocks matched a pattern, but none cleared the quality bar "
                 f"(proven strategy, AI verdict TAKE, win probability >= {config.MIN_WIN_PROB:.0%}, positive expected return)."
                 if proven else f"{len(cands)} stocks matched a pattern, but only unproven strategies fired. "
                 f"{regime_note} See the ranked list.", as_of)
    return n


def run(con, prices: dict | None = None) -> dict:
    uni = data.universe()
    prices = prices or data.load_prices(con)
    frames = build_frames(prices, uni["symbol"])
    if not frames:
        raise RuntimeError("no price data; run the EOD fetch first")
    as_of = latest_date(frames)
    as_of_s = str(as_of.date())
    overview = market_overview(prices, frames, uni)
    db.set_meta(con, "overview", json.dumps(overview, default=str))
    market = {"as_of": overview["as_of"], "regime": overview["regime"], "indices": overview["indices"],
              "breadth": overview["breadth"],
              "top_sectors": overview["sectors"][:3], "bottom_sectors": overview["sectors"][-3:]}
    stats = {r["setup"]: dict(r) for r in con.execute("SELECT * FROM setup_stats")}
    cands = find_candidates(frames, uni, stats, as_of)
    summary = {}
    for h in config.HORIZONS:
        if con.execute("SELECT 1 FROM recommendations WHERE horizon=? AND data_as_of=?", (h, as_of_s)).fetchone():
            summary[h] = "already published"
            continue
        if not cands[h]:
            reg = overview["regime"]
            no_trade(con, h, "No stock matched any pattern on the latest data." +
                     ("" if reg["risk_on"] else f" {reg['note']}"), as_of_s)
            summary[h] = "NO TRADE (no matches)"
            continue
        # Only matches of proven strategies can become calls, so only they cost news, fundamentals and AI calls.
        # The rest are still ranked and followed in the diary, marked NOT ASSESSED.
        watch = [c for c in cands[h] if not c["setup_proven"]]
        top = enrich(con, h, [c for c in cands[h] if c["setup_proven"]])
        if not top and not watch:
            no_trade(con, h, "No candidate passed the fundamental filter.", as_of_s)
            summary[h] = "NO TRADE"
            continue
        try:
            assessed = ai.assess(h, top, market) if top else {}
        except ai.AIUnavailable as e:
            db.set_meta(con, f"ai_status_{h}", f"AI unavailable: {e}")
            summary[h] = "AI unavailable"
            continue  # nothing stored; next run retries
        db.set_meta(con, f"ai_status_{h}", "ok")
        reg = overview["regime"]
        n = publish(con, h, top + watch, assessed, as_of_s, "" if reg["risk_on"] else reg["note"])
        summary[h] = f"{len(top) + len(watch)} ranked, {len(top)} sent to AI, {n} recommended"
    return summary


def refresh_brief(con) -> None:
    overview, _ = db.get_meta(con, "overview")
    if not overview:
        return
    heads = [n["title"] for n in news.recent(con, None, days=2, limit=25)]
    try:
        db.set_meta(con, "brief", ai.market_brief(json.loads(overview), heads))
    except ai.AIUnavailable as e:
        log.warning("market brief skipped: %s", e)
