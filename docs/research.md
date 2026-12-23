# Strategy research, 2026-10-30

Data: daily bars, all 2,357 NSE stocks trading over ₹1 crore a day, 2018-10 to 2026-10 (8 years).
Costs: 0.2% round trip for delivery trades, 0.05% intraday. Results in R (multiples of the risk from entry to stop).
Fills: stop orders fill on a touch, limit orders only if price trades 0.3% through, and a triggered
order never gets its target credited on the entry day (daily bars cannot order the high and the low).

## What failed

- The original chart patterns (breakouts, EMA pullbacks, RSI reversals, MACD crosses, NR7, 52-week high
  with a fixed 2:1 target) lose money net of costs over the last 2 years and barely break even over 8.
- Connors-style 2-day-RSI mean reversion wins about 60% of trades, but the average result is about 0 after costs.
- Short-selling weak stocks, even in bear regimes, loses on daily data.
- Intraday ideas from daily bars (limit buys on dips, open-to-close holds) show no honest edge once limit
  fills and same-day targets are treated conservatively. Intraday needs real-time data.
- Trend strategies gated on "Nifty above its 200-day EMA" still lost in 2024-26: the index held up while
  most stocks fell.

## What passed: relative-strength leaders, gated by market breadth

Signal: top 10% of stocks by 3-month return relative to Nifty, above the 50 EMA, RSI under 70,
and the market regime is risk-on: more than 40% of all stocks are above their 200-day EMA and that share is
above its own 20-day average. Stop 3 ATR. Exit by time (21 or 42 trading days).

Results by 2-year window (trades, win rate, average R net of costs):

| Strategy | 2018-20 | 2020-22 | 2022-24 | 2024-26 (hold-out) |
|---|---|---|---|---|
| RS leaders, 42-day hold | 652, 44%, +0.35R | 1639, 48%, +0.39R | 1837, 54%, +0.60R | 1472, 44%, +0.11R |
| RS leaders, 21-day hold | 771, 47%, +0.16R | 2183, 51%, +0.25R | 2510, 55%, +0.30R | 1884, 48%, +0.09R |
| 52-week high, exit below 50 EMA | 341, 44%, +0.56R | 1611, 43%, +0.64R | 2498, 46%, +0.76R | 989, 34%, +0.03R |

Positive in every window, including the hard 2024-26 period, with the same rules throughout.

## Caveats

- Survivorship: the universe is today's listed stocks, so companies delisted since 2018 are missing.
  That flatters every long strategy. The hold-out window is the least affected.
- Slippage on thin stocks will be worse than the assumed costs.
- Breadth today is about 29%, so the regime is risk-off and these strategies produce no trades until it turns.

The app re-runs this validation every Sunday on the latest 8 years and only recommends from strategies
that pass in both the first 6 years and the last 2.


# Audit and re-test, 2026-12-23

Data: the same 8 years plus fresh bars to 2026-12-23. Hold-out = everything after 2024-10-30.

## What the audit found

1. **The backtest bought at a price nobody could get.** Trades were entered at the signal day's close, but the scan
   runs after the close. Buying at the next open instead removes 15-20% of the measured edge.
2. **The backtest only knew today's liquid stocks.** Stocks were picked by today's traded value and then tested
   over all 8 years. Judging liquidity day by day cuts the edge again.
   Both fixed together, the two "proven" strategies gave, on the hold-out: `rs_leader_swing` +0.03R per trade
   (was +0.10R), `rs_leader_position` -0.01R (was +0.10R, so it is now switched off by the app's own rule).
3. **Splits and bonuses broke stored prices.** Yahoo rewrites a stock's whole history after a split; the app only
   re-read the last month. 12 stocks drifted out of step in the 8 weeks to 23 Dec (BOSCHLTD, TECHM, ...): their old
   rows looked like a 50-95% crash, which fakes stop-loss hits and bad indicators.
4. **One missing Nifty bar switched every trend strategy off for 19 sessions.** On a day the index feed has no bar
   (2019-10-27, 2020-11-14, 2026-01-15, 2026-12-22) "breadth" came out as a count (300-600) instead of a share,
   so the 20-day average sat far above every later reading.
5. **Most of the evening run was wasted.** News, fundamentals and a Gemini verdict were fetched for every match
   of every strategy (257 on 30 Oct, 345 on 23 Dec), although only matches of active strategies can become calls.
   The backtest and the scan also rebuilt every stock's indicators once per strategy.
6. **The 3-month strength rank adds little.** In risk-on periods a leader made +2.2% per 21-day trade in-sample,
   any stock above its 50 EMA +2.1%. Almost all of the return was the market, not the pick.

## What changed

- `walk`: a normal trade fills at the next open; an open already past the stop or target is not traded.
- Liquidity, relative strength and breadth are measured per day, among that day's liquid stocks.
- Split or bonus seen in the evening fetch -> full history fetched again; open calls are graded at the new scale.
  The first run after this change looks back 6 months once to repair what already drifted.
- Breadth divides by the number of liquid stocks, and a missing index bar reuses the last index return.
- Only matches of active strategies cost news, fundamentals and AI calls. One pass over the stocks for the
  backtest (97 s -> 41 s on a laptop) and for the scan (101 s -> 48 s).
- The win chance and expected result shown are the weaker of the 8-year and the hold-out numbers.
- New strategy `momentum_top20`: the 20 strongest of the 500 most-traded stocks by 6- and 12-month return per
  unit of volatility (the method of NSE's momentum indices), same breadth gate, 21 days, stop 3 ATR.

## Honest results after the change (R per trade, net of costs)

| Strategy | First 6 years | Hold-out (2024-10 to 2026-12) | Active |
|---|---|---|---|
| momentum_top20 | 1,374 trades, +0.25R | 352 trades, 50% wins, +0.11R | yes |
| rs_leader_swing | 6,055 trades, +0.16R | 2,119 trades, 44% wins, +0.04R | yes |
| rs_leader_position | +0.29R | 1,515 trades, -0.01R | no |
| high52_trend | +0.52R | 893 trades, -0.02R | no |
| every `-old-str1` pattern except the 52-week high | | -0.14R to -0.21R | no |

Why longer momentum: as a 20-stock monthly portfolio on 2019-11 to 2024-10, 3-month strength made 33% a year,
12-month 42%, the equal-weight universe 28%, Nifty 15%. The NSE-style score was chosen on those years; on the
hold-out it made +9% a year against -2% for the universe and +2% for Nifty.
The hold-out was looked at more than once: about ten per-trade variants (top 10/20/30, 21/42/63 days, stops,
with and without the gate). The one kept reuses the app's existing gate, hold and stop, so only the score is new.

## How strong is this evidence

- Weak to moderate. The hold-out is 26 months and one bad market. +0.11R over 352 overlapping trades is not
  statistically firm, and 2025 on its own was a losing year for both strength rules.
- Survivorship still flatters every long strategy (delisted stocks are missing).
- 10 stocks show a one-day fall of over 30% since June that looks like a corporate action Yahoo has not adjusted
  (not verified). These count as losses, so they push results down, not up.
- Whether Gemini's TAKE/SKIP adds anything is unproven. It cannot be backtested; the diary's "AI verdict" table
  is the only evidence and needs about 100 closed calls.

## Operating rules for future changes

1. A strategy is judged only by the app's own backtest: next-open fills, costs, that day's liquidity.
2. Design on data before the hold-out; run the hold-out once. More than one look at it must be written down here.
3. Active needs >= +0.02R in both windows. Live results overrule the backtest (auto switch-off below 35% wins
   over 30 calls).
4. Compare with the Nifty and with "any liquid stock", not with zero.
5. No change that raises results by making fills, costs or the stock list less realistic.
6. Review after 100 closed live calls: win rate and R per strategy, and AI TAKE vs SKIP. Until then, no tuning.

## Taken from tradelab, 2026-12-23

tradelab is a sister research project. Four things were ported; numbers are from this app's own run on
Yahoo prices to 2026-12-23.

### Real charges (`stockkk/costs.py`)

The flat 0.2% round trip (0.05% intraday) was replaced by tradelab's charge table: STT, stamp duty, exchange and
SEBI fees, brokerage 0.1% capped at ₹20 an order, ₹20 DP charge on a sell, 18% GST, and slippage that grows with
order size. For the diary's ₹10,000 trade that is 0.80% delivery and 0.38% intraday; at ₹50,000 it is 0.48%,
at ₹1,00,000 0.41%. Small trades pay more because the fixed charges are a bigger share.

Effect on the same backtest (hold-out = last 2 years):

| Strategy | Hold-out before | Hold-out with real charges | Active |
|---|---|---|---|
| momentum_top20 | +0.11R | 353 trades, +0.05R | yes |
| rs_leader_swing | +0.04R | 2,132 trades, -0.02R | no (was yes) |
| every other strategy | negative | more negative | no |

One strategy is left active. That is the honest count at this trade size.

### Softer market switch (`momentum_top20_soft`)

tradelab stops new buys only in "sit out" (Nifty below its 200-day average, or under 30% of stocks above
theirs). This app's switch is stricter (breadth over 40% and rising). The new strategy trades the same top 20
only on days the strict switch is off and the market is not in sit out, so its result is the value of
loosening the switch: 1,410 trades, first 6 years +0.08R, hold-out 252 trades -0.17R. It failed, so the strict
switch stays. The market mode is shown and given to the AI, nothing more.

### Company health

Three counted families with tradelab's thresholds on Yahoo's numbers: return on equity (for at 15%, against at
8%), growth (revenue and profit, for at +10%, against at 0), debt to equity (for at 0.3, against at 1.0, lenders
exempt). Weak = quality and growth both against, or half the families against. A weak company is ranked but
never recommended. Not backtested: there is no history of fundamentals here. The diary's "Company health" table
will show whether it helps. Growth is Yahoo's latest quarter against a year ago, not tradelab's four quarters.

### Monthly basket (`stockkk/basket.py`)

tradelab's FIP rule, ported line by line (universe 300, pool 100, hold 30, buffer 45, Nifty 200-day trend
filter, next-open fills, 2% participation cap, charges and slippage as above, ₹10,00,000).

| | Basket | Nifty 50 |
|---|---|---|
| Growth a year, 2019-12 to 2026-12 | +23.8% | +11.4% |
| Worst fall | -22.9% | -38.4% |
| 2020 / 2021 / 2022 | +43.7 / +82.4 / -4.3% | +14.9 / +24.1 / +4.3% |
| 2023 / 2024 / 2025 / 2026 | +25.5 / +33.1 / +10.9 / -6.8% | +20.0 / +8.8 / +10.5 / -2.3% |

986 orders, ₹1.3 lakh of charges, 24 of 85 months in cash, Sharpe 1.33.

Read this with care:
- tradelab's own run of the same rule, on exchange data that includes dead companies, from 2012, made +17.0% a
  year with a -34% worst fall. Ours is higher because Yahoo has only today's survivors and the window is shorter
  and kinder. Expect closer to tradelab's number, or less.
- It lost to the Nifty in 2022 and 2026 and only matched it in 2025.
- No stop-loss on single stocks. Protection is 30 stocks, the monthly check and the move to cash.
- No tax, and the Nifty line leaves out dividends (about 1.3% a year in its favour).
- The rule was not tuned here; every number is tradelab's. The paper basket starts empty on 2026-12-23 and
  first trades at the open after December's last session. It is a replay of the rule on current prices, not a
  stored ledger.

Not taken: tradelab's exchange data feed (needs a key from its owner), half-size buying by market mode (the
diary uses one trade size), and its weekly self-review.
