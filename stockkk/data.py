"""Free, delayed EOD market data: yfinance first, NSE (jugaad-data) as fallback.

Nothing here invents a value: bad or missing data is dropped and recorded in data_status.
"""
import gc
import logging
import time
import warnings
from datetime import date, datetime, timedelta, timezone

from collections.abc import Mapping

import pandas as pd
import yfinance as yf

from stockkk import config, db

warnings.filterwarnings("ignore", module="yfinance")
warnings.filterwarnings("ignore", module="jugaad_data")
log = logging.getLogger(__name__)
IST = timezone(timedelta(hours=5, minutes=30))

COLS = ["open", "high", "low", "close", "volume"]
MAX_GAP = 0.21          # NSE circuit limits cap most daily moves at 20%
MAX_INDEX_MOVE = 0.05   # a >21% gap with a calm index is treated as bad data


EQUITY_LIST = "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv"
INDUSTRY_LIST = "https://www.niftyindices.com/IndexConstituent/ind_niftytotalmarket_list.csv"


def refresh_universe(max_age_days: int = 7) -> None:
    """All NSE stocks in the normal (EQ) series, with industry where NSE publishes it.
    Refreshed weekly; on failure the previous file is kept."""
    path = config.UNIVERSE_CSV
    if path.exists() and time.time() - path.stat().st_mtime < max_age_days * 86400:
        return
    try:
        import io
        import urllib.request
        def get(url):
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            return pd.read_csv(io.BytesIO(urllib.request.urlopen(req, timeout=30).read()))
        eq = get(EQUITY_LIST)
        eq.columns = eq.columns.str.strip()
        eq = eq[eq["SERIES"].str.strip() == "EQ"].rename(columns={"SYMBOL": "symbol", "NAME OF COMPANY": "name"})
        ind = get(INDUSTRY_LIST).rename(columns={"Symbol": "symbol", "Industry": "industry"})
        df = eq[["symbol", "name"]].merge(ind[["symbol", "industry"]], on="symbol", how="left")
        df["industry"] = df["industry"].fillna("Other")
        path.parent.mkdir(parents=True, exist_ok=True)
        df.to_csv(path, index=False)
        log.info("universe refreshed: %d stocks", len(df))
    except Exception as e:
        log.warning("universe refresh failed, keeping previous list: %s", e)


def universe() -> pd.DataFrame:
    if not config.UNIVERSE_CSV.exists():
        refresh_universe()
    return pd.read_csv(config.UNIVERSE_CSV)


def history_counts(con) -> dict[str, int]:
    return dict(con.execute("SELECT symbol, COUNT(*) FROM prices GROUP BY symbol").fetchall())


def yahoo(symbol: str) -> str:
    return symbol if symbol.startswith("^") or "=" in symbol else f"{symbol}.NS"


def clean(df: pd.DataFrame, index_ret: pd.Series | None = None) -> tuple[pd.DataFrame, str | None]:
    """Drop impossible rows and suspicious gaps. Returns (clean df, reason if rows were dropped)."""
    if df.empty:
        return df, "no data returned"
    df = df.dropna(subset=["open", "high", "low", "close"])
    bad = (df[["open", "high", "low", "close"]] <= 0).any(axis=1) | (df["high"] < df["low"])
    df = df[~bad]
    ret = df["close"].pct_change()
    calm = index_ret.reindex(df.index).abs().fillna(0) < MAX_INDEX_MOVE if index_ret is not None else True
    gap = (ret.abs() > MAX_GAP) & calm
    n = int(bad.sum() + gap.sum())
    return df[~gap], (f"dropped {n} bad rows" if n else None)


def _normalize_yf(raw: pd.DataFrame) -> pd.DataFrame:
    if raw is None or raw.empty:
        return pd.DataFrame(columns=COLS)
    df = raw.rename(columns=str.lower)[COLS].dropna(how="all")
    df.index = pd.to_datetime(df.index).date
    return df


def _fallback_nse(symbol: str, period: str) -> pd.DataFrame:
    from jugaad_data.nse import stock_df
    days = {"3y": 3 * 365, "1y": 365}.get(period, 31)
    raw = stock_df(symbol=symbol, from_date=date.today() - timedelta(days=days),
                   to_date=date.today(), series="EQ")
    df = raw.rename(columns=str.lower)
    # jugaad returns IST midnight as UTC (previous day 18:30); shift back to the trading date
    df.index = (pd.to_datetime(df["date"]) + pd.Timedelta(hours=5, minutes=30)).dt.date
    return df[COLS].sort_index()


def _download(tickers: list[str], period: str) -> pd.DataFrame:
    for attempt in range(3):
        try:
            return yf.download(tickers, period=period, group_by="ticker", auto_adjust=False,
                               progress=False, threads=False)  # ponytail: threads=True leaks ~5MB/chunk; host OOMs at 256MB
        except Exception as e:  # throttling or network
            log.warning("yfinance download failed (%s), retrying", e)
            time.sleep(5 * (attempt + 1))
    return pd.DataFrame()


def drop_partial_bar(df: pd.DataFrame, now_ist: datetime | None = None) -> pd.DataFrame:
    """Before 16:00 IST today's bar is incomplete, so it is not stored."""
    now_ist = now_ist or datetime.now(IST)
    if now_ist.hour < 16:
        return df[[d != now_ist.date() for d in df.index]]
    return df


def store(con, symbol: str, df: pd.DataFrame, source: str) -> None:
    fetched = db.now()
    con.executemany(
        "INSERT OR REPLACE INTO prices VALUES (?,?,?,?,?,?,?,?,?)",
        [(symbol, str(d), r.open, r.high, r.low, r.close, r.volume, source, fetched)
         for d, r in df.iterrows()])


def set_status(con, symbol: str, ok: bool, reason: str | None) -> None:
    con.execute("INSERT OR REPLACE INTO data_status VALUES (?,?,?,?)", (symbol, int(ok), reason, db.now()))


def rescaled(con, symbol: str, df: pd.DataFrame) -> float | None:
    """new price / old price if the source has rewritten this stock's past prices since we stored them
    (it does after every split or bonus), else None. Compares the oldest days both sides have."""
    old = con.execute("SELECT date, close FROM prices WHERE symbol=? AND date>=? ORDER BY date LIMIT 3",
                      (symbol, str(df.index[0]))).fetchall()
    have = {str(d): c for d, c in df["close"].items()}
    ratios = sorted(have[d] / c for d, c in old if d in have and c)
    if not ratios:
        return None
    ratio = ratios[len(ratios) // 2]
    return ratio if abs(ratio - 1) > 0.02 else None


def fetch_prices(con, symbols: list[str], period: str, use_fallback: bool = True, record_splits: bool | None = None) -> dict:
    """Fetch and store daily bars. Returns {'ok': n, 'failed': [symbols]}.
    A stock whose stored history no longer matches (split or bonus) gets its full history fetched again;
    otherwise the old rows would sit at the old price scale and look like a crash."""
    if record_splits is None:  # the evening top-up sees a split the day it happens; longer look-backs say so themselves
        record_splits = period == config.DAILY_PERIOD
    raw_idx = _download(["^NSEI"], period)
    idx = _normalize_yf(raw_idx["^NSEI"] if not raw_idx.empty else raw_idx)
    index_ret = pd.Series(idx["close"].pct_change().values, index=idx.index) if not idx.empty else None
    ok, failed, resplit = 0, [], []
    for i in range(0, len(symbols), 25):  # small chunks keep the fetch flat at ~150MB
        chunk = symbols[i:i + 25]
        raw = _download([yahoo(s) for s in chunk], period)
        for s in chunk:
            try:
                df = _normalize_yf(raw[yahoo(s)]) if not raw.empty else pd.DataFrame(columns=COLS)
            except KeyError:
                df = pd.DataFrame(columns=COLS)
            source = "yahoo (delayed)"
            if df.empty and use_fallback and not s.startswith("^") and "=" not in s:
                try:
                    df, source = _fallback_nse(s, period), "nse (delayed)"
                except Exception as e:
                    log.warning("NSE fallback failed for %s: %s", s, e)
            df = drop_partial_bar(df)
            df, reason = clean(df, None if s.startswith("^") or "=" in s else index_ret)
            if df.empty:
                failed.append(s)
                set_status(con, s, False, reason or "no data")
                continue
            if period != config.BACKTEST_PERIOD and (ratio := rescaled(con, s, df)):
                resplit.append(s)
                if record_splits:  # open calls made earlier get rescaled
                    con.execute("INSERT INTO splits VALUES (?,?,?)", (s, str(df.index[-1]), ratio))
            store(con, s, df, source)
            set_status(con, s, True, reason)
            ok += 1
        con.commit()
        del raw
        gc.collect()
    if resplit:
        log.info("price scale changed (split or bonus), refetching full history: %s", resplit)
        fetch_prices(con, resplit, config.BACKTEST_PERIOD, use_fallback)
    return {"ok": ok, "failed": failed}


class Prices(Mapping):
    """symbol -> OHLCV frame, read from SQLite on access.
    ponytail: one symbol in memory at a time; the whole universe as frames is ~2GB, the host has 256MB."""

    def __init__(self, con, symbols: list[str] | None = None):
        self.con = con
        have = [r[0] for r in con.execute("SELECT DISTINCT symbol FROM prices")]
        want = set(symbols) if symbols else None
        self.symbols = [s for s in have if want is None or s in want]
        self._set = set(self.symbols)

    def __getitem__(self, s: str) -> pd.DataFrame:
        if s not in self._set:
            raise KeyError(s)
        return pd.read_sql_query("SELECT date, open, high, low, close, volume FROM prices WHERE symbol=? ORDER BY date",
                                 self.con, params=(s,), parse_dates=["date"], index_col="date")

    def __iter__(self):
        return iter(self.symbols)

    def __len__(self):
        return len(self.symbols)


def load_prices(con, symbols: list[str] | None = None) -> Mapping[str, pd.DataFrame]:
    return Prices(con, symbols)


def fundamentals(con, symbol: str, max_age_days: int = 7) -> dict:
    """Cached yfinance fundamentals. Missing fields stay None (shown as unavailable)."""
    row = con.execute("SELECT * FROM fundamentals WHERE symbol=?", (symbol,)).fetchone()
    if row and datetime.fromisoformat(row["fetched_at"]) > datetime.now(timezone.utc) - timedelta(days=max_age_days):
        return dict(row)
    try:
        info = yf.Ticker(yahoo(symbol)).info or {}
    except Exception as e:
        log.warning("fundamentals failed for %s: %s", symbol, e)
        return dict(row) if row else {"symbol": symbol}
    f = {
        "symbol": symbol, "name": info.get("longName"), "sector": info.get("sector"),
        "pe": info.get("trailingPE"), "roe": info.get("returnOnEquity"),
        "debt_to_equity": info.get("debtToEquity"), "earnings_growth": info.get("earningsQuarterlyGrowth"),
        "revenue_growth": info.get("revenueGrowth"), "market_cap": info.get("marketCap"),
        "fetched_at": db.now(),
    }
    con.execute("INSERT OR REPLACE INTO fundamentals VALUES (:symbol,:name,:sector,:pe,:roe,:debt_to_equity,"
                ":earnings_growth,:revenue_growth,:market_cap,:fetched_at)", f)
    con.commit()
    return f
