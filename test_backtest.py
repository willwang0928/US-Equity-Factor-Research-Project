"""Checks on the backtest engine. Run:  python3 test_backtest.py"""
import sqlite3
from dataclasses import replace

import numpy as np
import pandas as pd

import backtest as bt


def fake(prices, members=None):
    px = pd.DataFrame(prices, index=[str(p) for p in pd.period_range("2000-01", periods=len(next(iter(prices.values()))), freq="M")])
    seen = pd.DataFrame({c: pd.PeriodIndex(px.index, freq="M").to_timestamp("M") for c in px}, index=px.index).where(px.notna())
    m = members or [(c, "1990-01-01", "9999-12-31") for c in px]
    return px, seen, pd.DataFrame(m, columns=["Ticker", "Start_Date", "End_Date"])


S = bt.Settings(lookback=3, top=0.5, cost=0.0, start="2000-01", end="2001-12")


def test_known_answer():
    """One stock always +10%, one always -10%: long-short must earn exactly 20% a month."""
    r = bt.run(S, fake({"UP": 1.1 ** np.arange(12), "DOWN": 0.9 ** np.arange(12)}))
    assert np.allclose(r.long_short, 0.2)


def test_cost():
    """First month trades 1 long + 1 short, so a 1% cost takes 2%; no trades after that."""
    r = bt.run(replace(S, cost=0.01), fake({"UP": 1.1 ** np.arange(12), "DOWN": 0.9 ** np.arange(12)}))
    assert np.allclose(r.long_short, [0.18] + [0.2] * (len(r) - 1))


def test_no_peeking():
    """Changing prices after a date must not change any result up to that date."""
    rng = np.random.default_rng(1)
    p = {f"S{i}": np.cumprod(1 + rng.normal(0, 0.1, 24)) for i in range(20)}
    q = {k: np.r_[v[:12], v[12:] * rng.uniform(0.5, 2, 12)] for k, v in p.items()}
    a, b = bt.run(S, fake(p)), bt.run(S, fake(q))
    assert np.allclose(a.long_short.loc[:"2000-12"], b.long_short.loc[:"2000-12"])


def test_membership():
    """A stock that left the index before the ranking date cannot be held."""
    p = {"UP": 1.1 ** np.arange(12), "DOWN": 0.9 ** np.arange(12), "MID": np.ones(12)}
    m = [("UP", "1990-01-01", "2000-06-15"), ("DOWN", "1990-01-01", "9999-12-31"), ("MID", "1990-01-01", "9999-12-31")]
    r = bt.run(S, fake(p, m))
    assert r.stocks.loc["2000-06"] == 3 and r.stocks.loc["2000-07"] == 2


def test_lock():
    try:
        bt.run(replace(S, end="2016-01"), None)
    except SystemExit:
        return
    raise AssertionError("2016 onward must be locked")


def test_real_month():
    """Rebuild April 2009 (the worst month) straight from daily prices, without the engine."""
    con = sqlite3.connect("file:stocks.db?mode=ro", uri=True)
    members = [t for t, in con.execute("SELECT DISTINCT Ticker FROM membership WHERE Start_Date <= '2009-03-31' "
                                       "AND (End_Date IS NULL OR End_Date > '2009-03-31')")]
    last = lambda t, m: con.execute("SELECT Close FROM prices_clean WHERE Ticker=? AND Date LIKE ? ORDER BY Date DESC LIMIT 1", (t, m + "%")).fetchone()
    got = []
    for t in members:
        p = [last(t, m) for m in ("2008-03", "2009-02", "2009-03", "2009-04")]
        if all(p):
            got.append((p[1][0] / p[0][0], t, p[3][0] / p[2][0] - 1))
    got.sort()
    n = len(got) // 10
    by_hand = sum(g[2] for g in got[-n:]) / n - sum(g[2] for g in got[:n]) / n
    r = bt.run(bt.Settings(data="original", cost=0.0), bt.load("original")).long_short.loc["2009-04"]
    assert abs(by_hand - r) < 1e-9, (by_hand, r)
    print(f"      April 2009 by hand {by_hand:.4%}, engine {r:.4%}")


def test_frozen_result():
    """The published base case and April 2009 loss must not drift."""
    r = bt.run(bt.Settings(), bt.load("all"))
    assert round(bt.sharpe(r.long_short), 2) == -0.13 and round(r.long_short["2009-04"], 3) == -0.569


def test_locked_years_unused():
    """No month after 2015 may appear in a normal run."""
    assert bt.run(bt.Settings(), bt.load("all")).index.max() == bt.LOCK


if __name__ == "__main__":
    for name, f in list(globals().items()):
        if name.startswith("test_"):
            f()
            print("PASS ", name)
