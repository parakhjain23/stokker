import pandas as pd

from stockkk import data, db


def _df(closes):
    idx = pd.date_range("2026-01-01", periods=len(closes)).date
    return pd.DataFrame({"open": closes, "high": [c * 1.01 for c in closes],
                         "low": [c * 0.99 for c in closes], "close": closes, "volume": 1000}, index=idx)


def test_clean_keeps_good_rows():
    df, reason = data.clean(_df([100, 101, 102]))
    assert len(df) == 3 and reason is None


def test_clean_drops_big_gap_when_index_calm():
    df = _df([100, 101, 131])  # +30% with a flat index
    index_ret = pd.Series(0.001, index=df.index)
    out, reason = data.clean(df, index_ret)
    assert len(out) == 2 and "dropped 1" in reason


def test_clean_keeps_big_gap_when_index_crashes():
    df = _df([100, 101, 75])
    index_ret = pd.Series([0, 0, -0.10], index=df.index)
    out, _ = data.clean(df, index_ret)
    assert len(out) == 3


def test_clean_drops_impossible_rows():
    df = _df([100, 0, 102])
    out, _ = data.clean(df)
    assert len(out) == 2


def test_empty_fetch_marks_unavailable(monkeypatch):  # Covers AE1
    con = db.connect(":memory:")
    monkeypatch.setattr(data, "_download", lambda t, p: pd.DataFrame())
    monkeypatch.setattr(data, "_fallback_nse", lambda s, p: (_ for _ in ()).throw(RuntimeError("down")))
    res = data.fetch_prices(con, ["FOO"], "1mo")
    assert res["failed"] == ["FOO"]
    row = con.execute("SELECT ok, reason FROM data_status WHERE symbol='FOO'").fetchone()
    assert row["ok"] == 0


def test_fallback_used_when_yahoo_empty(monkeypatch):
    con = db.connect(":memory:")
    monkeypatch.setattr(data, "_download", lambda t, p: pd.DataFrame())
    monkeypatch.setattr(data, "_fallback_nse", lambda s, p: _df([100, 101]))
    data.fetch_prices(con, ["FOO"], "1mo")
    src = con.execute("SELECT DISTINCT source FROM prices WHERE symbol='FOO'").fetchone()[0]
    assert src.startswith("nse")


def test_partial_bar_dropped_before_close():
    from datetime import datetime
    df = _df([100, 101])
    today = df.index[-1]
    before = datetime(today.year, today.month, today.day, 15, 0, tzinfo=data.IST)
    after = datetime(today.year, today.month, today.day, 16, 30, tzinfo=data.IST)
    assert len(data.drop_partial_bar(df, before)) == 1
    assert len(data.drop_partial_bar(df, after)) == 2


def test_split_refetches_full_history(monkeypatch):
    """After a 1:2 split the source halves all past prices. The stored rows must follow, not sit at the old scale."""
    con = db.connect(":memory:")
    full = _df([100.0] * 40)
    data.store(con, "FOO", full, "test")
    halved = (full / 2).assign(volume=1000)
    asked = []

    def download(tickers, period):
        if tickers != ["^NSEI"]:
            asked.append(period)
        df = halved if period == "8y" else halved.tail(20)
        return pd.concat({"FOO.NS": df.rename(columns=str.title), "^NSEI": df.rename(columns=str.title)}, axis=1)
    monkeypatch.setattr(data, "_download", download)
    monkeypatch.setattr(data, "drop_partial_bar", lambda df: df)
    data.fetch_prices(con, ["FOO"], "1mo")
    assert asked.count("8y") == 1
    assert {r[0] for r in con.execute("SELECT close FROM prices WHERE symbol='FOO'")} == {50.0}
    seen_on, ratio = con.execute("SELECT seen_on, ratio FROM splits").fetchone()
    assert ratio == 0.5 and seen_on == str(full.index[-1])
    data.fetch_prices(con, ["FOO"], "1mo")  # already in step: nothing more to do
    assert asked.count("8y") == 1
