"""
Step 3: momentum backtest engine with adjustable settings.
Run:  python3 backtest.py                         (base case)
      python3 backtest.py --lookback 6 --top 0.2 --cost 0.003 --universe today

Each month end: rank stocks by their return from `lookback` months ago to `skip` months ago,
buy the top slice, short the bottom slice (equal weights), hold one month, pay cost on every dollar traded.
2016 onward is locked and will only run with --unlock, to be used once at the very end.
"""
import argparse
import os
import sqlite3
from dataclasses import asdict, dataclass

import pandas as pd

LOCK, EXTRA = "2015-12", "data/interim/recovered.db"


@dataclass(frozen=True)
class Settings:
    lookback: int = 12          # months back where the signal starts
    skip: int = 1               # most recent months ignored
    top: float = 0.10           # share of stocks bought, and share shorted
    cost: float = 0.001         # paid per dollar traded (0.001 = 0.10%)
    universe: str = "historical"  # "historical" = members at that date; "today" = today's members on every date
    data: str = "all"           # "all" = our data plus recovered companies if present; "original" = ours only
    start: str = "2000-01"      # first month a return is earned
    end: str = "2015-12"        # last month a return is earned


def month_table(con, table, key):
    """Last price of each month per stock, and the date it was recorded."""
    return pd.read_sql(f"""SELECT {key} AS Ticker, substr(Date, 1, 7) AS Month, MAX(Date) AS Date, Close
                           FROM {table} WHERE Close > 0 GROUP BY {key}, substr(Date, 1, 7)""", con)


def load(data="all"):
    """Return (month-end prices, dates of those prices, membership spells)."""
    con = sqlite3.connect("file:stocks.db?mode=ro", uri=True)
    px = month_table(con, "prices_clean", "Ticker")
    members = pd.read_sql("SELECT Ticker, Start_Date, End_Date FROM membership", con).fillna({"End_Date": "9999-12-31"})
    if data == "all" and os.path.exists(EXTRA):
        extra = sqlite3.connect(f"file:{EXTRA}?mode=ro", uri=True)
        tables = {r[0] for r in extra.execute("SELECT name FROM sqlite_master")}
        if "history" in tables:       # longer price history for companies we already have
            h = month_table(extra, "history", "Ticker")
            good = pd.read_sql("SELECT Ticker FROM history_results WHERE Status = 'accepted'", extra).Ticker
            h = h[h.Ticker.isin(good)]
            px = pd.concat([px[~px.Ticker.isin(h.Ticker)], h])
        if "results" in tables:       # companies found by recover_missing.py
            ok = pd.read_sql("SELECT Id FROM results WHERE Status = 'accepted'", extra).Id
            p = month_table(extra, "prices", "Id")
            px = pd.concat([px, p[p.Ticker.isin(ok)]])
            from recover_missing import missing_spells
            members = pd.concat([members, missing_spells(set(ok))])
    price, seen = px.pivot(index="Month", columns="Ticker", values="Close"), px.pivot(index="Month", columns="Ticker", values="Date")
    seen = seen.apply(pd.to_datetime)
    return price.sort_index(), seen.sort_index(), members


def eligible(members, month, universe):
    if universe == "today":
        return set(members[members.End_Date > "9999"].Ticker)
    d = f"{month}-31"
    return set(members[(members.Start_Date <= d) & (members.End_Date > d)].Ticker)


def run(s, loaded, unlock=False):
    """Return one row per month: long-short, long-only, equal-weighted market, turnover, IC, counts."""
    if s.end > LOCK and not unlock:
        raise SystemExit(f"Data after {LOCK} is locked until the final test. Use --unlock once, at the end.")
    price, seen, members = loaded
    months = list(price.index)
    held, rows = {"long": pd.Series(dtype=float), "short": pd.Series(dtype=float)}, []
    for i in range(s.lookback, len(months) - 1):
        now, nxt = months[i], months[i + 1]
        if not s.start <= nxt <= s.end:
            continue
        fresh = seen.loc[now] >= seen.loc[now].max() - pd.Timedelta(days=7)          # still trading at month end
        signal = (price.iloc[i - s.skip] / price.iloc[i - s.lookback] - 1)[fresh]
        members_now = eligible(members, now, s.universe) & set(fresh[fresh].index)
        signal = signal[signal.index.isin(members_now)].dropna().sort_index()
        # If a stock stops trading, its last price in the month is used; with no price at all, return is 0 and counted.
        ret = (price.loc[nxt] / price.loc[now] - 1)[signal.index]
        no_exit, ret = int(ret.isna().sum()), ret.fillna(0)
        n = max(1, int(len(signal) * s.top))
        ranked = signal.sort_values(kind="stable")
        out = {"Month": nxt, "stocks": len(signal), "members": len(members_now), "no_exit_price": no_exit}
        for side, names in (("long", ranked.index[-n:]), ("short", ranked.index[:n])):
            new = pd.Series(1 / n, index=names)
            out[f"{side}_turnover"] = new.sub(held[side], fill_value=0).abs().sum()
            out[f"{side}_gross"] = (new * ret[names]).sum()
            grown = new * (1 + ret[names])
            held[side] = grown / grown.sum()
        out["long_only"] = out["long_gross"] - s.cost * out["long_turnover"]
        out["long_short"] = out["long_only"] - out["short_gross"] - s.cost * out["short_turnover"]
        out["market"] = ret.mean()
        out["ic"] = signal.rank().corr(ret.rank())
        rows.append(out)
    return pd.DataFrame(rows).set_index("Month")


def sharpe(x):
    return x.mean() / x.std() * 12 ** 0.5


def summary(r):
    growth = (1 + r.long_short).cumprod()
    return {"months": len(r), "avg stocks ranked": r.stocks.mean(), "yearly return": (growth.iloc[-1]) ** (12 / len(r)) - 1,
            "yearly volatility": r.long_short.std() * 12 ** 0.5, "Sharpe": sharpe(r.long_short),
            "worst drop": (growth / growth.cummax().clip(lower=1) - 1).min(),
            "long-only minus market, yearly": (r.long_only - r.market).mean() * 12, "average IC": r.ic.mean(),
            "IC t-stat": r.ic.mean() / r.ic.std() * len(r) ** 0.5,
            "monthly turnover": (r.long_turnover + r.short_turnover).mean(), "missing exit prices": r.no_exit_price.sum()}


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for k, v in asdict(Settings()).items():
        p.add_argument(f"--{k}", type=type(v), default=v)
    p.add_argument("--unlock", action="store_true")
    a = vars(p.parse_args())
    unlock = a.pop("unlock")
    s = Settings(**a)
    print(s)
    for k, v in summary(run(s, load(s.data), unlock)).items():
        print(f"  {k:32s} {v:,.3f}")
