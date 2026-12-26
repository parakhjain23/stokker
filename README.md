# Stockkk: Indian stock research (paper trading only)

Scans every NSE stock trading over ₹1 crore a day, each evening, with coded, backtested setups.
Gemini judges the matches of proven strategies. The dashboard shows the stocks under each strategy with the
reason beside each one, says plainly whether a strategy works, and tracks how past calls did.

There is no intraday part: the data is end-of-day only. The two intraday setups were retired on 2026-12-26
(`setups.RETIRED`) and are kept only so their old diary rows can still be closed.

## The dashboard

Five pages, written for a beginner. The words come from `stockkk/explain.py`, the charts from `stockkk/charts.py`.

- **Today**: one line saying if there is anything to do, the market mood, and each strategy's top stocks.
- **Strategies and stocks**: a tab per strategy in use (rule, record, every stock, full reason card), a tab for
  the switched-off strategies, and a stock finder.
- **Does it work?**: the honest answer, the basket against the Nifty, every strategy against the test, outside evidence.
- **Practice trades**: every paper trade, never edited.
- **Help and more**: how to use it, the words, market numbers, news, job status.

Every stock has one of four statuses: Buy idea, Owned, Waiting, Not picked. The evening run stores the numbers
behind each match (`facts` column) so the reason shown is the real one, never a guess.

Not investment advice. It uses free, delayed end-of-day data (Yahoo Finance, with NSE as fallback).
On Gemini's free tier, Google may use your prompts for training. Only public market data is sent.

## Setup

    python3.13 -m venv .venv && .venv/bin/pip install -r requirements.txt
    cp .env.example .env        # then add your GEMINI_API_KEY

## Run

    .venv/bin/python -m stockkk.worker              # 24/7 schedule (IST); catches up on start
    .venv/bin/streamlit run stockkk/dashboard.py    # dashboard at http://localhost:8501

Run one job now: `.venv/bin/python -m stockkk.worker --once eod`. The other jobs are `premarket`, `news` and `backtest`.

Schedule:
- 16:30 Mon–Fri: end-of-day scan, grading and recommendations.
- 08:30 Mon–Fri: global cues and the market brief.
- Hourly: news.
- Sunday 10:00: backtest and validation refresh (8 years, 2-year hold-out).

## How a recommendation is made

1. Eleven coded strategies are backtested on 8 years of data, net of real Indian charges and slippage for a
   ₹10,000 trade (`stockkk/costs.py`, about 0.8% to buy and sell). The test is kept honest: a trade is
   bought at the next day's open (the scan runs after the close), and only in stocks that were liquid on that day.
   A strategy is active only if it is profitable both in the first 6 years and in the last 2 (the hold-out).
   Trend strategies also stand aside when market breadth is weak (see `docs/research.md`).
   Strategies named `-old-str1` are the original chart patterns, kept so they can be watched.
2. Every stock matching any setup on the latest bar becomes a candidate. There is no limit.
3. For matches of active strategies, fundamentals and news are attached and Gemini judges each one (TAKE or
   SKIP), explains it, and may move the win probability by ±15 points. Other matches are only listed.
   The win probability shown is the weaker of the 8-year and the last-2-year result.
4. All candidates are ranked, with 1 being the highest win chance.
5. A candidate becomes a tracked call only if all of these hold:
   - its strategy is active (proven in both backtest windows, not switched off by live results);
   - Gemini says TAKE and the win probability is at least 40%;
   - the company's health is not weak (return on equity, growth and debt, counted, never scored);
   - risk-reward and expected result clear the thresholds in `stockkk/config.py`.
   Otherwise the horizon shows NO TRADE.
6. Open calls are graded each evening against real prices. A setup that underperforms live is switched off.

## Monthly basket

A separate paper portfolio (`stockkk/basket.py`, shown as "Steady climbers"), ported from tradelab's FIP rule.
On the last trading day of each month: from the 300 most traded shares take the 100 that rose most over
12 months (skipping the last month), hold the 30 that rose most steadily, keep a holding while it stays in the
top 45, and trade at the next open. When the Nifty 50 is below its 200-day average, hold cash.
It has no stop-loss on single stocks. The page shows the paper basket (₹10,00,000 from 2026-12-23), what it
would hold if the month ended today, and the same rule on past prices against the Nifty.

## Market mode

Shown in the market mood box and given to Gemini, tradelab's rule: Nifty below its 200-day average or under 30% of
stocks above theirs = sit out; under 40% above their 50-day average = test small; new 52-week lows at or above
new highs = tired; otherwise full. It does not switch strategies on or off: `momentum_top20_soft` tested that
and failed the hold-out (see `docs/research.md`).

Tests: `.venv/bin/python -m pytest -q`
