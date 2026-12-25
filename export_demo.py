"""Export monthly results for the interactive page. Run:  python3 export_demo.py     writes data/interim/demo.json (no raw prices)"""
import json
from itertools import product

import pandas as pd

import backtest as bt
import compare_membership as cm

LOOKBACKS, SKIPS, TOPS, UNIVERSES = (3, 6, 9, 12), (0, 1), (0.1, 0.2, 0.3), ("historical", "today")


def picks(loaded, s=bt.Settings(), n=8):
    """For each month of the base case: the strongest and weakest stocks, their past return, and what happened next."""
    price, seen, members = loaded
    names = {}
    for c in cm.load_reference()[0]:
        for t in c["tickers"]:
            for a, b in c["spells"]:
                names.setdefault(t, []).append((a, b, c["name"]))
    months, out = list(price.index), {}
    for i in range(s.lookback, len(months) - 1):
        now, nxt = months[i], months[i + 1]
        if not s.start <= nxt <= s.end:
            continue
        fresh = seen.loc[now] >= seen.loc[now].max() - pd.Timedelta(days=7)
        signal = (price.iloc[i - s.skip] / price.iloc[i - s.lookback] - 1)[fresh]
        signal = signal[signal.index.isin(bt.eligible(members, now, s.universe))].dropna().sort_index().sort_values(kind="stable")
        ret = (price.loc[nxt] / price.loc[now] - 1).fillna(0)

        def row(t):
            code = t.split("|")[0]
            name = next((x for a, b, x in names.get(code, []) if a <= f"{now}-31" and b > f"{now}-28"), code)
            return [code, name, round(float(signal[t]) * 100, 1), round(float(ret[t]) * 100, 1)]
        out[nxt] = {"buy": [row(t) for t in signal.index[::-1][:n]], "short": [row(t) for t in signal.index[:n]]}
    return out


if __name__ == "__main__":
    loaded = bt.load("all")
    runs, months = {}, None
    for lb, sk, top, uni in product(LOOKBACKS, SKIPS, TOPS, UNIVERSES):
        r = bt.run(bt.Settings(lookback=lb, skip=sk, top=top, universe=uni), loaded)
        months = months or list(r.index)
        assert months == list(r.index)
        runs[f"{lb}|{sk}|{int(top * 100)}|{uni}"] = [[round(float(v) * 1e4) for v in r[c]] for c in
                                                  ("long_gross", "short_gross", "long_turnover", "short_turnover", "market")] + [round(r.stocks.mean())]
    with open("data/interim/demo.json", "w") as f:
        json.dump({"months": months, "runs": runs, "picks": picks(loaded)}, f, separators=(",", ":"))
    print(len(runs), "settings exported")
