"""Daily research run: setups -> candidates -> Gemini -> recommendations or NO TRADE."""
import json
import logging

from collections.abc import Mapping

import numpy as np
import pandas as pd

from stockkk import ai, basket, config, data, db, indicators, news, setups

log = logging.getLogger(__name__)


class Frames(Mapping):
    """symbol -> indicator frame, built on access, plus the cross-sectional columns every setup can use:
    liquid   traded over MIN_TRADED_VALUE a day on THAT day (20-day average), so the backtest only takes
             trades that could have been found at the time
    rs_rank  percentile of 3-month return vs Nifty among that day's liquid stocks
    mom_pos  1 = strongest: rank of 6- and 12-month volatility-adjusted return among that day's
             MOM_UNIVERSE most-traded stocks
    breadth  share of liquid stocks above their 200-day EMA, the market regime gauge
    sit_out  tradelab's hard stop: Nifty below its 200-day average, or under 30% of stocks above theirs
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
        tally = {k: np.zeros(len(idx)) for k in ("a50", "n50", "a200", "n200", "highs", "lows")}  # market health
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
            for k in (50, 200):
                sma = d["close"].rolling(k).mean()
                tally[f"a{k}"][pos] += (d["close"] > sma).to_numpy() & liq
                tally[f"n{k}"][pos] += sma.notna().to_numpy() & liq
            # a new 52-week high (low): beyond every high (low) of the 251 sessions before
            tally["highs"][pos] += (d["high"] > d["high"].rolling(251, min_periods=200).max().shift(1)).to_numpy() & liq
            tally["lows"][pos] += (d["low"] < d["low"].rolling(251, min_periods=200).min().shift(1)).to_numpy() & liq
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
        self.idx = idx
        trend = pd.Series(True, index=idx)
        if nifty is not None and len(idx):
            sma = nifty["close"].rolling(config.BASKET["sma"]).mean()
            trend = ((nifty["close"] > sma) | sma.isna()).reindex(idx, method="ffill").fillna(True).astype(bool)
        self.health = pd.DataFrame({"trend_on": trend, "above50": tally["a50"] / tally["n50"].clip(min=1),
                                    "above200": tally["a200"] / tally["n200"].clip(min=1),
                                    "highs": tally["highs"], "lows": tally["lows"]}, index=idx)
        self.sit_out = ~self.health.trend_on | (self.health.above200 < config.SIT_OUT_ABOVE200)

    def __getitem__(self, s: str) -> pd.DataFrame:
        if s not in self.rs_rank.columns:
            raise KeyError(s)
        d = indicators.add_all(self.prices[s])
        d["liquid"] = d["tv20"] >= config.MIN_TRADED_VALUE
        d["rs_rank"] = self.rs_rank[s].reindex(d.index)
        d["mom_pos"] = self.mom_pos[s].reindex(d.index)
        d["breadth"] = self.breadth.reindex(d.index)
        d["breadth_sma"] = self.breadth_sma.reindex(d.index)
        d["sit_out"] = self.sit_out.reindex(d.index)
        return d

    def __iter__(self):
        return iter(self.symbols)

    def __len__(self):
        return len(self.symbols)


def build_frames(prices: Mapping[str, pd.DataFrame], symbols) -> Mapping[str, pd.DataFrame]:
    return Frames(prices, symbols)


def market_mode(h) -> tuple[str, str]:
    """tradelab's market mode from one day's health row; the first rule that applies wins."""
    a200, a50 = round(h.above200 * 100), round(h.above50 * 100)
    if not h.trend_on:
        return "sit out", "the Nifty 50 is below its 200-day average"
    if h.above200 < config.SIT_OUT_ABOVE200:
        return "sit out", f"only {a200}% of stocks are above their plain 200-day average"
    if h.above50 < config.TEST_SMALL_ABOVE50:
        return "test small", f"only {a50}% of stocks are above their 50-day average"
    if h.highs <= h.lows:
        return "tired", f"{h.lows:.0f} new 52-week lows against {h.highs:.0f} new highs"
    return "full", f"the Nifty trend is up, {a50}% of stocks are above their 50-day average and new highs lead new lows"


def regime(frames: dict) -> dict:
    d = next(iter(frames.values()))
    b, b_sma = float(d["breadth"].iloc[-1]), float(d["breadth_sma"].iloc[-1])
    on = b > config.BREADTH_MIN and b > b_sma
    health = getattr(frames, "health", None)
    mode, why = market_mode(health.iloc[-1]) if health is not None and len(health) else (None, None)
    h = health.iloc[-1] if health is not None and len(health) else None
    counts = {} if h is None else {"above50_pct": round(h.above50 * 100), "above200_pct": round(h.above200 * 100),
                                   "new_highs": int(h.highs), "new_lows": int(h.lows), "nifty_trend_up": bool(h.trend_on)}
    return {"risk_on": on, "breadth_pct": round(b * 100, 1), "breadth_20d_avg_pct": round(b_sma * 100, 1),
            "mode": mode, "mode_why": why, **counts,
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


def find_candidates(frames: dict, uni: pd.DataFrame, stats: dict, as_of, strongest: list | None = None) -> dict[str, list[dict]]:
    """Every stock matching any backtested setup on the latest bar. Stale symbols are excluded (AE1).
    `strongest`, if given, is filled with today's top momentum stocks whether or not the market switch lets
    them be bought, so the dashboard can always show who they are."""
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
        if strongest is not None and row.get("mom_pos", np.inf) <= config.MOM_TOP and bool(row.get("liquid", True)):
            strongest.append({"symbol": sym, "name": info.at[sym, "name"], "industry": industry,
                              "stop": None if pd.isna(row.atr) else round(row.close - 3 * row.atr, 2),
                              "indicators": indicators.snapshot(row)})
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


def health(f: dict) -> tuple[str, str]:
    """Company health in three counted families (quality, growth, debt), tradelab's thresholds. Never a score.
    weak = quality and growth both against, or at least half the families against. Weak blocks a recommendation.
    ponytail: growth is Yahoo's latest quarter against the same quarter a year ago, not tradelab's four quarters
    against the four before; switch when quarterly results are stored."""
    def vote(x, good, bad, lower_is_better=False):
        if x is None or pd.isna(x):
            return None
        if lower_is_better:
            x, good, bad = -x, -good, -bad
        return "for" if x >= good else "against" if x <= bad else "neutral"

    def lean(votes):
        votes = [v for v in votes if v]
        f_, a = votes.count("for"), votes.count("against")
        return None if not votes else "for" if f_ > a else "against" if a > f_ else "mixed"

    lender = f.get("sector") == "Financial Services"  # debt is a lender's raw material: the debt test does not apply
    fam = {"quality": lean([vote(f.get("roe"), *config.HEALTH["roe"])]),
           "growth": lean([vote(f.get(k), *config.HEALTH["growth"]) for k in ("revenue_growth", "earnings_growth")]),
           "debt": None if lender else lean([vote(f.get("debt_to_equity"), *config.HEALTH["debt_to_equity"], True)])}
    known = {k: v for k, v in fam.items() if v}
    note = ", ".join(f"{k} {v}" for k, v in known.items()) or "no numbers"
    against = sum(v == "against" for v in known.values())
    if len(known) < 2:
        return "unknown", note
    if (fam["quality"] == "against" and fam["growth"] == "against") or against * 2 >= len(known):
        return "weak", note
    strong = (fam["quality"] == "for" and fam["growth"] != "against" and fam["debt"] != "against"
              and sum(v == "for" for v in known.values()) * 3 >= len(known) * 2)
    return ("strong" if strong else "ok"), note


def enrich(con, horizon: str, cands: list[dict]) -> list[dict]:
    """Attach fundamentals, the health label and news. Long-term needs a profitable company."""
    kept = []
    for c in cands:
        f = data.fundamentals(con, c["symbol"])
        if horizon == "longterm" and not (f.get("pe") and f["pe"] > 0):
            continue  # loss-making or P/E unavailable
        c["fundamentals"] = {k: f.get(k) for k in ("pe", "roe", "debt_to_equity", "earnings_growth",
                                                    "revenue_growth", "market_cap", "sector")}
        c["health"], c["health_note"] = health(f)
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


def blockers(c: dict, a, win: float, exp_r: float, horizon: str) -> list[str]:
    """Why a match is not a suggestion, in plain words. Empty = it passes every test."""
    out = []
    if not c["setup_proven"]:
        out.append("its strategy failed the test on past prices")
    elif a is None:
        out.append("the AI check did not run for it")
    elif a.verdict != "TAKE":
        out.append("the AI check said skip")
    if c.get("health") == "weak":
        out.append("the company's numbers are weak")
    if win < config.MIN_WIN_PROB * 100:
        out.append(f"its strategy's past win rate is under {config.MIN_WIN_PROB:.0%}")
    if c["rr"] is not None and c["rr"] < config.MIN_RR[horizon]:
        out.append("the possible gain is too small for the risk")
    if exp_r < config.MIN_EXPECTED_R:
        out.append("the expected profit is too small")
    return out


def facts(c: dict, a, blocked: list[str], market: dict | None = None) -> str:
    """The numbers behind one match, kept as JSON so the dashboard can explain it (stockkk/explain.py).
    `market` is that day's market state: the overview is overwritten every evening, an old match must keep its own."""
    return json.dumps({
        "market": market and {k: market.get(k) for k in ("risk_on", "mode", "mode_why", "breadth_pct")},
        "industry": c.get("industry"), "sector_ret20_pct": c.get("sector_ret20_pct"),
        "indicators": c.get("indicators"), "fundamentals": c.get("fundamentals"), "health_note": c.get("health_note"),
        "past": {"win_prob": c.get("backtest_win_prob"), "avg_r": c.get("backtest_avg_r"), "trades": c.get("backtest_trades")},
        "entry_type": c.get("entry_type"), "news": (c.get("news") or [])[:5],
        "ai": None if a is None else {"adj": a.confidence_adj, "technical": a.technical, "fundamental": a.fundamental,
                                      "news": a.news},
        "blocked": blocked}, default=str)


def publish(con, horizon: str, cands: list[dict], assessed: dict, as_of: str, regime_note: str = "",
            market: dict | None = None) -> int:
    """Rank every candidate (1 = highest win chance) and store the list. Publish as tracked calls
    only those that clear the quality bar; if none do, publish NO TRADE (R11, R12)."""
    rows = []
    for c in cands:
        a = assessed.get(c["symbol"])
        win, exp_r = score(c, a)
        blocked = blockers(c, a, win, exp_r, horizon)
        rows.append((c, a, win, exp_r, blocked))
    rows.sort(key=lambda x: (x[2], x[3]), reverse=True)
    held = {r[0] for r in con.execute("SELECT symbol FROM recommendations WHERE horizon=? AND status='OPEN'", (horizon,))}
    n = repeats = 0
    for rank, (c, a, win, exp_r, blocked) in enumerate(rows, 1):
        ok = not blocked
        common = {"created_at": db.now(), "horizon": horizon, "symbol": c["symbol"], "name": c["name"],
                  "direction": c["direction"], "entry": c["entry"], "stop": c["stop"], "target": c["target"],
                  "rr": c["rr"], "hold_days": c["hold_days"], "trigger": int(c["trigger"]), "setup": c["setup"],
                  "exit_note": c["exit_note"], "reasoning": a.reasoning if a else "Not assessed by AI.",
                  "invalidation": a.invalidation if a else None, "data_as_of": as_of, "facts": facts(c, a, blocked, market)}
        _insert(con, "candidates", {**common, "rank": rank, "setup_proven": int(c["setup_proven"]),
                                    "win_prob": win, "expected_r": exp_r,
                                    "ai_verdict": a.verdict if a else "NOT ASSESSED", "recommended": int(ok),
                                    "health": c.get("health")})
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
                 f"(proven strategy, AI verdict TAKE, company health not weak, win probability >= "
                 f"{config.MIN_WIN_PROB:.0%}, positive expected return)."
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
    strongest = []
    cands = find_candidates(frames, uni, stats, as_of, strongest)
    try:  # company numbers and news for the 20, so the list explains itself on days nothing is bought
        strongest = enrich(con, "swing", strongest)
    except Exception:
        log.exception("could not add company numbers to the strongest list")
    db.set_meta(con, "strongest", json.dumps({
        "as_of": as_of_s, "switch_on": overview["regime"]["risk_on"],
        "rows": sorted(strongest, key=lambda x: x["indicators"]["mom_pos"])}, default=str))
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
        n = publish(con, h, top + watch, assessed, as_of_s, "" if reg["risk_on"] else reg["note"], reg)
        summary[h] = f"{len(top) + len(watch)} ranked, {len(top)} sent to AI, {n} recommended"
    try:  # the basket is a separate page: a fault in it must not stop the daily calls
        summary["basket"] = basket.refresh(con, frames)
    except Exception as e:
        log.exception("basket refresh failed")
        summary["basket"] = f"failed: {e}"
    try:  # a look at each ranked company for the page; the basket's rule never reads these
        b = json.loads(db.get_meta(con, "basket")[0])
        names = uni.drop_duplicates("symbol").set_index("symbol")["name"]
        for r in b["ranking"]:
            r["name"] = names.get(r["symbol"], r["symbol"])
        enrich(con, "swing", b["ranking"])
        db.set_meta(con, "basket", json.dumps(b, default=str))
    except Exception:
        log.exception("could not add company numbers to the basket ranking")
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
