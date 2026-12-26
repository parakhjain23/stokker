import json

from stockkk import ai, db, engine, explain, setups


def test_every_scanned_strategy_has_plain_words():
    for s in setups.SETUPS:
        i = explain.info(s.name)
        assert i.name != s.name and i.idea and i.steps and i.sell, s.name
    assert explain.info("basket").group == "basket"
    assert explain.name("nr7_breakout-old-str1").endswith("(retired)")  # old diary rows still get a readable name


def test_why_uses_the_stocks_own_numbers_and_never_guesses():
    f = {"indicators": {"mom_pos": 3.0, "ret126": 0.42, "ret252": 0.9, "breadth": 0.47}}
    lines = explain.why("momentum_top20", f)
    assert "number 3 of the 500" in lines[0] and "+42% in 6 months" in lines[1] and "47%" in lines[2]
    assert "tied near number 3" in explain.why("momentum_top20", {"indicators": {"mom_pos": 2.5}})[0]  # shared place
    assert explain.why("momentum_top20", {"indicators": {"mom_pos": None}}) == []  # nothing stored, nothing said
    assert explain.why("momentum_top20", None) == []
    hi = explain.why("high52_trend", {"indicators": {"close": 98.0, "high52": 100.0, "ema50": 90.0, "ema200": 80.0}})
    assert "2.0% from its 1-year high" in hi[0] and "long uptrend" in hi[1]


def test_plan_reads_as_steps():
    r = {"entry": 100.0, "stop": 91.0, "target": None, "hold_days": 21, "trigger": 0, "data_as_of": "2026-12-24",
         "exit_note": "Time exit: sell at the close of the 21st trading day (or at the stop)."}
    p = explain.plan(r)
    assert "next morning" in p[0] and "₹91.00" in p[1] and "about 9%" in p[1] and "about ₹900" in p[1] and "fees" in p[1]
    assert p[2] == "Sell date: after 21 trading days, around 22 Jan 2027, at whatever the price is then."
    fixed = explain.plan({**r, "target": 110.0, "exit_note": "Fixed target and stop."})
    assert "₹110.00" in fixed[2] and fixed[3].startswith("Sell date: after 21 trading days")
    rule = explain.plan({**r, "exit_note": "Exit on the first close below the 50-day EMA, or after 6 months."})
    assert rule[2] == "Sell signal: exit on the first close below the 50-day EMA, or after 6 months."


def test_health_and_status_words():
    assert explain.health("weak", "quality against, growth against, debt for") == (
        "Weak: profit earned on the owners' money poor, sales and profit growth poor, debt level good")
    assert explain.verdict(1, None)[0] == "Buy idea"
    label, why = explain.verdict(0, {"blocked": ["the AI check said skip", "the company's numbers are weak"]})
    assert label == "Not picked" and why == "Not picked because the AI check said skip and the company's numbers are weak."
    assert explain.short("momentum_top20", {"indicators": {"mom_pos": 3.0, "ret126": 0.42, "ret252": 0.9}}) == (
        "Top 20 of 500 for strength; up 42% in 6 months, 90% in 12")
    assert explain.short("momentum_top20", None) == explain.info("momentum_top20").idea  # no numbers: the idea, not a guess


def test_publish_keeps_the_numbers_and_the_reasons_a_match_was_blocked():
    con = db.connect(":memory:")
    a = ai.Assessment(symbol="A", verdict="SKIP", confidence_adj=-2, reasoning="r", technical="t", fundamental="f",
                      news="n", invalidation="i")
    c = {"symbol": "A", "name": "A", "direction": "BUY", "entry": 100, "stop": 95, "target": None, "rr": None,
         "hold_days": 21, "trigger": False, "backtest_win_prob": 0.5, "backtest_avg_r": 0.3, "setup": "momentum_top20",
         "setup_proven": True, "exit_note": "x", "health": "weak", "health_note": "quality against",
         "indicators": {"mom_pos": 4.0}, "industry": "IT"}
    assert engine.publish(con, "swing", [c], {"A": a}, "2026-12-24") == 0
    f = json.loads(con.execute("SELECT facts FROM candidates").fetchone()[0])
    assert f["blocked"] == ["the AI check said skip", "the company's numbers are weak"]
    assert f["indicators"]["mom_pos"] == 4.0 and f["ai"]["technical"] == "t" and f["industry"] == "IT"
    assert explain.why("momentum_top20", f)[0].startswith("It is number 4")


def test_basket_why():
    r = {"rank": 31, "symbol": "X", "ret_12_1_pct": 84.2, "smoothness": -0.09, "traded_cr": 412.0, "in_basket": False,
         "up_days_pct": 56.0, "down_days_pct": 43.0}
    lines = explain.basket_why(r)
    assert "₹412 crore" in lines[0] and "had become ₹184" in lines[1] and "56 of every 100" in lines[2]
    assert "number 31" in lines[2] and "reserves" in lines[2]
    assert explain.basket_short(r) == "Up 84% from 12 months ago to 1 month ago; rose on 56 and fell on 43 of every 100 days"
    assert "reserves" not in explain.basket_why({**r, "rank": 3, "up_days_pct": None})[2]  # works on older stored rows


def test_plan_survives_a_missing_exit_note():
    r = {"entry": 100.0, "stop": 90.0, "target": float("nan"), "hold_days": 21, "exit_note": float("nan"), "trigger": 0}
    assert explain.plan(r)[-1].startswith("Sell date: after 21 trading days")
