"""
Step 2c: get the prices from BEFORE each company joined the index.
Run:  python3 fetch_history.py     (about 10 min, safe to stop and rerun)

build_database.py only downloads prices from the day a company joined. Momentum needs the 12 months before,
and the "today's members" test needs their whole past. This saves 1998 onward for companies we already have,
in data/interim/recovered.db. stocks.db is NOT changed.
"""
import sqlite3
import time

from provenance import record
from recover_missing import OUT, price_problem

START, END = "1998-12-01", "2026-08-15"


def fetch(ticker):
    import yfinance as yf
    h = yf.Ticker(ticker).history(start=START, end=END, auto_adjust=True).dropna(subset=["Close"])
    return [(d.strftime("%Y-%m-%d"), *map(float, r)) for d, r in
            zip(h.index, h[["Open", "High", "Low", "Close", "Volume"]].itertuples(index=False))]


def disagreement(rows, ours):
    """Old and new files must describe the same stock: compare daily returns on the days both have."""
    new = {r[0]: r[4] for r in rows}
    days = [d for d in ours if d in new]
    if len(days) < 20:
        return "too few shared days to compare"
    gaps = [abs(new[b] / new[a] - ours[b] / ours[a]) for a, b in zip(days, days[1:])]
    bad = sum(g > 0.01 for g in gaps) / len(gaps)
    return f"daily returns differ from ours on {bad:.1%} of days" if bad > 0.01 else None


def main(fetch=fetch, pause=0.5, out=OUT):
    raw = sqlite3.connect("file:stocks.db?mode=ro", uri=True)
    skip = {r[0] for r in raw.execute("SELECT Ticker FROM quarantine UNION SELECT Ticker FROM price_adjustments")}
    todo = [t for t, d in raw.execute("SELECT Ticker, MIN(Date) FROM prices_clean GROUP BY Ticker") if d > "1998-12-31" and t not in skip]
    con = sqlite3.connect(out)
    con.executescript("""CREATE TABLE IF NOT EXISTS history (Ticker TEXT, Date TEXT, Open REAL, High REAL, Low REAL, Close REAL,
                                                             Volume REAL, PRIMARY KEY (Ticker, Date));
        CREATE TABLE IF NOT EXISTS history_results (Ticker TEXT PRIMARY KEY, Status TEXT);""")
    done = {r[0] for r in con.execute("SELECT Ticker FROM history_results")}
    print(f"{len(todo)} companies need earlier prices, {len(done)} already done")
    failures = 0
    for n, t in enumerate([t for t in todo if t not in done], 1):
        try:
            rows = fetch(t)
            failures = 0
        except Exception as e:
            failures += 1
            print(f"  {t}: {type(e).__name__}, will retry next run")
            if failures == 5:
                raise SystemExit("Five errors in a row. Yahoo is probably limiting us: wait an hour and rerun.")
            time.sleep(pause * 20)
            continue
        ours = dict(raw.execute("SELECT Date, Close FROM prices_clean WHERE Ticker = ? ORDER BY Date", (t,)))
        status = "no data" if not rows else price_problem(rows) or disagreement(rows, ours) or "accepted"
        if status == "accepted":
            con.executemany("INSERT OR REPLACE INTO history VALUES (?,?,?,?,?,?,?)", [(t, *r) for r in rows])
            record(con, t, "Yahoo", t, rows)
        con.execute("INSERT OR REPLACE INTO history_results VALUES (?,?)", (t, status))
        con.commit()
        print(f"{n:4d} {t:6s} {status}")
        time.sleep(pause)
    print("\nSummary (companies not accepted keep the prices we already had):")
    for s, k in con.execute("SELECT Status, COUNT(*) FROM history_results GROUP BY Status ORDER BY 2 DESC LIMIT 25"):
        print(f"  {k:4d}  {s}")


if __name__ == "__main__":
    main()
