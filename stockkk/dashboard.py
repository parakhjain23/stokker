"""Streamlit dashboard. Run: streamlit run stockkk/dashboard.py

Each page answers one question:
  Today                  is there anything to do today, and the stocks with the reason beside each
  Strategies and stocks  one tab per strategy: its rule in plain words, its record, its stocks; find a stock
  Does it work?          the honest record: past tests, practice results, what outside evidence says
  Practice trades        every practice trade, never edited
  Help and more          how to use this, the words, market numbers, news, data freshness
The words come from stockkk/explain.py, the charts from stockkk/charts.py.
"""
import json
import sys
from collections import Counter
from pathlib import Path

import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from stockkk import charts, config, data, db, diary, explain, indicators, setups  # noqa: E402

st.set_page_config(page_title="Stock research (practice)", page_icon="📈", layout="wide")
LABEL = {"swing": "Held for weeks", "longterm": "Held for months", "intraday": "Same day (retired)"}
GREEN, RED, AMBER = "color:#22c55e;font-weight:600", "color:#ef4444;font-weight:600", "color:#f59e0b;font-weight:600"
STATUS = {"TARGET_HIT": "Target hit", "SL_HIT": "Safety exit hit", "EXPIRED": "Time up, sold",
          "EXIT_RULE": "Exit rule, sold", "NOT_TRIGGERED": "Order not filled", "OPEN": "Open"}
WORDS = {"BUY": GREEN, "TAKE": GREEN, "Target hit": GREEN, "Open": GREEN, "yes": GREEN, "ok": GREEN,
         "SELL": RED, "SKIP": RED, "Safety exit hit": RED, "no": RED, "Time up, sold": AMBER, "Exit rule, sold": AMBER}
PER100 = "Profit per ₹100 risked"
MONEY, PCT = "₹{:,.2f}", "{:.0f}%"
PER100_HELP = ("Average profit for every ₹100 you could lose on the trade (buy price down to the safety exit). "
               "+₹5 means: risk ₹100, make ₹5 on average.")
B = config.BASKET
DISCLAIMER = "Practice money only, not real. Prices are end-of-day, not live. This is research, not advice."


def GAIN(v):  # noqa: N802 - used like the format constants above
    return f"+₹{v:,.0f}" if v >= 0 else f"−₹{-v:,.0f}"


def ist(ts) -> str:
    """UTC timestamp string -> '16 Nov 2026, 06:35 PM IST'."""
    return pd.Timestamp(ts).tz_convert("Asia/Kolkata").strftime("%d %b %Y, %I:%M %p IST") if ts else ""


def day(d) -> str:
    """'2026-12-24' -> '24 Dec 2026'."""
    return pd.Timestamp(d).strftime("%d %b %Y") if d else "—"


def color(df: pd.DataFrame, signed=(), fmt=None):
    """Green/red text for known words and for the sign of numbers in `signed`; numbers rounded via `fmt`."""
    def num(v):
        return "" if pd.isna(v) else GREEN if v > 0 else RED if v < 0 else ""
    st_ = df.style.map(lambda v: WORDS.get(v, "") if isinstance(v, str) else "")
    cols = [c for c in signed if c in df.columns]
    st_ = st_.map(num, subset=cols) if cols else st_
    return st_.format(precision=2, na_rep="—").format({k: v for k, v in (fmt or {}).items() if k in df.columns},
                                                       na_rep="—", precision=2)


@st.cache_data(ttl=60)
def q(sql: str, params: tuple = ()) -> pd.DataFrame:
    with db.connect() as con:
        return pd.read_sql_query(sql, con, params=params)


def meta(key):
    df = q("SELECT value, updated_at FROM meta WHERE key=?", (key,))
    return (df.iloc[0]["value"], df.iloc[0]["updated_at"]) if len(df) else (None, None)


def jmeta(key):
    raw, at = meta(key)
    return (json.loads(raw) if raw else None), at


def latest_as_of():
    return q("SELECT MAX(data_as_of) d FROM recommendations").iloc[0]["d"]


def dark() -> bool:
    try:
        return st.context.theme.type == "dark"
    except Exception:
        return False


@st.cache_data(ttl=3600)
def universe() -> pd.DataFrame:
    try:
        return data.universe().drop_duplicates("symbol").set_index("symbol")
    except Exception:
        return pd.DataFrame(columns=["name", "industry"])


def company_name(sym, fallback=None):
    u = universe()
    return u.at[sym, "name"] if sym in u.index else (fallback or sym)


def business(sym, fallback=None):
    u = universe()
    return u.at[sym, "industry"] if sym in u.index else (fallback or "—")


@st.cache_data(ttl=3600)
def snapshot(symbol: str, as_of: str) -> dict:
    """A stock's own numbers on a past day, rebuilt from stored prices. Used for matches saved before the
    evening run kept its numbers; the market-wide ranks cannot be rebuilt this way and stay empty."""
    with db.connect() as con:
        d = pd.read_sql_query("SELECT date, open, high, low, close, volume FROM prices WHERE symbol=? AND date<=? "
                              "ORDER BY date DESC LIMIT 300", con, params=(symbol, as_of), parse_dates=["date"])
    if len(d) < 30:
        return {}
    return indicators.snapshot(indicators.add_all(d.iloc[::-1].set_index("date")).iloc[-1])


def matches(as_of) -> pd.DataFrame:
    """Every stock that matched a strategy on the latest day, with the numbers behind it."""
    if not as_of:
        return pd.DataFrame()
    df = q("SELECT * FROM candidates WHERE data_as_of=? AND horizon!='intraday' ORDER BY win_prob DESC, expected_r DESC",
           (as_of,))
    df["facts"] = [json.loads(f) if isinstance(f, str) and f else None for f in df.get("facts", [None] * len(df))]
    still = q("SELECT symbol, horizon, MIN(data_as_of) since FROM recommendations WHERE status='OPEN' AND data_as_of<? "
              "GROUP BY symbol, horizon", (as_of,))
    return df.merge(still, on=["symbol", "horizon"], how="left")


def stats() -> pd.DataFrame:
    """Test results of the strategies the app still scans, indexed by strategy."""
    df = q("SELECT * FROM setup_stats").set_index("setup")
    return df.loc[[s.name for s in setups.SETUPS if s.name in df.index]]


# ---------------------------------------------------------------- strategies, in plain words

def strategy_keys(s: pd.DataFrame) -> list[str]:
    """The basket first, then strategies in use, then the ones switched off."""
    on = [k for k in s.index if s.at[k, "enabled"]]
    return ["basket", *on, *[k for k in s.index if k not in on]]


def grade(key: str, s: pd.DataFrame) -> tuple[str, str, str]:
    """(label, badge colour, one honest sentence) for a strategy."""
    if key == "basket":
        return "In use", "green", "The best-tested idea in this app. A test on past prices is still not a promise."
    if key not in s.index:
        return "Not tested yet", "gray", "The weekly test has not run for it yet."
    r = s.loc[key]
    if r.enabled:
        return "In use", "green", "It passed the test on past prices, but only by a thin margin."
    why = str(r.disabled_reason or "")
    if why.startswith("live"):
        return "Switched off", "red", "Its practice trades won too rarely, so the app stopped using it."
    if why.startswith("too few"):
        return "Switched off", "red", "It made too few trades in the test to be judged."
    return "Switched off", "red", (
        f"It failed the test. It made {GAIN((r.is_avg_r or 0) * 100)} per ₹100 at risk in the first 6 years but "
        f"{GAIN((r.oos_avg_r or 0) * 100)} in the newest 2. It must make at least "
        f"{GAIN(config.MIN_BACKTEST_AVG_R * 100)} in both.")


def record(key: str, s: pd.DataFrame, basket: dict | None) -> list[str]:
    """How the strategy did, in sentences."""
    if key == "basket":
        h = (basket or {}).get("history")
        if not h:
            return ["The past-price test appears after the next evening run."]
        out = [f"On past prices from {day(h['from'])} to {day(h['to'])} it grew {h['growth_pct']:+.1f}% a year, after "
                f"charges. The Nifty 50 grew {h.get('nifty_growth_pct', 0):+.1f}% a year.",
                f"Its worst fall on the way was {h['worst_fall_pct']:.0f}%. The Nifty's worst was "
                f"{h.get('nifty_worst_fall_pct', 0):.0f}%.",
                f"It sat in cash in {h['months_in_cash']} of {h['months']} months, when the Nifty trend was down.",
                "This test is kinder than real life: companies that died are missing from the price history."]
        r2 = h.get("recent")
        if r2:  # second, so the stock card (which shows two lines) never shows the big number alone
            out.insert(1, f"In the newest 2 years alone it grew {r2['growth_pct']:+.1f}% a year; the Nifty 50 grew "
                          f"{r2['nifty_growth_pct']:+.1f}%. Most of the lead is from 2020 and 2021.")
        return out
    if key not in s.index or pd.isna(s.at[key, "hit_rate"]):
        return ["No test result yet."]
    r = s.loc[key]
    out = [f"Tested on 8 years of past prices: {r.trades:,.0f} trades. It won {explain.out_of_10(r.hit_rate)} and made "
           f"{GAIN(r.avg_r * 100)} for every ₹100 put at risk, after charges."]
    if pd.notna(r.oos_avg_r):
        out.append(f"On the newest 2 years, kept aside as the final exam: {r.oos_trades:,.0f} trades, won "
                   f"{explain.out_of_10(r.oos_hit_rate)}, made {GAIN(r.oos_avg_r * 100)} per ₹100 at risk.")
    if (r.live_trades or 0) > 0:
        out.append(f"Practice trades finished so far: {r.live_trades:.0f}. Won {explain.out_of_10(r.live_hit_rate)}, "
                   f"made {GAIN(r.live_avg_r * 100)} per ₹100 at risk.")
    else:
        out.append("No practice trade from it has finished yet.")
    return out


# ---------------------------------------------------------------- one stock on one list, as a plain record

def next_buy_day(b: dict) -> str:
    """When the monthly basket next acts. No holiday calendar is kept, so the day is described, not dated."""
    if b.get("orders"):
        return "on the next trading morning"
    return f"on the first trading day of {(pd.Timestamp(b['as_of']) + pd.offsets.MonthBegin(1)):%B %Y}"


def rec_match(r, in_use: bool) -> dict:
    """A stock that matched a single-trade strategy."""
    f = r.facts or {"indicators": snapshot(r.symbol, r.data_as_of)}
    status, status_why = explain.verdict(r.recommended, f)
    if not r.recommended and not f.get("blocked") and not in_use:
        status_why = "Not picked because its strategy failed the test on past prices."
    plan = explain.plan(r)
    if r.recommended and isinstance(r.get("since"), str):  # the engine adds no second trade while the first is open
        status = explain.OWNED
        status_why = f"A practice trade in it from {day(r.since)} is still open, so no new one is added."
        plan = [f"Nothing new to buy. The open practice trade from {day(r.since)} keeps its own safety exit and sell "
                "date: see Practice trades."]
    ai = None
    if r.ai_verdict in ("TAKE", "SKIP"):
        a = f.get("ai") or {}
        ai = {"verdict": r.ai_verdict, "reasons": [p.strip() for p in str(r.reasoning).split(";") if p.strip()],
              "cancel": r.invalidation, "chart": a.get("technical"), "company": a.get("fundamental"), "news": a.get("news")}
    return {"key": r.setup, "symbol": r.symbol, "name": company_name(r.symbol, r["name"]),
            "business": business(r.symbol, f.get("industry")), "price": r.entry, "status": status, "status_why": status_why,
            "short": explain.short(r.setup, f), "why": explain.why(r.setup, f), "plan": plan,
            "health": explain.health(r.health, f.get("health_note")) if r.health else None,
            "company": explain.company(f.get("fundamentals")), "ai": ai, "news": f.get("news") or [],
            "stop": r.stop, "entry": r.entry, "as_of": r.data_as_of}


def rec_basket(r: dict, b: dict, owned: dict) -> dict:
    """A stock in the monthly basket's ranking."""
    sym = r["symbol"]
    each = b["paper"]["value"] / B["holdings"]
    top, cap, sma = B["holdings"], B["buffer"], B["sma"]
    when = next_buy_day(b)
    size = f"at the opening price, about ₹{each:,.0f} of it (the basket's money split into {top} equal parts)"
    if sym in owned:
        status, why = explain.OWNED, f"The practice basket bought it on {day(owned[sym])}."
        buy = "Buy: nothing more. The basket already owns it."
    elif r["in_basket"] and b["trend_up"] and b.get("orders"):
        status, why = explain.BUY, f"It is in the top {top}. The basket buys it on the next trading morning."
        buy = f"Buy: {when}, {size}."
    elif r["in_basket"] and b["trend_up"]:
        status, why = explain.WAIT, (f"Lined up: it is in the top {top}. The basket buys only once a month, next {when}, "
                                     f"and only if it is still in the top {top} and the Nifty 50 is still above its "
                                     f"{sma}-day average at the month-end.")
        buy = f"Buy (if both still hold): {when}, {size}."
    elif r["in_basket"]:
        status, why = explain.WAIT, (f"It is in the top {top}, but the Nifty 50 is below its {sma}-day average, so the "
                                     "basket waits in cash.")
        buy = f"Buy: not while the Nifty 50 is below its {sma}-day average."
    elif r["rank"] <= top:
        status, why = explain.NO, (f"It is in the top {top}, but the basket is full: stocks it already owns keep their "
                                   f"place while they stay in the top {cap}. It is bought when a place frees up.")
        buy = "Buy: not now. The basket is full."
    else:
        status, why = explain.NO, (f"Ranked {top + 1} to {cap}: a reserve. It is not bought, only kept if the basket "
                                   "already owns it.")
        buy = "Buy: no. A reserve is never bought, only kept if already owned."
    plan = [buy,
            f"Keep: it is checked once a month and stays while it is number {cap} or better.",
            f"Sell: at a month-end when it drops below number {cap}, or when the Nifty 50 falls under its "
            f"{sma}-day average (then everything is sold and the money waits in cash).",
            f"There is no safety exit for one stock. Owning {top} at once is the protection."]
    return {"key": "basket", "symbol": sym, "name": company_name(sym, r.get("name")), "business": business(sym, r.get("industry")),
            "price": r.get("last"), "status": status, "status_why": why, "short": explain.basket_short(r),
            "why": explain.basket_why(r), "plan": plan,
            "health": explain.health(r["health"], r.get("health_note")) if r.get("health") else None,
            "company": explain.company(r.get("fundamentals")), "ai": None, "news": r.get("news") or [],
            "stop": None, "entry": None, "as_of": b["as_of"]}


def rec_strongest(r: dict, as_of: str) -> dict:
    """One of today's 20 strongest stocks on a day the market switch is off."""
    i = r["indicators"]
    return {"key": "momentum_top20", "symbol": r["symbol"], "name": company_name(r["symbol"], r.get("name")),
            "business": business(r["symbol"], r.get("industry")), "price": i.get("close"), "status": explain.WAIT,
            "status_why": "It is one of the 20 strongest, but the market switch is OFF, so nothing is bought today.",
            "short": explain.short("momentum_top20", r), "why": explain.why("momentum_top20", r),
            "plan": ["Nothing to do now. If the market switch turns ON while it is still in the top 20, it can "
                     "become a buy idea, if the company check and the AI check both pass."],
            "health": explain.health(r["health"], r.get("health_note")) if r.get("health") else None,
            "company": explain.company(r.get("fundamentals")), "ai": None, "news": r.get("news") or [],
            "stop": None, "entry": None, "as_of": as_of}  # no safety exit shown: nothing is bought while it waits


def recs_for(key: str, m: pd.DataFrame, s: pd.DataFrame, basket: dict | None, strongest: dict | None) -> list[dict]:
    """The stocks on one strategy's list today, best first."""
    if key == "basket":
        if not basket:
            return []
        owned = {h["symbol"]: h["bought"] for h in basket["paper"]["holdings"]}
        return [rec_basket(r, basket, owned) for r in basket["ranking"]]
    in_use = key in s.index and bool(s.at[key, "enabled"])
    rows = m[m.setup == key] if len(m) else m
    out = [rec_match(r, in_use) for _, r in rows.iterrows()]
    out.sort(key=lambda x: x["status"] != explain.BUY)  # buy ideas first, the order within each group kept
    if not out and key == "momentum_top20" and strongest and not strongest.get("switch_on"):
        out = [rec_strongest(r, strongest["as_of"]) for r in strongest["rows"]]
    return out


def all_lists():
    """(strategy keys, test results, {key: its stocks today}, basket, market state) for the latest day."""
    as_of = latest_as_of()
    s, m = stats(), matches(as_of)
    basket, _ = jmeta("basket")
    strongest, _ = jmeta("strongest")
    o, _ = jmeta("overview")
    keys = strategy_keys(s)
    return keys, s, {k: recs_for(k, m, s, basket, strongest) for k in keys}, basket, (o or {}).get("regime")


BADGE = {explain.BUY: "green", explain.OWNED: "green", explain.WAIT: "orange", explain.NO: "gray"}


def cell(x) -> str:
    return str(x).replace("|", "/").replace("\n", " ")


def after_badge(status: str, why: str) -> str:
    """The reason as it reads right after its status badge: 'Not picked because x.' -> 'Because x.'"""
    return "Because" + why[len(status) + 8:] if why.startswith(status + " because ") else why


def pick_table(recs: list[dict]) -> str:
    """Stocks as a markdown table: the text wraps, so the reason is readable without clicking. When every stock of
    a status has the same reason, it is written once under the table instead of on every row."""
    kinds = {}
    for r in recs:
        kinds.setdefault(r["status"], Counter())[r["status_why"]] += 1
    shared = {k: next(iter(c)) for k, c in kinds.items() if len(c) == 1 and sum(c.values()) > 2}
    rows = ["| # | Stock | What it does | Why it is here | Status |", "|--:|---|---|---|---|"]
    for n, r in enumerate(recs, 1):
        status = f":{BADGE[r['status']]}-badge[{r['status']}]"
        if r["status"] not in shared and r["status"] != explain.BUY:
            status += " " + cell(after_badge(r["status"], r["status_why"]))
        rows.append(f"| {n} | **{r['symbol']}** {cell(r['name'])} | {cell(r['business'])} | {cell(r['short'])} | {status} |")
    return "\n".join(rows) + "\n\n" + "  \n".join(f":{BADGE[k]}-badge[{k}] {after_badge(k, why)}" for k, why in shared.items())


def price_chart(sym: str, stop=None, entry=None):
    d = q("SELECT date, close FROM prices WHERE symbol=? ORDER BY date DESC LIMIT 460", (sym,))
    if len(d) < 20:
        st.caption("No price history stored for this stock.")
        return
    d = d.iloc[::-1].assign(date=lambda x: pd.to_datetime(x.date))
    d["avg200"] = d.close.rolling(200).mean()
    st.altair_chart(charts.price(d.tail(250), stop, entry, dark()), width="stretch")
    st.caption("Blue: the price over the last year. Grey: its 200-day average. Above the grey line means a long uptrend.")


def bullets(lines) -> str:
    return "\n".join(f"- {x}" for x in lines)


def numbered(lines) -> str:
    return "\n".join(f"{n}. {x}" for n, x in enumerate(lines, 1))


def detail(r: dict, rule: list[str] | None = None):
    """Everything behind one stock on one list."""
    i = explain.info(r["key"])
    st.markdown(f"#### {r['symbol']} · {r['name']}")
    price = f" · closing price {explain.rs(r['price'])} on {day(r['as_of'])}" if r["price"] is not None and not pd.isna(r["price"]) else ""
    st.caption(f"What it does: {r['business']}{price} · on the list of **{i.name}**")
    st.markdown(f":{BADGE[r['status']]}-badge[{r['status']}] {after_badge(r['status'], r['status_why'])}")
    left, right = st.columns([1, 1], gap="large")
    with left:
        st.markdown("**Why it is here**")
        st.markdown(f"The strategy: {i.idea}")
        st.markdown(numbered(r["why"]) if r["why"] else
                    "- The exact numbers for this match were not saved. They are kept from the next evening run on.")
        st.markdown("**What the strategy would do with it** (not a buy idea)" if r["status"] == explain.NO
                    else "**What the strategy does with it**")
        st.markdown(bullets(r["plan"]))
    with right:
        price_chart(r["symbol"], r["stop"], r["entry"])
    c = st.columns(3, gap="large")
    with c[0]:
        st.markdown("**The company** (a look, not part of the rule)" if r["key"] == "basket" else "**The company**")
        if r["health"]:
            st.markdown(f"Health check: **{r['health']}**")
        st.markdown(bullets(r["company"]) if r["company"] else "" if r["health"] else
                    "- Not looked up. Company numbers and news are fetched only for stocks a strategy in use could buy.")
    with c[1]:
        st.markdown("**The AI check**")
        if r["ai"]:
            a = r["ai"]
            st.markdown(f"It said **{'take it' if a['verdict'] == 'TAKE' else 'skip it'}**.")
            st.markdown(bullets(a["reasons"]))
            extra = [f"{k}: {a[v]}" for k, v in (("Chart", "chart"), ("Company", "company"), ("News", "news"))
                     if a.get(v) and a[v] != "Nothing notable"]
            if extra:
                st.markdown(bullets(extra))
            if a["cancel"]:
                st.markdown(f"Forget the idea if: {a['cancel']}")
            st.caption("An AI's opinion from the numbers and headlines. It is not proven to help, and it never sets prices.")
        elif r["key"] == "basket":
            st.markdown("- None. The basket follows its rule only.")
        else:
            st.markdown("- Not run. The AI looks only at stocks a strategy in use could buy today.")
    with c[2]:
        st.markdown("**Recent news lines**")
        st.markdown(bullets(r["news"][:4]) if r["news"] else "- None in the last week." if r["health"] else
                    "- Not looked up for this list.")
    if rule:
        st.markdown("**How this strategy did before** (the strategy, not this stock)")
        st.markdown(bullets(rule[:2]))
    st.markdown(f"**What can go wrong:** {i.weak_spot}")


def stock_list(key: str, recs: list[dict], rule: list[str], limit: int | None = None):
    """A strategy's stocks with the reason beside each, then one stock in full."""
    st.markdown(pick_table(recs[:limit] if limit else recs))
    if limit and len(recs) > limit:
        st.caption(f"Showing {limit} of {len(recs)}.")
        return
    names = [f"{r['symbol']} · {r['name']}" for r in recs]
    pick = st.selectbox("See everything about one of them", range(len(recs)), format_func=lambda n: names[n],
                        key=f"pick_{key}")
    with st.container(border=True):
        detail(recs[pick], rule)


# ---------------------------------------------------------------- market mood

def mood(reg: dict) -> tuple[str, str, str]:
    """(light, word, sentence) from the stored market numbers."""
    if reg.get("mode") == "sit out":
        return "🔴", "Wait", f"Best to wait: {reg['mode_why']}."
    if reg["risk_on"] and reg.get("mode") in (None, "full"):
        return "🟢", "Good", "Enough stocks are rising and more are joining in."
    if reg["risk_on"]:
        return "🟡", "Careful", f"Stocks are rising, but be careful: {reg['mode_why']}."
    b, low = reg["breadth_pct"], reg["breadth_pct"] <= config.BREADTH_MIN * 100
    tail = ("and that number is not growing" if b <= reg["breadth_20d_avg_pct"]
            else f"which is under the {config.BREADTH_MIN * 100:.0f} that are needed")
    return "🟡", "Careful", f"{'Only ' if low else ''}{b:.0f} of every 100 stocks are in a long uptrend, {tail}."


def mood_box(reg: dict, basket: dict | None):
    light, word, line = mood(reg)
    with st.container(border=True):
        st.markdown(f"#### {light} Market mood: {word}")
        if not reg["risk_on"] and basket and basket["trend_up"]:
            line += (f" So {explain.name('momentum_top20')} waits (its market switch is OFF). "
                     f"{explain.name('basket')} uses a different test, the Nifty 50's own trend, and that is still up.")
        st.write(line)
        with st.expander("The numbers behind the mood"):
            c = st.columns(4)
            c[0].metric("Stocks in a long uptrend", f"{reg['breadth_pct']:.0f}%")
            c[1].metric("Market switch", "ON" if reg["risk_on"] else "OFF")
            if basket:
                c[2].metric("Nifty 50 trend", "Up" if basket["trend_up"] else "Down")
            if reg.get("new_highs") is not None:
                c[3].metric("New 1-year highs / lows", f"{reg['new_highs']} / {reg['new_lows']}")
            st.markdown(bullets([
                f"**Stocks in a long uptrend:** the share of stocks whose price is above their own 200-day trend line. "
                f"Its 20-day average is {reg['breadth_20d_avg_pct']:.0f}%.",
                f"**Market switch:** ON only when that share is over {config.BREADTH_MIN:.0%} and above its 20-day "
                "average. While it is OFF, the 4-week strategy buys nothing.",
                *([f"**Nifty 50 trend:** {basket['trend_note']}. The monthly basket holds stocks only while this is up."]
                  if basket else []),
                "**New 1-year highs / lows:** how many stocks made a new 1-year high or low today. More highs is healthy."]))


# ---------------------------------------------------------------- pages

def header(title: str, as_of=None):
    st.title(title)
    st.caption((f"Prices up to **{day(as_of)}** (end of day). " if as_of else "") + DISCLAIMER)


def open_strategy(key: str):
    st.session_state["goto_strategy"] = key
    st.switch_page(PAGES["strategies"])


def action_line(key: str, recs: list[dict], reg: dict | None, basket: dict | None) -> str:
    """One sentence: what this strategy is doing today."""
    if key == "basket":
        if not basket:
            return "Not worked out yet. It appears after the next evening run."
        held, top = len(basket["paper"]["holdings"]), sum(r["in_basket"] for r in basket["ranking"])
        if basket["orders"]:
            o = basket["orders"]
            return (f"Today is the month's last trading day. On the next trading morning the basket buys "
                    f"{', '.join(o['buy']) or 'nothing'} and sells {', '.join(o['sell']) or 'nothing'}.")
        if held and not basket["trend_up"]:
            return (f"Holding {held} stocks. The Nifty 50 is below its 200-day average: if it is still below at the "
                    "month-end, all are sold and the money waits in cash.")
        if not basket["trend_up"]:
            return ("Waiting in cash. The Nifty 50 is below its 200-day average, so at the month-end the basket would "
                    "hold nothing. The list shows what it would hold otherwise.")
        if held:
            return f"Holding {held} stocks. Its next check is on the last trading day of {pd.Timestamp(basket['as_of']):%B %Y}."
        return (f"Nothing to do today. It buys once a month: next {next_buy_day(basket)}. "
                f"These {top} stocks are lined up, if they are still on top then.")
    n = sum(r["status"] == explain.BUY for r in recs)
    if recs and recs[0]["status"] == explain.WAIT:
        why = (f" (only {reg['breadth_pct']:.0f} of every 100 stocks are in a long uptrend; it needs more than "
               f"{config.BREADTH_MIN * 100:.0f}, and growing)") if reg else ""
        return (f"Waiting. The market switch is OFF{why}, so it buys nothing today. These are the {len(recs)} "
                "strongest stocks it is watching.")
    if not recs:
        h = setups.BY_NAME[key].horizon if key in setups.BY_NAME else None
        if h and meta(f"ai_status_{h}")[0] not in (None, "ok") and q(
                "SELECT 1 FROM recommendations WHERE horizon=? AND data_as_of=?", (h, latest_as_of())).empty:
            return "The AI check could not run today, so no list was made. It is tried again at the next run."
        return ("No stock fits today." if not reg or reg["risk_on"] or explain.SWITCH not in explain.info(key).steps
                else "The market switch is OFF, so no stock fits today.")
    if n:
        return f"{n} buy idea{'s' if n > 1 else ''} today, out of {len(recs)} stocks that fit."
    return f"{len(recs)} stocks fit today, but none passed every check, so there is no buy idea."


def headline(used: list[str], lists: dict, basket: dict | None) -> str:
    """The first line of the first page: is there anything to do today?"""
    new = sum(r["status"] == explain.BUY for k in used if k != "basket" for r in lists[k])
    ideas = f"{new} new buy idea{'s' if new > 1 else ''}"
    if basket and basket.get("orders") and (basket["orders"]["buy"] or basket["orders"]["sell"]):
        return f"Today: {ideas + ', and ' if new else ''}the monthly basket changes on the next trading morning."
    if new:
        return f"Today: {ideas}."
    return "Today: nothing new to buy."


def today():
    as_of = latest_as_of()
    header("Today", as_of)
    keys, s, lists, basket, reg = all_lists()
    if not as_of or not reg:
        st.info("No research run yet. It runs every weekday evening after the market closes.")
        return
    used = [k for k in keys if grade(k, s)[0] == "In use"]
    st.subheader(headline(used, lists, basket))
    st.markdown(bullets(f"**{explain.name(k)}:** {action_line(k, lists[k], reg, basket)}" for k in used))
    mood_box(reg, basket)
    st.subheader("The stocks, by strategy")
    st.caption("A strategy is a fixed rule for picking stocks. Only strategies that passed a test on past prices are "
               "used. The reason each stock is here stands beside it.")
    for k in used:
        i, recs = explain.info(k), lists[k]
        with st.container(border=True):
            a, b = st.columns([4, 1], vertical_alignment="center")
            a.markdown(f"#### {i.name}")
            a.write(f"{i.idea} Held for {i.hold}.")
            if recs:
                st.markdown(pick_table(recs[:5]))
            else:
                st.write(action_line(k, recs, reg, basket))
            if b.button(f"All {len(recs)} stocks, full reasons" if recs else "About this strategy", key=f"open_{k}",
                        width="stretch"):
                open_strategy(k)
    off = [k for k in keys if k not in used]
    st.caption(f"{len(off)} other strategies were tested and switched off because they lost money in the newest 2 "
               "years of the test on past prices. "
               "They are listed under Strategies and stocks, and explained under Does it work?")
    brief, at = meta("brief")
    if brief:
        with st.expander("The AI's short market note"):
            st.markdown(brief)
            st.caption(f"Written by an AI from end-of-day numbers and headlines, {ist(at)}. It can be wrong.")


def strategy_block(k: str, s: pd.DataFrame, recs: list[dict], basket: dict | None, reg: dict | None):
    """One strategy in full: the rule, its record, and its stocks today."""
    i = explain.info(k)
    label, colour, honest = grade(k, s)
    rule = record(k, s, basket)
    st.markdown(f"### {i.name}")
    st.markdown(f":{colour}-badge[{label}] {honest}")
    st.write(f"{i.idea} Held for {i.hold}.")
    a, b = st.columns(2, gap="large")
    with a:
        st.markdown("**How it picks**")
        st.markdown(numbered(i.steps))
        st.markdown(f"**When it buys:** {i.buy}")
        st.markdown(f"**When it sells:** {i.sell}")
    with b:
        st.markdown("**How it did before**")
        st.markdown(bullets(rule))
        st.markdown(f"**What can go wrong:** {i.weak_spot}")
    st.markdown(f"#### Its stocks today ({len(recs)})")
    st.markdown(f"**Today:** {action_line(k, recs, reg, basket)}")
    if recs:
        stock_list(k, recs, rule)
    if k == "basket" and basket:
        basket_extra(basket)


def strategies_page():
    as_of = latest_as_of()
    header("Strategies and stocks", as_of)
    keys, s, lists, basket, reg = all_lists()
    used = [k for k in keys if grade(k, s)[0] == "In use"]
    off = [k for k in keys if k not in used]
    labels = {k: f"{explain.name(k)} ({len(lists[k])})" for k in used}
    off_label, find_label = f"Switched off ({len(off)})", "Find a stock"
    goto = st.session_state.pop("goto_strategy", None)
    default = labels.get(goto) or (off_label if goto in off else None)
    if goto in off:
        st.session_state["off_pick"] = goto
    st.caption("One tab for each strategy in use, with its stocks. The number is how many stocks are on its list today.")
    tabs = st.tabs([*labels.values(), off_label, find_label], default=default)
    for tab, k in zip(tabs, used):
        with tab:
            strategy_block(k, s, lists[k], basket, reg)
    with tabs[len(used)]:
        st.write("These strategies lost money in the newest 2 years of the test on past prices, so the app does not "
                 "use them. Stocks that "
                 "fit them are still listed, but none is a buy idea. They are followed only to check that switching "
                 "the strategy off was right.")
        st.markdown("| Strategy | Why it is switched off | Stocks that fit today |\n|---|---|--:|\n" + "\n".join(
            f"| {explain.name(k)} | {cell(grade(k, s)[2])} | {len(lists[k])} |" for k in off))
        if off:
            if st.session_state.get("off_pick") not in off:
                st.session_state["off_pick"] = off[0]
            k = st.selectbox("Look inside one of them", off, key="off_pick",
                             format_func=lambda x: f"{explain.name(x)} ({len(lists[x])} stocks fit today)")
            strategy_block(k, s, lists[k], basket, reg)
    with tabs[len(used) + 1]:
        find_stock(keys, s, lists, basket)


def basket_extra(b: dict):
    """The practice basket's own money and orders."""
    p = b["paper"]
    rs = lambda v: f"₹{v:,.0f}"  # noqa: E731
    st.markdown("#### The practice basket's money")
    c = st.columns(4)
    c[0].metric("Worth now", rs(p["value"]), delta=f"{(p['value'] / b['capital'] - 1) * 100:+.2f}%" if p["trades"] else None,
                help=f"Started with a pretend {rs(b['capital'])} on {day(b['start'])}. After fees.")
    c[1].metric("In cash", rs(p["cash"]))
    c[2].metric("Stocks held", len(p["holdings"]))
    c[3].metric("Orders so far", len(p["trades"]))
    if not p["trades"]:
        st.caption(f"It started on {day(b['start'])} with a pretend {rs(b['capital'])} and has not placed an order yet.")
    pct = {"Profit / loss %": "{:+.2f}%"}
    if p["holdings"]:
        t = pd.DataFrame(p["holdings"]).rename(columns={
            "symbol": "Stock", "qty": "Shares", "bought": "Bought on", "price": "Buy price", "last": "Price now",
            "value": "Worth", "pnl_pct": "Profit / loss %"})
        st.dataframe(color(t, ["Profit / loss %"], {"Buy price": MONEY, "Price now": MONEY, "Worth": "₹{:,.0f}", **pct}),
                     hide_index=True, width="stretch")
    if p["trades"]:
        with st.expander(f"Every practice order ({len(p['trades'])})"):
            t = pd.DataFrame(p["trades"][::-1]).rename(columns={
                "date": "Date", "symbol": "Stock", "side": "Side", "qty": "Shares", "price": "Price",
                "charges": "Fees", "pnl_pct": "Profit / loss %"})
            st.dataframe(color(t, ["Profit / loss %"], {"Price": MONEY, "Fees": MONEY, **pct}),
                         hide_index=True, width="stretch")


def find_stock(keys, s, lists, basket):
    found = {}
    for k in keys:
        for r in lists[k]:
            found.setdefault(r["symbol"], []).append(r)
    if not found:
        st.info("No stock is on any list yet.")
        return
    syms = sorted(found)
    st.write(f"{len(syms)} stocks are on at least one list today. A stock that is on no list cannot be looked up here: "
             "the app has nothing to say about it.")
    sym = st.selectbox("Type or choose a stock", syms, key="stock_pick", format_func=lambda x: f"{x} · {company_name(x)}")
    recs = found[sym]
    names = ", ".join(f"**{explain.name(r['key'])}** ({r['status'].lower()})" for r in recs)
    st.write(f"{sym} is on {len(recs)} list{'s' if len(recs) > 1 else ''} today: {names}.")
    for r in recs:
        with st.container(border=True):
            detail(r, record(r["key"], s, basket))
    past = q("SELECT data_as_of, setup, status, entry, exit_price, closed_on FROM recommendations "
             "WHERE symbol=? AND status!='NO_TRADE' ORDER BY data_as_of DESC", (sym,))
    if len(past):
        st.markdown("**Earlier buy ideas for this stock (practice trades)**")
        past["setup"], past["status"] = past.setup.map(explain.name), past.status.map(STATUS).fillna(past.status)
        st.dataframe(color(past.rename(columns={"data_as_of": "Idea made on", "setup": "Strategy", "status": "Result",
                                                "entry": "Buy price", "exit_price": "Sold at", "closed_on": "Closed on"}),
                           fmt={"Buy price": MONEY, "Sold at": MONEY}), hide_index=True, width="stretch")


def proof():
    as_of = latest_as_of()
    header("Does it work?", as_of)
    s = stats()
    basket, _ = jmeta("basket")
    st.subheader("The short, honest answer")
    k = "momentum_top20"
    if k in s.index and bool(s.at[k, "enabled"]):
        top20 = (f"only just passed.** {GAIN(s.at[k, 'oos_avg_r'] * 100)} of profit for every ₹100 at risk in the newest "
                 "2 years. That is thin. Treat it as an experiment.")
    else:
        top20 = "does not pass the test now, so it is switched off.**"
    st.markdown(explain.HONEST_ANSWER.format(top20=top20))

    name = explain.name("basket")
    st.subheader(f"{name}: the monthly basket on past prices")
    h = (basket or {}).get("history")
    if not h:
        st.write("Not worked out yet. It is built by the evening run.")
    else:
        c = st.columns(4)
        c[0].metric("Growth a year", f"{h['growth_pct']:+.1f}%", delta=f"Nifty 50 {h.get('nifty_growth_pct', 0):+.1f}%",
                    delta_color="off", delta_arrow="off")
        c[1].metric("Biggest drop on the way", f"{h['worst_fall_pct']:.1f}%",
                    delta=f"Nifty 50 {h.get('nifty_worst_fall_pct', 0):.1f}%", delta_color="off", delta_arrow="off")
        c[2].metric("Months waiting in cash", f"{h['months_in_cash']} of {h['months']}")
        c[3].metric("Fees paid", f"₹{h['charges']:,.0f}", help=f"On {h['trades']:,} orders, from ₹{B['capital']:,}")
        r2 = h.get("recent")
        if r2:
            st.markdown(f"**The newest 2 years on their own** ({day(r2['from'])} to {day(r2['to'])}): the basket grew "
                        f"{r2['growth_pct']:+.1f}% a year and the Nifty 50 {r2['nifty_growth_pct']:+.1f}%. "
                        "Most of the big lead was made in 2020 and 2021.")
        if h.get("curve"):
            d = pd.DataFrame(h["curve"])
            d["date"] = pd.to_datetime(d.pop("month") + "-01") + pd.offsets.MonthEnd(0)
            st.markdown(f"**₹{B['capital']:,} put in at the start, {day(h['from'])} to {day(h['to'])}**")
            st.altair_chart(charts.lines(d.rename(columns={"basket": name, "nifty": "Nifty 50"}), "Worth (₹)", dark()),
                            width="stretch")
            st.caption("A flat blue line means the basket was waiting in cash.")
        if h.get("yearly"):
            y = pd.DataFrame(h["yearly"]).rename(columns={"year": "Year", "basket_pct": name + " %", "nifty_pct": "Nifty 50 %"})
            y["Year"] = y["Year"].astype(str)
            if pd.Timestamp(h["from"]).month > 1:
                y.loc[y.index[0], "Year"] += f" (from {pd.Timestamp(h['from']):%b})"
            y["Ahead of the Nifty?"] = (y.iloc[:, 1] > y.iloc[:, 2]).map({True: "yes", False: "no"})
            st.dataframe(color(y, list(y.columns[1:3]), {c: "{:+.1f}%" for c in y.columns[1:3]}), hide_index=True,
                         width="stretch")
        st.warning("This is a test on past prices, not a promise, and it is kinder than real life: the price history "
                   "holds only companies that still trade today, the Nifty line leaves out dividends, and no tax is "
                   "taken. A stricter test of the same rule, on data that includes the dead companies, made about 17% a "
                   "year with a worst fall of 34%. Expect closer to that, or less. The basket has no safety exit on "
                   "single stocks.")

    st.subheader("Each single-trade strategy against the test")
    st.caption("The test: 8 years of real past prices, buying the morning after the signal, with real Indian fees. "
               "The newest 2 years are kept aside as the final exam. For Strongest 20 about ten versions were compared on "
               "them, so its number is a little flattering.")
    rows = []
    for k in s.index:
        r = s.loc[k]
        rows.append({"Strategy": explain.name(k), "Used?": "yes" if r.enabled else "no",
                     "Trades tested": r.trades, "Wins out of 10": None if pd.isna(r.hit_rate) else round(r.hit_rate * 10, 1),
                     "First 6 years": None if pd.isna(r.is_avg_r) else r.is_avg_r * 100,
                     "Newest 2 years": None if pd.isna(r.oos_avg_r) else r.oos_avg_r * 100,
                     "Practice trades so far": "none yet" if pd.isna(r.live_avg_r) else GAIN(r.live_avg_r * 100)})
    t = pd.DataFrame(rows)
    money = ["First 6 years", "Newest 2 years"]
    st.dataframe(color(t, money, {**{c: GAIN for c in money}, "Trades tested": "{:,.0f}", "Wins out of 10": "{:.1f}"}),
                 hide_index=True, width="stretch", height=35 * len(t) + 38)
    st.caption(f"The three money columns show the average profit for every ₹100 a trade could lose (buy price down to "
               f"the safety exit). With a safety exit about 10% below the buy price, ₹100 at risk is a ₹1,000 trade, "
               f"so +₹3 here is about ₹30 on a ₹{config.PAPER_PER_TRADE:,} trade. A strategy is used only if it makes at "
               f"least {GAIN(config.MIN_BACKTEST_AVG_R * 100)} in both periods. Fees (about {setups.COST:.1%} to buy and "
               "sell) are already taken off.")

    st.subheader("What the practice trades say so far")
    recs = q("SELECT status, result_r FROM recommendations WHERE status!='NO_TRADE'")
    closed = recs[recs.status.isin(diary.DONE)]
    c = st.columns(4)
    c[0].metric("Buy ideas so far", len(recs))
    c[1].metric("Finished", len(closed))
    c[2].metric("Finished in profit", "—" if closed.empty else f"{(closed.result_r > 0).mean() * 10:.0f} of 10")
    c[3].metric("Needed before judging", "100 finished")
    st.caption("Fewer than about 100 finished trades cannot tell skill from luck. Every buy idea is written down on the "
               "day it is made and never edited: see Practice trades.")

    st.subheader("What the outside world says")
    st.markdown(explain.OUTSIDE_EVIDENCE)


def help_page():
    header("Help and more", latest_as_of())
    t = st.tabs(["How to use this", "Words used here", "Market numbers", "News", "Is the data fresh?"])
    with t[0]:
        st.markdown(explain.GUIDE)
    with t[1]:
        st.markdown("| Word | What it means |\n|---|---|\n" + "\n".join(f"| **{w}** | {m} |" for w, m in explain.GLOSSARY))
    o, at = jmeta("overview")
    with t[2]:
        if not o:
            st.write("No data yet.")
        else:
            st.caption(f"End-of-day numbers as of {day(o['as_of'])} · worked out {ist(at)}")
            b = o["breadth"]
            st.write(f"On that day **{b['advancers']}** stocks rose and **{b['decliners']}** fell.")
            pct = st.column_config.NumberColumn(format="%+.2f")
            idx = pd.DataFrame([{"Index": k, **v} for k, v in o["indices"].items()])
            idx["status"] = idx.get("status", pd.Series(dtype=str)).fillna("ok")
            idx = idx.rename(columns={"close": "Close", "chg_1d_pct": "1 day %", "chg_5d_pct": "5 days %",
                                      "as_of": "As of", "status": "Status"})
            st.dataframe(color(idx, ["1 day %", "5 days %"]), hide_index=True, width="stretch",
                         column_config={"1 day %": pct, "5 days %": pct})
            st.markdown("**Kinds of business: how the typical stock in each moved (%)**")
            sec = pd.DataFrame(o["sectors"]).rename(columns={"industry": "Kind of business", "ret1": "1 day", "ret20": "20 days"})
            st.dataframe(color(sec, ["1 day", "20 days"]), hide_index=True, width="stretch",
                         column_config={"1 day": pct, "20 days": pct})
    with t[3]:
        df = q("SELECT published_at, source, title, url FROM news WHERE symbol IS NULL ORDER BY published_at DESC LIMIT 60")
        if df.empty:
            st.write("No news yet.")
        for _, n in df.iterrows():
            st.markdown(f"- [{n.title}]({n.url})  \n  <small>{n.source} · {ist(n.published_at)}</small>",
                        unsafe_allow_html=True)
    with t[4]:
        system_status()


def diary_page():
    header("Practice trades")
    per = config.PAPER_PER_TRADE
    st.caption(f"Every buy idea from a single-trade strategy is written here on the day it is made, with a pretend "
               f"₹{per:,} put into it. Nothing is edited or deleted afterwards. Open trades are valued at the latest "
               "closing price; closed trades at their real exit, after fees. The monthly basket keeps its own "
               "money: see its tab under Strategies and stocks.")
    recs = q("SELECT * FROM recommendations WHERE status!='NO_TRADE' ORDER BY data_as_of DESC, id DESC")
    rejected = q("SELECT *, win_prob AS confidence FROM candidates WHERE recommended=0 AND horizon!='intraday' ORDER BY data_as_of DESC, id DESC")
    counts = recs.horizon.value_counts()
    seen = [h for h in LABEL if h != "intraday" or counts.get(h, 0)]
    views = {f"All buy ideas ({len(recs)})": None, **{f"{LABEL[h]} ({counts.get(h, 0)})": h for h in seen},
             f"Not picked, only followed ({len(rejected)})": "rejected"}
    view = views[st.radio("Show", list(views), horizontal=True, key="diary_view")]
    if view == "rejected":
        recs = rejected
        st.warning("These fit a strategy but were NOT buy ideas (the strategy is switched off, the AI said skip, or "
                   "another check failed). They are followed only to check that leaving them out was right.")
        kinds = [LABEL[h] for h in LABEL if (recs.horizon == h).any()]
        if len(kinds) > 1:
            split = st.radio("Kind", ["All", *kinds], horizontal=True, key="diary_rejected_horizon")
            if split != "All":
                recs = recs[recs.horizon.map(LABEL) == split]
    elif view:
        recs = recs[recs.horizon == view]
    if recs.empty:
        st.info("Nothing here yet. Entries appear by themselves after the evening run, on days a stock passes every check.")
        return
    before = len(recs)
    recs = diary.rescale(recs, q("SELECT symbol, seen_on, ratio FROM splits"))
    recs = diary.drop_repeats(recs).sort_values(["data_as_of", "id"], ascending=False)
    if before > len(recs):
        st.caption(f"{before - len(recs):,} repeat entries left out: the same stock matched again while its earlier "
                   "entry was still open, so it is counted once.")
    live_rows = recs[recs.status == "OPEN"]
    prices = pd.DataFrame(columns=["symbol", "date", "close"])
    if len(live_rows):
        marks = ",".join("?" * live_rows.symbol.nunique())
        prices = q(f"SELECT symbol, date, close FROM prices WHERE symbol IN ({marks}) AND date>?",
                   (*live_rows.symbol.unique(), live_rows.data_as_of.min()))
    nifty = q("SELECT date, close FROM prices WHERE symbol='^NSEI' AND date>=? ORDER BY date", (recs.data_as_of.min(),))
    d = diary.build(recs, prices, nifty)
    d["setup_name"] = d.setup.map(explain.name)
    m = diary.summary(d)
    pc = lambda v: "—" if v is None or pd.isna(v) else f"{v:+.2f}%"  # noqa: E731
    rs = lambda v: f"₹{v:,.0f}"  # noqa: E731
    dl = lambda v: GAIN(v).replace("−", "-")  # noqa: E731 - Streamlit colours a delta red only on a plain minus
    c = st.columns(4)
    c[0].metric("Stocks followed" if view == "rejected" else "Buy ideas so far", m["calls"])
    c[1].metric("Total profit / loss", GAIN(m["total"]),
                delta=f"{m['total'] / m['invested'] * 100:+.2f}%" if m["invested"] else None,
                help=f"Closed plus still running, on ₹{m['invested']:,} of pretend money")
    c[2].metric("Closed trades in profit", "—" if m["accuracy"] is None else f"{m['accuracy'] / 10:.0f} of 10",
                help=f"{m['won']} won, {m['lost']} lost, of {m['closed']} closed")
    if m["invested"] and pd.notna(m["nifty"]):
        c[3].metric("Against the Nifty 50", GAIN(m["beat"]), delta="ahead" if m["beat"] >= 0 else "-behind",
                    help="Profit minus what the same money made if simply put in the Nifty 50 for the same days. "
                         "Below zero = just buying the index was better.")
    if view == "rejected":
        st.caption(f"Only {m['closed']} of these have finished. Fewer than about 100 cannot tell skill from luck, so "
                   "this does not show that leaving them out was wrong.")
    with st.expander("More numbers"):
        c = st.columns(6)
        c[0].metric("Open now", m["open"] + m["waiting"], help="Still running, or waiting for the next session to enter")
        c[1].metric("Closed", m["closed"])
        c[2].metric("Target hit", m["target_hit"])
        c[3].metric("Safety exit hit", m["stop_hit"])
        c[4].metric("Money put in", rs(m["invested"]), help=f"₹{per:,} for every trade entered, open or closed")
        c[5].metric("Worth today (open)", rs(m["open_value"]), delta=dl(m["running"]) if m["open"] else None)
        c = st.columns(6)
        c[0].metric("Booked (closed)", GAIN(m["booked"]))
        c[1].metric("Running (open)", GAIN(m["running"]))
        c[2].metric("Average winning trade", pc(m["avg_win"]))
        c[3].metric("Average losing trade", pc(m["avg_loss"]))
        c[4].metric("Best / worst trade", f"{pc(m['best'])} / {pc(m['worst'])}")
        if m["invested"] and pd.notna(m["nifty"]):
            c[5].metric("Trades that beat the Nifty", f"{m['beat_share']:.0f}%")
        st.caption(f"Sold by time or exit rule: {m['other_exit']} · order never filled: {m['not_filled']} · "
                   f"average days held: {'—' if m['avg_days'] is None else round(m['avg_days'], 1)}")

    names = {"open": "Open", "waiting": "Enters next session", "not filled": "Order not filled"}
    d["Result"] = d.state.map(names).where(d.state != "closed", d.status.map(STATUS))
    fmt = {"Buy price": MONEY, "Safety exit": MONEY, "Target": MONEY, "Price now": MONEY, "Sold at": MONEY,
           "Profit / loss %": "{:+.2f}%", "Profit / loss ₹": GAIN, PER100: GAIN, "Days held": "{:.0f}",
           "Days in trade": "{:.0f}", "Room to safety exit": "{:.1f}%", "Accuracy": PCT}
    fmt |= {"Nifty 50 same days %": "{:+.2f}%", "Beat Nifty 50 by ₹": GAIN}
    signed = ["Profit / loss %", "Profit / loss ₹", PER100, "Nifty 50 same days %", "Beat Nifty 50 by ₹"]

    live = d[d.state.isin(["open", "waiting"])]
    st.subheader(f"Open trades ({len(live)})")
    if live.empty:
        st.write("No open trades right now.")
    else:
        sign = live.direction.map({"BUY": 1, "SELL": -1})
        now = live.last_price.fillna(live.entry)  # entered on the latest day: no later price yet
        t = pd.DataFrame({"Idea made on": live.data_as_of, "Stock": live.symbol, "Company": live["name"],
                          "Strategy": live.setup_name, "Buy price": live.entry, "Price now": now,
                          "Profit / loss %": live.pnl_pct, "Profit / loss ₹": live.pnl_rs,
                          "Nifty 50 same days %": live.nifty_pct, "Safety exit": live.stop,
                          "Room to safety exit": sign * (now / live.stop - 1) * 100,
                          "Days in trade": live.days, "Sell after (days)": live.hold_days, "Result": live.Result})
        if len(t) > 1000:
            st.caption(f"Showing the newest 1,000 of {len(t):,} open trades.")
        st.dataframe(color(t.head(1000), signed, fmt), hide_index=True, width="stretch", column_config={
            "Room to safety exit": st.column_config.Column(help="How far the price can still fall before the safety exit sells it")})

    done = d[d.state == "closed"].sort_values("closed_on")
    if len(done):
        st.subheader("Money over time (closed trades)")
        by_day = done.groupby("closed_on")[["pnl_rs", "nifty_rs"]].sum().cumsum().reset_index()
        by_day["date"] = pd.to_datetime(by_day.pop("closed_on"))
        st.altair_chart(charts.lines(by_day.rename(columns={"pnl_rs": "Not-picked stocks" if view == "rejected" else "Practice trades", "nifty_rs": "Same money in the Nifty 50"}),
                                     "Profit / loss (₹)", dark()), width="stretch")
        with st.expander("Where the results come from"):
            band = (done.confidence < config.MIN_WIN_PROB * 100).map(
                {True: f"Under {config.MIN_WIN_PROB:.0%}", False: f"{config.MIN_WIN_PROB:.0%} and above"})
            groups = [(done.setup_name, "Strategy"), (done.closed_on.str[:7], "Month closed"),
                      (band, "The strategy's past win rate")]
            if "ai_verdict" in done:
                groups.append((done.ai_verdict, "AI verdict"))
            if "health" in done and done.health.notna().any():
                groups.append((done.health.fillna("not checked"), "Company health"))
            for col, label in groups:
                g = done.groupby(col.rename(label)).agg(
                    **{"Closed trades": ("id", "count"), "Accuracy": ("pnl_pct", lambda x: (x > 0).mean() * 100),
                       "Profit / loss ₹": ("pnl_rs", "sum"), "Profit / loss %": ("pnl_pct", "mean"),
                       "Beat Nifty 50 by ₹": ("beat_rs", "sum")})
                st.dataframe(color(g, signed, fmt), width="stretch",
                             column_config={"Profit / loss %": st.column_config.Column(help="Average per trade")})

    st.subheader(f"Every entry, newest first ({len(d)})")
    pick = st.multiselect("Show", sorted(d.Result.dropna().unique()), key="diary_filter", placeholder="All results")
    v = d[d.Result.isin(pick)] if pick else d
    if len(v) > 1000:  # the table shows the newest 1,000; the download has everything
        st.caption(f"Showing the newest 1,000 of {len(v):,}. Use the download for all of them.")
    t = pd.DataFrame({"Idea made on": v.data_as_of, "Stock": v.symbol, "Company": v["name"], "Strategy": v.setup_name,
                      "Buy price": v.entry, "Safety exit": v.stop, "Target": v.target,
                      "Result": v.Result, "Closed on": v.closed_on, "Sold at": v.exit_price,
                      "Price now": v.last_price.where(v.state == "open"), "Days held": v.days,
                      "Profit / loss %": v.pnl_pct, "Profit / loss ₹": v.pnl_rs, PER100: v.per100,
                      "Nifty 50 same days %": v.nifty_pct, "Beat Nifty 50 by ₹": v.beat_rs,
                      "Strategy's past win rate": v.confidence})
    st.dataframe(color(t.head(1000), signed, {**fmt, "Strategy's past win rate": PCT}), hide_index=True,
                 width="stretch", column_config={PER100: st.column_config.Column(help=PER100_HELP)})
    st.download_button("Download the diary (CSV)", t.to_csv(index=False), "trade_diary.csv", "text/csv")


IST = "Asia/Kolkata"
JOB_WORDS = {"eod": "Evening research run", "premarket": "Morning market note", "news": "News fetch",
             "backtest": "Weekly strategy test"}


def _cron_today(cron: str, now: pd.Timestamp):
    """(label, today's scheduled time or None) for the simple 'M H * * D' crons in embarko.json."""
    m, h, _, _, days = cron.split()[:5]
    if h == "*":
        return f"every hour at :{int(m):02d}", None
    wd = (now.day_of_week + 1) % 7  # cron: 0 = Sunday
    on = days == "*" or (wd in range(int(days.split("-")[0]), int(days.split("-")[-1]) + 1))
    names = {"*": "daily", "1-5": "Mon-Fri", "0": "Sun"}
    label = f"{int(h):02d}:{int(m):02d} {names.get(days, days)}"
    return label, now.normalize() + pd.Timedelta(hours=int(h), minutes=int(m)) if on else None


def system_status():
    st.caption("The jobs that fetch prices and build the lists. If one is late or failed, the pages show older data.")
    now = pd.Timestamp.now(tz=IST)
    sched = json.loads((Path(__file__).resolve().parent.parent / "embarko.json").read_text())["schedules"]
    runs = q("SELECT job, started_at, ok, message FROM runs WHERE id IN (SELECT MAX(id) FROM runs GROUP BY job)")
    last = {r.job: r for r in runs.itertuples()}
    running = getattr(sys.modules.get("__main__"), "_running", {})  # set by main.py's worker thread
    rows = []
    for s in sched:
        job = s["path"].rsplit("/", 1)[-1]
        label, due = _cron_today(s["cron"], now)
        r = last.get(job)
        at = pd.Timestamp(r.started_at).tz_convert(IST) if r else None
        if job in running:
            status = "🔵 running"
        elif at is not None and at.date() == now.date():
            status = "✅ done" if r.ok else "❌ failed"
        elif due is None and label.startswith("every"):
            status = "⚠️ late" if at is None or now - at > pd.Timedelta(hours=2) else "✅ done"
        elif due is None:
            status = "— not today"
        else:
            status = "⚠️ missed" if now > due + pd.Timedelta(minutes=15) else "⏳ waiting"
        rows.append({"Job": JOB_WORDS.get(job, job), "When (IST)": label, "Today": status,
                     "Last run (IST)": at.strftime("%d %b %Y, %I:%M %p") if at is not None else "never",
                     "Last result": ("ok" if r.ok else "failed · " + str(r.message)[:120]) if r else ""})
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch",
                 column_config={"Last result": st.column_config.TextColumn(width="large")})
    st.caption(f"Checked {now.strftime('%d %b, %I:%M %p')} IST. A job takes a few minutes after its time; "
               "a full evening run can take up to an hour.")


PAGES = {
    "today": st.Page(today, title="Today", icon="⭐", default=True),
    "strategies": st.Page(strategies_page, title="Strategies and stocks", icon="🧭", url_path="strategies"),
    "proof": st.Page(proof, title="Does it work?", icon="✅", url_path="proof"),
    "diary": st.Page(diary_page, title="Practice trades", icon="📒", url_path="diary"),
    "help": st.Page(help_page, title="Help and more", icon="📖", url_path="help"),
}
st.navigation(list(PAGES.values())).run()
