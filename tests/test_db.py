import sqlite3

import pytest

from stockkk import db


def _insert(con):
    con.execute("INSERT INTO recommendations (horizon, symbol, direction, entry, stop, target) "
                "VALUES ('swing','TCS','BUY',100,95,110)")
    return con.execute("SELECT id FROM recommendations").fetchone()["id"]


def test_insert_and_read():
    con = db.connect(":memory:")
    rid = _insert(con)
    row = con.execute("SELECT * FROM recommendations WHERE id=?", (rid,)).fetchone()
    assert row["symbol"] == "TCS" and row["status"] == "OPEN"


def test_core_fields_are_immutable():
    con = db.connect(":memory:")
    rid = _insert(con)
    with pytest.raises(sqlite3.IntegrityError):
        con.execute("UPDATE recommendations SET target=120 WHERE id=?", (rid,))
    with pytest.raises(sqlite3.IntegrityError):
        con.execute("DELETE FROM recommendations WHERE id=?", (rid,))


def test_status_update_allowed():
    con = db.connect(":memory:")
    rid = _insert(con)
    con.execute("UPDATE recommendations SET status='TARGET_HIT', exit_price=110 WHERE id=?", (rid,))
    assert con.execute("SELECT status FROM recommendations").fetchone()[0] == "TARGET_HIT"


def test_fresh_start_empties_the_diary_once_and_keeps_prices(tmp_path):
    import sqlite3
    con = db.connect(str(tmp_path / "s.db"))
    con.execute("INSERT INTO prices (symbol, date, close) VALUES ('X', '2026-01-01', 1)")
    con.execute("INSERT INTO recommendations (symbol, status) VALUES ('X', 'OPEN')")
    con.execute("INSERT INTO candidates (symbol) VALUES ('X')")
    con.execute("INSERT INTO news (url) VALUES ('u')")
    con.execute("INSERT INTO setup_stats (setup, trades, live_trades) VALUES ('s', 100, 30)")
    assert db.fresh_start(con, "t")
    counts = {t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in (*db.WIPED, "prices")}
    assert counts == {"recommendations": 0, "candidates": 0, "news": 0, "runs": 0, "prices": 1}
    assert tuple(con.execute("SELECT trades, live_trades FROM setup_stats").fetchone()) == (100, 0)
    bak = sqlite3.connect(tmp_path / "before-fresh-start-t.db")
    assert bak.execute("SELECT symbol FROM recommendations").fetchone()[0] == "X"  # the old diary is kept aside
    con.execute("INSERT INTO recommendations (symbol, status) VALUES ('Y', 'OPEN')")
    assert not db.fresh_start(con, "t")  # second start: nothing happens
    assert con.execute("SELECT COUNT(*) FROM recommendations").fetchone()[0] == 1
    with pytest.raises(sqlite3.IntegrityError):  # and the diary is protected again
        con.execute("DELETE FROM recommendations")
