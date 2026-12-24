"""
Step 2d: ask Tiingo for the missing companies Yahoo did not have. Run AFTER recover_missing.py finishes.
Run:  export TIINGO_API_KEY=your_key        (free account at tiingo.com; never put the key in a file you push)
      caffeinate -i python3 recover_tiingo.py

Only tries tickers whose dates on Tiingo's public list cover the company's time in the index.
The free plan allows 50 requests an hour, so the script waits when needed. Safe to stop and rerun.
Identity check: the name must match, or Tiingo's prices must stop within 15 days of the index exit.
"""
import json
import os
import sqlite3
import time
import urllib.error
import urllib.request
from datetime import date, timedelta

import recover_missing as rm
from provenance import record

API, PER_HOUR = "https://api.tiingo.com/tiingo/daily/", 45


class Client:
    def __init__(self, key):
        self.key, self.sent = key, []

    def get(self, path):
        self.sent = [t for t in self.sent if time.time() - t < 3660]
        if len(self.sent) >= PER_HOUR:
            wait = 3660 - (time.time() - self.sent[0])
            print(f"  hourly limit reached, waiting {wait / 60:.0f} minutes")
            time.sleep(wait)
        self.sent.append(time.time())
        req = urllib.request.Request(API + path, headers={"Authorization": f"Token {self.key}"})
        try:
            return json.load(urllib.request.urlopen(req, timeout=60))
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            if e.code == 429:
                print("  Tiingo says the hourly limit is used up, waiting 61 minutes")
                time.sleep(3660)
                return self.get(path)
            if e.code in (401, 403):
                raise SystemExit("Tiingo refused the key. Check TIINGO_API_KEY.")
            raise


def candidates(companies, listing):
    """(company, Tiingo ticker, last date) where the listed dates cover at least 90% of its time in the index."""
    out = []
    for c in companies:
        fits = [(rm.coverage(a, b, c["start"], c["end"]), v, b) for t in c["tickers"] for v in {t, t.replace(".", "-")}
                for a, b in listing.get(v, [])]
        if fits and max(fits)[0] >= 0.9:
            out.append((c, max(fits)[1], max(fits)[2]))
    return out


def check(c, ticker, last, get):
    """Return (status, name, coverage, rows)."""
    exit_day = min(rm.day(c["end"]), date.today())
    name = "name not checked: prices stop at index exit"
    if abs((rm.day(last) - exit_day).days) > 15:
        name = (get(ticker) or {}).get("name") or ""
        if not rm.same_company(name, c["name"]) and c["id"] not in rm.KNOWN_RENAMES:
            return "different company" if name else "name unknown", name, 0.0, []
    first = max(rm.day(c["start"]), date(1996, 1, 1)) - timedelta(days=400)
    data = get(f"{ticker}/prices?startDate={first}&endDate={exit_day + timedelta(days=35)}") or []
    rows = [(d["date"][:10], *(float(d[k] or 0) for k in ("adjOpen", "adjHigh", "adjLow", "adjClose", "adjVolume"))) for d in data]
    if not rows:
        return "no data", name, 0.0, []
    while len(rows) > 1 and rows[-1][0] > c["end"] and rows[-1][4] == rows[-2][4]:
        rows.pop()                                  # flat filler rows after the company stopped trading
    cov = rm.coverage(rows[0][0], rows[-1][0], c["start"], c["end"])
    return ("partial prices" if cov < 0.9 else rm.price_problem(rows) or rm.successor_problem(c, [(r[0], r[4]) for r in rows])
            or "accepted"), name, cov, rows


def main(get=None, out=rm.OUT):
    if get is None:
        key = os.environ.get("TIINGO_API_KEY") or raise_("Set TIINGO_API_KEY first (see the top of this file).")
        get = Client(key).get
    con = sqlite3.connect(out)
    con.execute("CREATE TABLE IF NOT EXISTS tiingo_tried (Id TEXT PRIMARY KEY, Status TEXT)")
    companies = rm.missing_companies()
    status = dict(con.execute("SELECT Id, Status FROM results"))
    left = sum(c["id"] not in status for c in companies)
    if left:
        raise_(f"recover_missing.py has not checked {left} companies yet. Finish it first.")
    tried = {r[0] for r in con.execute("SELECT Id FROM tiingo_tried")}
    todo = [x for x in candidates(companies, rm.tiingo_list() or {}) if status[x[0]["id"]] in ("no data", "partial prices") and x[0]["id"] not in tried]
    print(f"{len(todo)} companies to ask Tiingo about")
    for n, (c, ticker, last) in enumerate(todo, 1):
        try:
            result, name, cov, rows = check(c, ticker, last, get)
        except Exception as e:  # not recorded, so a rerun tries again
            print(f"  {c['id']}: {e}. Stopping; rerun in an hour to continue.")
            break
        if rows and (result == "accepted" or result.startswith("suspect")):
            con.execute("DELETE FROM prices WHERE Id = ?", (c["id"],))
            con.executemany("INSERT INTO prices VALUES (?,?,?,?,?,?,?,?)", [(c["id"], ticker, *r) for r in rows])
            record(con, c["id"], "Tiingo", ticker, rows)
            con.execute("UPDATE results SET Status=?, Ticker=?, Name=?, Coverage=? WHERE Id=?", (result, ticker, f"{name} (Tiingo)", cov, c["id"]))
        con.execute("INSERT INTO tiingo_tried VALUES (?,?)", (c["id"], result))
        con.commit()
        print(f"{n:4d}/{len(todo)} {ticker:6s} {c['name'][:32]:32s} {result}")
    rm.write_report(companies, {r[0]: r[1:] for r in con.execute("SELECT * FROM results")}, rm.tiingo_list())


def raise_(message):
    raise SystemExit(message)


if __name__ == "__main__":
    main()
