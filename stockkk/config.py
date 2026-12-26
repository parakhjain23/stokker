import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

DB_PATH = os.getenv("DB_PATH", str(ROOT / "data" / "stockkk.db"))
UNIVERSE_CSV = Path(os.getenv("DATA_DIR", ROOT / "data")) / "universe.csv"
MIN_TRADED_VALUE = 1e7     # skip stocks trading under ₹1 crore a day (20-day average)
AI_BATCH = 20              # candidates per Gemini call

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")

HORIZONS = ("swing", "longterm")  # intraday was retired on 2026-12-26: end-of-day data cannot trade it
MIN_RR = {"swing": 0.5, "longterm": 1.0}  # only for setups with a fixed target
MIN_EXPECTED_R = 0.05      # publish only if expected R-multiple after AI adjustment beats this
BREADTH_MIN = 0.40         # trend strategies trade only when >40% of stocks are above their 200-day average
MAX_AI_ADJ = 15            # Gemini may move win probability by at most this many points
MIN_BACKTEST_TRADES = 200   # in-sample
MIN_OOS_TRADES = 100        # out-of-sample (last 2 years)
MIN_WIN_PROB = 0.40         # hide and never recommend matches below this win probability
PAPER_PER_TRADE = 10_000    # pretend rupees put into every diary trade
MIN_BACKTEST_AVG_R = 0.02   # net of costs, required in BOTH the in-sample and the out-of-sample window
OOS_YEARS = 2               # hold-out window at the end of the backtest
MIN_LIVE_TRADES = 30       # auto-disable check needs at least this many live calls
MIN_LIVE_HIT_RATE = 0.35
BLEND_AFTER = 20           # blend live stats into confidence after this many live calls
BACKTEST_PERIOD = "8y"      # long enough to cover several market regimes
DAILY_PERIOD = "1mo"        # the evening top-up fetch
MOM_UNIVERSE = 500          # momentum_top20 ranks the 500 most-traded stocks of the day
MOM_TOP = 20
# Market mode, tradelab's rule (config/trading.yaml and readings.ts there, read 2026-12-23)
SIT_OUT_ABOVE200 = 0.30     # under 30% of stocks above their 200-day average, or Nifty below its own: sit out
TEST_SMALL_ABOVE50 = 0.40   # under 40% above their 50-day average: test small
# Monthly basket: tradelab's FIP reference rule (config/strategies/fip.yaml there). "start" is the first day the
# paper basket may act on a month-end; history before it is shown only as a backtest.
BASKET = {"universe": 300, "pool": 100, "holdings": 30, "buffer": 45, "sma": 200, "min_sessions": 100,
          "participation": 0.02, "capital": 1_000_000, "start": "2026-12-23"}
# Company health, tradelab's thresholds (config/ratings.yaml there). Yahoo gives debt/equity in percent.
HEALTH = {"roe": (0.15, 0.08), "growth": (0.10, 0.0), "debt_to_equity": (30, 100)}

# Yahoo symbols -> display name. GIFT Nifty is not on Yahoo, so it is shown as unavailable.
INDICES = {
    "^NSEI": "Nifty 50", "^NSEBANK": "Bank Nifty", "^BSESN": "Sensex", "^CNXIT": "Nifty IT",
    "^CNXAUTO": "Nifty Auto", "^CNXPHARMA": "Nifty Pharma", "^CNXFMCG": "Nifty FMCG",
    "^CNXMETAL": "Nifty Metal", "^INDIAVIX": "India VIX",
    "^GSPC": "S&P 500", "^IXIC": "Nasdaq", "^DJI": "Dow Jones", "^N225": "Nikkei 225",
    "^HSI": "Hang Seng", "CL=F": "Crude Oil", "GC=F": "Gold", "INR=X": "USD/INR",
}
