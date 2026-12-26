"""Plain words for the dashboard: what each strategy is, and why a stock is on its list.

Pure functions over numbers the evening run already stored. Nothing here fetches, ranks or decides.
The strategy texts must stay true to the code in setups.py and basket.py: change a rule there, change its words here.
"""
import math
from dataclasses import dataclass

import pandas as pd

from stockkk import config, costs

B = config.BASKET
PER = config.PAPER_PER_TRADE
FEES = round(costs.round_trip(PER, config.MIN_TRADED_VALUE) * PER, -1)  # rupees to buy and sell one practice trade


@dataclass(frozen=True)
class Info:
    name: str          # plain name shown everywhere
    idea: str          # one sentence a beginner can repeat
    steps: tuple       # how it picks, in order
    buy: str
    sell: str
    hold: str          # how long a stock usually stays
    weak_spot: str     # when it loses
    group: str = "calls"   # "basket" = a monthly list held together; "calls" = single trades with a stop-loss


SWITCH = (f"The market switch must be ON: more than {config.BREADTH_MIN:.0%} of stocks are above their 200-day "
          "average price, and that share is growing.")
ATR_STOP = "Safety exit: sell if the price falls about three normal days' worth of movement below the buy price."

CATALOGUE: dict[str, Info] = {
    "basket": Info(
        "Steady climbers",
        "Own the well-traded stocks that rose the most over the past year, and rose steadily instead of in one jump.",
        (f"Start with the {B['universe']} most traded shares in India.",
         f"Keep the {B['pool']} that rose the most over 12 months (the newest month is left out).",
         f"From those, hold the {B['holdings']} that climbed most steadily: many small up days, few down days.",
         f"A stock already held stays as long as it is still in the top {B['buffer']}."),
        "On the first trading day of a month, at the opening price, in equal amounts.",
        f"Once a month: sell what dropped out of the top {B['buffer']}. If the Nifty 50 is below its "
        f"{B['sma']}-day average at a month-end, sell everything and wait in cash.",
        "months",
        "It falls hard when last year's winners suddenly turn (sharp market reversals), and it has no safety exit "
        "on single stocks.",
        "basket"),
    "momentum_top20": Info(
        "Strongest 20",
        "Buy the 20 strongest stocks right now and hold each for about four weeks.",
        (f"Start with the {config.MOM_UNIVERSE} most traded shares.",
         "Score each by how much it rose in 6 and 12 months, compared with how jumpy it is.",
         f"Take the top {config.MOM_TOP}.", SWITCH),
        "Next morning at the opening price.",
        "After 21 trading days (about 4 weeks). " + ATR_STOP,
        "about 4 weeks",
        "It loses when strong stocks cool off together, and it gives no trades at all while the market switch is off."),
    "momentum_top20_soft": Info(
        "Strongest 20 in a shaky market",
        "The same 20 strongest stocks, but bought on days when the market is only half healthy.",
        ("The same score as Strongest 20.",
         "Only on days the market switch is OFF but the market is not in 'wait' mode."),
        "Next morning at the opening price.",
        "After 21 trading days. " + ATR_STOP,
        "about 4 weeks",
        "This was a test of buying in weaker markets. It lost money on the newest two years, so it is not used."),
    "rs_leader_swing": Info(
        "3-month leaders (4 weeks)",
        "Buy stocks that beat 9 out of 10 others over the last three months.",
        ("Beat 90% of all stocks over 3 months, measured against the Nifty 50.",
         "Price above its 50-day average.", "Not overheated (heat score under 70).", SWITCH),
        "Next morning at the opening price.",
        "After 21 trading days. " + ATR_STOP,
        "about 4 weeks",
        "After real charges it made nothing on the newest two years."),
    "rs_leader_position": Info(
        "3-month leaders (2 months)",
        "The same three-month leaders, held for about two months.",
        ("Beat 90% of all stocks over 3 months.", "Price above its 50-day average.",
         "Not overheated (heat score under 70).", SWITCH),
        "Next morning at the opening price.",
        "After 42 trading days. " + ATR_STOP,
        "about 2 months",
        "It lost a little on the newest two years."),
    "high52_trend": Info(
        "Near the year's high",
        "Buy stocks trading close to their highest price of the past year and ride the trend.",
        ("Price within 2% of its 1-year high.", "50-day average above the 200-day average (a long uptrend).",
         "Not overheated (heat score under 75).", SWITCH),
        "Next morning at the opening price.",
        "On the first close below the 50-day average, or after 6 months. " + ATR_STOP,
        "up to 6 months",
        "It worked well years ago and stopped working on the newest two years."),
    "oversold_bounce": Info(
        "Quick dip bounce",
        "Buy a rising stock right after a sharp two-day drop and sell on a small bounce.",
        ("A sharp two-day fall (2-day heat score under 5).", "Still in a long uptrend."),
        "Next morning at the opening price.",
        "At a small fixed gain, at the safety exit, or after 5 days.",
        "up to 5 days",
        "It wins often, but the wins are so small that charges eat them."),
    "volume_breakout-old-str1": Info(
        "Old pattern: breakout on big volume",
        "Buy when a stock closes above its 20-day high on unusually heavy trading.",
        ("Close above the highest price of the last 20 days.", "Trading volume at least 1.5 times normal.",
         "Price above its 50-day average."),
        "Next morning at the opening price.", "At a fixed target, the safety exit, or after 15 days.", "up to 3 weeks",
        "A popular chart pattern. It lost money on the newest two years."),
    "ema20_pullback-old-str1": Info(
        "Old pattern: dip to the 20-day average",
        "Buy a rising stock when it dips to its 20-day average and bounces.",
        ("A long uptrend.", "Dipped to the 20-day average and closed back above it.", "Heat score between 40 and 60."),
        "Next morning at the opening price.", "At a fixed target, the safety exit, or after 10 days.", "up to 2 weeks",
        "A popular chart pattern. It lost money on the newest two years."),
    "rsi_reversal-old-str1": Info(
        "Old pattern: bounce from oversold",
        "Buy when a beaten-down stock starts to recover.",
        ("Heat score climbs back above 30.", "Price still above its 200-day average."),
        "Next morning at the opening price.", "At a fixed target, the safety exit, or after 10 days.", "up to 2 weeks",
        "A popular chart pattern. It lost money on the newest two years."),
    "macd_momentum-old-str1": Info(
        "Old pattern: trend turns up (MACD)",
        "Buy when the short-term trend line crosses up.",
        ("The MACD line crosses above its signal line, below zero.", "Price above its 20-day average.",
         "Volume above normal."),
        "Next morning at the opening price.", "At a fixed target, the safety exit, or after 15 days.", "up to 3 weeks",
        "A popular chart pattern. It lost money on the newest two years."),
    "high52_momentum-old-str1": Info(
        "Old pattern: year's high, fixed target",
        "Buy near the 1-year high and sell at a fixed target.",
        ("Price within 2% of its 1-year high.", "50-day average above the 200-day average."),
        "Next morning at the opening price.", "At a fixed target, the safety exit, or after about 6 months.",
        "up to 6 months",
        "It worked years ago and stopped working on the newest two years."),
}
RETIRED_NAMES = {"leader_dip_intraday": "Same-day dip buy (retired)", "nr7_breakout-old-str1": "Same-day breakout (retired)"}


def info(key: str) -> Info:
    """A strategy's plain description; an unknown strategy still gets a card instead of a crash."""
    return CATALOGUE.get(key) or Info(RETIRED_NAMES.get(key, key), "No description yet.", (), "", "", "", "")


def name(key: str) -> str:
    return info(key).name


def rs(v) -> str:
    return "—" if v is None or pd.isna(v) else f"₹{v:,.2f}" if abs(v) < 1000 else f"₹{v:,.0f}"


def pct(v, signed=True) -> str:
    """A fraction as a percent: 0.084 -> '+8%'."""
    return "—" if v is None or pd.isna(v) else f"{v * 100:+.0f}%" if signed else f"{v * 100:.0f}%"


def out_of_10(p) -> str:
    """A chance as people count it: 0.52 -> 'about 5 in 10'."""
    return "unknown" if p is None or pd.isna(p) else f"about {round(p * 10)} in 10"


def _has(i: dict, *keys) -> bool:
    return all(i.get(k) is not None for k in keys)


def why(setup: str, facts: dict | None) -> list[str]:
    """Why this stock matched this strategy on that day: each rule with the stock's own number.
    Lines whose number was not stored are left out, never guessed."""
    i = (facts or {}).get("indicators") or {}
    out = []
    add = out.append
    if setup.startswith("momentum_top20") and _has(i, "mom_pos"):
        tie = "" if float(i["mom_pos"]).is_integer() else "tied near "  # equal scores share a place, e.g. 2.5
        add(f"It is {tie}number {math.ceil(i['mom_pos'])} of the {config.MOM_UNIVERSE} most traded shares for strength "
            f"(the top {config.MOM_TOP} qualify).")
    if setup.startswith(("momentum_top20", "rs_leader")) and _has(i, "ret126", "ret252"):
        add(f"Its price moved {pct(i['ret126'])} in 6 months and {pct(i['ret252'])} in 12 months.")
    if setup.startswith("rs_leader"):
        if _has(i, "rs_rank"):
            add(f"Over 3 months it beat {i['rs_rank'] * 100:.0f} of every 100 stocks (90 needed).")
        if _has(i, "close", "ema50"):
            add(f"Its price {rs(i['close'])} is above its 50-day average {rs(i['ema50'])}: the short trend is up.")
        if _has(i, "rsi"):
            add(f"It is not overheated: heat score {i['rsi']:.0f} (must be under 70).")
    if setup.startswith("high52"):
        if _has(i, "close", "high52"):
            add(f"Its price {rs(i['close'])} is {abs(i['close'] / i['high52'] - 1) * 100:.1f}% from its 1-year high "
                f"{rs(i['high52'])} (must be within 2%).")
        if _has(i, "ema50", "ema200"):
            add(f"Its 50-day average {rs(i['ema50'])} is above its 200-day average {rs(i['ema200'])}: a long uptrend.")
    if setup == "oversold_bounce":
        if _has(i, "rsi2"):
            add(f"It fell sharply in two days: 2-day heat score {i['rsi2']:.0f} (must be under 5).")
        if _has(i, "close", "ema50", "ema200"):
            add(f"The long trend is still up: price {rs(i['close'])}, 50-day average {rs(i['ema50'])}, "
                f"200-day average {rs(i['ema200'])}.")
    if setup.startswith("volume_breakout"):
        if _has(i, "close", "resistance"):
            add(f"It closed at {rs(i['close'])}, above its 20-day high {rs(i['resistance'])}.")
        if _has(i, "volume", "vol20") and i["vol20"]:
            add(f"Trading was {i['volume'] / i['vol20']:.1f} times the normal volume (1.5 times needed).")
    if setup.startswith("ema20_pullback") and _has(i, "close", "ema20", "rsi"):
        add(f"It dipped to its 20-day average {rs(i['ema20'])} and closed back above it at {rs(i['close'])}; "
            f"heat score {i['rsi']:.0f} (40 to 60 needed).")
    if setup.startswith("rsi_reversal") and _has(i, "rsi", "close", "ema200"):
        add(f"Its heat score climbed back above 30 (now {i['rsi']:.0f}) while the price {rs(i['close'])} stays above "
            f"its 200-day average {rs(i['ema200'])}.")
    if setup.startswith("macd_momentum") and _has(i, "close", "ema20"):
        add(f"Its short-term trend line just crossed up, with the price {rs(i['close'])} above its 20-day average "
            f"{rs(i['ema20'])}.")
    if setup.startswith(("momentum_top20", "rs_leader", "high52_trend")) and _has(i, "breadth"):
        add(f"Market that day: {i['breadth'] * 100:.0f}% of stocks were above their 200-day average.")
    return out


def sell_day(as_of, hold_days) -> str:
    """Roughly when a time exit falls: weekdays only, holidays not known, so 'around'."""
    return (pd.Timestamp(as_of) + pd.offsets.BDay(int(hold_days))).strftime("%d %b %Y")


def plan(r) -> list[str]:
    """What the strategy does with one match, in order. `r` has entry, stop, target, hold_days, exit_note, trigger,
    and data_as_of when the sell day should be named."""
    risk = abs(r["entry"] - r["stop"]) / r["entry"] * 100
    how = (f"Buy: place an order at {rs(r['entry'])} for the next trading day. If the price never reaches it, do nothing."
           if r.get("trigger") else f"Buy: next morning at the opening price (it closed at {rs(r['entry'])}).")
    out = [how, f"Safety exit: sell if it falls to {rs(r['stop'])}, about {risk:.0f}% below the buy price. "
                f"On ₹{PER:,} that is a loss of about ₹{risk / 100 * PER:,.0f}, plus about ₹{FEES:,.0f} of fees."]
    if r.get("target") is not None and not pd.isna(r["target"]):
        out.append(f"Take profit: sell if it rises to {rs(r['target'])} "
                   f"(a gain of about {abs(r['target'] / r['entry'] - 1) * 100:.0f}%).")
    when = f", around {sell_day(r['data_as_of'], r['hold_days'])}" if r.get("data_as_of") else ""
    note = r.get("exit_note")
    note = note.strip() if isinstance(note, str) else ""  # a missing note comes from the database as None or NaN
    if note and not note.lower().startswith(("fixed target", "time exit")):
        out.append(f"Sell signal: {note[0].lower()}{note[1:]}")
    else:
        out.append(f"Sell date: after {int(r['hold_days'])} trading days{when}, at whatever the price is then.")
    return out


HEALTH_WORDS = {"quality": "profit earned on the owners' money", "growth": "sales and profit growth", "debt": "debt level"}
LEAN_WORDS = {"for": "good", "against": "poor", "mixed": "mixed", "neutral": "middling"}
HEALTH_LABEL = {"strong": "Strong", "ok": "Okay", "weak": "Weak", "unknown": "Not enough numbers"}


def health(label, note) -> str:
    """'strong', 'quality for, growth against' -> 'Strong: profit earned on the owners' money good, ...'."""
    head = HEALTH_LABEL.get(label, "Not checked")
    parts = []
    for bit in (note or "").split(","):
        k, _, v = bit.strip().partition(" ")
        if k in HEALTH_WORDS:
            parts.append(f"{HEALTH_WORDS[k]} {LEAN_WORDS.get(v, v)}")
    return head + (": " + ", ".join(parts) if parts else "")


def company(f: dict | None) -> list[str]:
    """The company's own numbers, each with what it means. Missing numbers are skipped."""
    f = f or {}
    out = []
    if f.get("market_cap"):
        cr = f["market_cap"] / 1e7
        size = "a large company" if cr >= 100_000 else "a mid-sized company" if cr >= 30_000 else "a smaller company"
        out.append(f"Size: about ₹{cr:,.0f} crore, {size}.")
    if f.get("pe"):
        out.append(f"Price is {f['pe']:.0f} times one year's profit (P/E). Higher means buyers expect more growth.")
    if f.get("roe") is not None:
        out.append(f"It earns ₹{f['roe'] * 100:.0f} a year on every ₹100 of the owners' money (ROE). Over 15 is good.")
    if f.get("revenue_growth") is not None:
        out.append(f"Sales changed {pct(f['revenue_growth'])} against the same quarter last year.")
    if f.get("earnings_growth") is not None:
        out.append(f"Profit changed {pct(f['earnings_growth'])} against the same quarter last year.")
    if f.get("debt_to_equity") is not None:
        out.append(f"Debt is ₹{f['debt_to_equity']:.0f} for every ₹100 of the owners' money. Under 30 is low.")
    return out


BUY, OWNED, WAIT, NO = "Buy idea", "Owned", "Waiting", "Not picked"  # the only status words the dashboard uses


def verdict(recommended, facts: dict | None) -> tuple[str, str]:
    """(status, reason) for one match of a single-trade strategy."""
    if recommended:
        return BUY, "It fits the strategy and passed every check."
    blocked = (facts or {}).get("blocked") or []
    return NO, ("Not picked because " + " and ".join(blocked) + "." if blocked
                else "Not picked: it did not pass every check.")


def short(setup: str, facts: dict | None) -> str:
    """The reason in one line, for lists."""
    i = (facts or {}).get("indicators") or {}
    if setup.startswith("momentum_top20") and _has(i, "mom_pos"):
        rise = f"; up {pct(i['ret126'], False)} in 6 months, {pct(i['ret252'], False)} in 12" if _has(i, "ret126", "ret252") else ""
        return f"Top {config.MOM_TOP} of {config.MOM_UNIVERSE} for strength{rise}"
    if setup.startswith("rs_leader") and _has(i, "rs_rank"):
        return f"Beat {i['rs_rank'] * 100:.0f} of every 100 stocks over 3 months"
    if setup.startswith("high52") and _has(i, "close", "high52"):
        return f"{abs(i['close'] / i['high52'] - 1) * 100:.1f}% from its 1-year high"
    if setup == "oversold_bounce" and _has(i, "rsi2"):
        return f"Sharp two-day fall in an uptrend (2-day heat score {i['rsi2']:.0f})"
    if setup.startswith("volume_breakout") and _has(i, "volume", "vol20") and i["vol20"]:
        return f"New 20-day high on {i['volume'] / i['vol20']:.1f} times the normal trading"
    if setup.startswith("ema20_pullback") and _has(i, "ema20"):
        return f"Dipped to its 20-day average {rs(i['ema20'])} and bounced"
    if setup.startswith("rsi_reversal") and _has(i, "rsi"):
        return f"Recovering from a cold spell (heat score back to {i['rsi']:.0f})"
    if setup.startswith("macd_momentum"):
        return "Its short-term trend line just turned up"
    return info(setup).idea


def basket_short(r: dict) -> str:
    steady = (f"; rose on {r['up_days_pct']:.0f} and fell on {r['down_days_pct']:.0f} of every 100 days"
              if r.get("up_days_pct") is not None else "")
    return f"Up {r['ret_12_1_pct']:.0f}% from 12 months ago to 1 month ago{steady}"


def basket_why(r: dict) -> list[str]:
    """Why one stock sits where it does in the monthly basket's ranking. `r` is a row of the stored ranking."""
    out = [f"Busy: about ₹{r['traded_cr']:,.0f} crore of it changes hands every day. (It must be one of the "
           f"{B['universe']} most traded.)",
           f"Rose a lot: ₹100 put in 12 months ago had become ₹{100 + r['ret_12_1_pct']:,.0f} a month ago. (It must be "
           f"one of the {B['pool']} biggest risers. The newest month is left out on purpose: very fresh jumps often fade.)"]
    place = f"That makes it number {r['rank']} for steadiness. The top {B['holdings']} are held"
    if r["rank"] > B["holdings"]:
        place += f"; numbers {B['holdings'] + 1} to {B['buffer']} are reserves, kept only if already owned."
    elif not r.get("in_basket", True):  # a full basket: owned stocks keep their place down to the buffer rank
        place += ", but the basket is full for now."
    else:
        place += "."
    if r.get("up_days_pct") is not None:
        out.append(f"Rose steadily: it went up on {r['up_days_pct']:.0f} of every 100 trading days and down on "
                   f"{r['down_days_pct']:.0f}. {place}")
    else:
        out.append(f"Rose steadily: many small up days, few down days. {place}")
    return out

GUIDE = f"""
**What this app is.** Every weekday evening, after the market closes, it reads the day's prices of Indian stocks
and checks a few fixed rules (strategies). It lists the stocks each rule picks and says why. It uses pretend
money only, so you can watch how the rules do before trusting them.

**How to use it in two minutes**

1. Open **Today**. The first line says if there is anything to do. Then read the market mood.
2. Under each strategy you see its top stocks, with the reason beside each one.
3. Open **Strategies and stocks** for a strategy's full rule, its past results and every stock on its list.
   Choose a stock there to see everything about it: the reason, the plan, the company, the news.
4. Open **Does it work?** before believing any of it.

**The four status words**

- **{BUY}**: the stock passed every check today. For the monthly basket it only means: in the top
  {B['holdings']} on the month's last trading day (no company or AI check is used there).
- **{OWNED}**: practice money is already in it: the basket holds it, or an earlier buy idea is still open.
- **{WAIT}**: the rule likes it, but it is not time to buy (the market is weak, or the monthly buy day has not come).
- **{NO}**: it fits a rule but failed a check. The reason is written next to it.

**Three things to keep in mind**

- A stock on a list is not a promise. Even a good rule loses on about half of its trades.
- Prices are from the end of the day. Nothing here is live, so same-day (intraday) trading is not covered.
- This is practice and research. It is not advice to buy or sell.
"""

GLOSSARY = [
    ("Strategy", "A fixed rule for picking stocks. The same rule every day, no feelings."),
    ("Monthly basket", f"A group of {B['holdings']} stocks bought together and checked once a month."),
    ("Single trade", "One stock bought alone, with its own safety exit and its own end date."),
    (BUY, "The stock passed every check today: a strategy in use, the company check and the AI check. For the "
          f"monthly basket it only means: in the top {B['holdings']} on the month's last trading day."),
    (WAIT, "The rule likes the stock, but it is not time to buy yet."),
    (NO, "The stock fits a rule but failed a check. It is shown, with the reason, but it is not a buy idea."),
    (OWNED, "Practice money is already in it: the basket holds it, or an earlier buy idea is still open."),
    ("Practice money", "Pretend money. The app records what would have happened. No real order is ever placed."),
    ("Safety exit", "A price chosen before buying (also called a stop-loss). If the stock falls to it, the rule sells, "
                    "to keep the loss small."),
    ("Target", "A price at which a rule sells to take the profit. Most rules here have no target and sell by date."),
    ("Wins out of 10", "Of every 10 past trades of a strategy, how many made money. About 5 is normal. It is the "
                       "strategy's number, not one stock's."),
    ("Per ₹100 at risk", "The average profit for every ₹100 a trade could lose (buy price down to the safety exit). "
                         "+₹5 is a small edge. Below zero means the rule loses money."),
    ("Test on past prices", "Running a rule over 8 years of old prices to see what it would have made (a backtest)."),
    ("Newest 2 years", "The part of the old prices kept aside as the final exam. For Strongest 20 about ten "
                       "versions were compared on it, so even this number is a little flattering."),
    ("Market switch", f"ON when more than {config.BREADTH_MIN:.0%} of stocks are above their 200-day average and that "
                      "share is growing. When it is OFF the single-trade strategies buy nothing."),
    ("200-day average", "The average price of the last 200 trading days. Price above it = a long uptrend."),
    ("Stocks in a long uptrend", "The share of all stocks whose price is above their own 200-day trend line (an "
                                 "average that leans a little more on recent prices)."),
    ("Nifty 50", "An index of India's 50 biggest companies. The simple yardstick: did a rule beat just buying this?"),
    ("Index fund", "A fund that simply owns every stock of an index such as the Nifty 50, for a very small fee."),
    ("Strength (momentum)", "How much a stock rose over the last 6 to 12 months. Strong stocks often stay strong for a while."),
    ("Steadiness", "Whether a stock rose through many small up days (steady) or one big jump (not steady)."),
    ("Heat score (RSI)", "A 0 to 100 gauge of how fast a price rose lately. Over 70 is hot, under 30 is cold."),
    ("Company health", "Three checks on the company's own numbers: profit on the owners' money, growth, and debt."),
    ("AI check", "An AI reads the numbers and recent news of a stock and says take or skip. It never sets a price, "
                 "and it is not proven to help."),
    ("Fees", f"Taxes and charges of buying and selling. About {0.8:.1f}% for a small ₹10,000 trade, less for bigger ones."),
    ("Worst fall", "The biggest drop from a high point to the next low point. It shows how painful the ride was."),
]

# The two texts below are opinions backed by the numbers in docs/research.md. Keep them in step with that file.
HONEST_ANSWER = f"""
**No rule here has a "great chance" of profit. No rule anywhere does.** Here is what the numbers really say.

1. **{CATALOGUE['basket'].name} (the monthly basket) is the best idea in this app.** Buying last year's winners is
   the most-studied rule that has worked in India, over about 30 years. In our own test it beat the Nifty 50 by a
   lot. But three cautions:
   - Simply owning *all* 300 most-traded stocks in equal parts made about 18% a year in a side test (December
     2026). So most of
     the lead came from owning mid-sized companies in good years, not from clever picking. The extra that picking
     added is too small to tell apart from luck.
   - In the newest 2 years the basket did far worse than its long-run number. The exact figures are just below.
   - The real momentum index fund in India did worse than the plain Nifty 50 over the 1, 3 and 5 years to
     November 2026, and fell about 31% in 2024-25. Rules like this can lag for years.
2. **{CATALOGUE['momentum_top20'].name} (4 weeks) {{top20}}
3. **The other rules lost money after fees in the newest 2 years**, so they are switched off. Half of them looked
   good in the older years and then stopped working. Most are chart patterns, and outside studies find the same
   thing: chart patterns do not survive real costs. The rest are other strength rules, which is one more reason
   to treat {CATALOGUE['momentum_top20'].name} with care.
4. **The AI check is an opinion.** There is no proof it improves results. It never finds stocks or sets prices.
   But it can block a stock, and its score can tip a close call in or out.
5. **Same-day trading is gone.** The app has no live prices, and India's market regulator found that 7 of every
   10 people who trade within the day lose money.

**So what is this panel good for?** Learning, and watching the rules with pretend money. Judge them after about
100 finished practice trades and a full year of the basket, not before. For real savings the honest yardstick is a
low-cost Nifty index fund: about 3 of every 4 professional fund managers failed to beat the index over 10 years.
"""

OUTSIDE_EVIDENCE = """
Checked in December 2026. Sources are named so you can look them up.

- **Buying past winners (momentum) has the best long record in India.** A long-running study from IIM Ahmedabad
  finds past winners beat past losers by about 9% a year since 1994, before fees. But it lost in about 1 year of
  every 3, and crashed 30% to 40% a few times on the way.
- **But live results are much weaker than tests on old prices.** The stock exchange's own momentum index (Nifty200
  Momentum 30) looked great on back-filled history. Since it went live in August 2020 it has beaten its parent
  index by under 1 point a year, and over the 1, 3 and 5 years to November 2026 it was behind the plain Nifty 50.
  In December 2026 it was still about 21% below its September 2024 high.
- **Going to cash when the Nifty is weak mostly makes the falls smaller.** It does not reliably add profit.
- **Trading more often did not clearly help.** In the exchange's own long test, updating its main momentum list
  every 3 months instead of every 6 gave a lower return and more fees.
- **Calm stocks and quality stocks**: good on old data, but about level with the index since their indices went live.
  Our own test of a calm-stocks basket did not beat simply owning the same 100 stocks equally, so it was not added.
- **Chart patterns**: large studies find they stop working once real fees are counted. Ours failed too.
- **Same-day trading**: the regulator (SEBI) found 71% of individual intraday traders lost money in 2022-23, and
  about 9 in 10 lose in futures and options.
- **Professionals**: over the 10 years to June 2026 about 74% of large-company funds and 82% of mid and small
  company funds did worse than their index (S&P SPIVA India report).
- **Fees and tax matter.** Profit on shares sold within a year is taxed at 20%, after a year at 12.5% above
  ₹1.25 lakh. A 30-stock basket that trades every month needs to beat the index by roughly 2 to 4 points a year
  just to tie with an index fund (a rough estimate, not a measurement). Below about ₹3 to 5 lakh, a 30-stock
  basket is not practical with real money.
- **Our price data flatters every test.** It only knows companies that still trade today; the ones that died are
  missing, and some company split-ups show up as false price falls. Real results would be lower, by an amount
  this data cannot measure.
"""
