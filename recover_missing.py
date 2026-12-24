"""
Step 2b: try to find free prices for S&P 500 companies that are missing from our data.
Run:  python3 recover_missing.py            (about 10-20 min, safe to stop and rerun)
      python3 recover_missing.py --limit 15 (quick trial)

stocks.db is NOT changed. Prices go to data/interim/recovered.db, the audit to docs/recovery_report.md.
A ticker is accepted only if ALL hold, because old tickers get reused by other companies:
  1. Yahoo's company name matches the member's name
  2. Yahoo's prices cover at least 90% of its time in the index (from 1996)
  3. The prices pass basic checks (none at or below zero, no one-day gain over 100%, no long frozen stretch)
Everything else is kept in the report with the reason it was not accepted.
"""
import argparse
import csv
import io
import os
import re
import sqlite3
import time
import urllib.request
import zipfile
from collections import Counter, defaultdict
from datetime import date, timedelta

import compare_membership as cm

OUT, REPORT = "data/interim/recovered.db", "docs/recovery_report.md"
TIINGO = "https://apimedia.tiingo.com/docs/tiingo/daily/supported_tickers.zip"
NOISE = set("the inc incorporated corp corporation co company companies cos ltd limited plc group holdings holding "
            "industries enterprises class common stock new of and nv sa".split())
GENERIC = set("american general united first national international standard allied new southern northern western".split())
day = date.fromisoformat


def words(name):
    name = name.lower().replace("'", "").replace(".", "")
    return [w for w in re.sub(r"[^a-z0-9 ]", " ", name).split() if w not in NOISE]


def same_company(a, b):
    """Strict on purpose: first two meaningful words must match (one is enough only if it is not a generic word)."""
    a, b = words(a), words(b)
    n = min(2, len(a), len(b))
    return n > 0 and a[:n] == b[:n] and (n == 2 or a == b or a[0] not in GENERIC)


def price_problem(rows):
    """Return why prices look wrong, or None. Suspect prices are kept but not accepted (quarantine, not delete)."""
    close = [r[4] for r in rows]
    if min(close) <= 0:
        return "suspect: price at or below zero"
    frozen = 0
    for i, (a, b) in enumerate(zip(close, close[1:]), 1):
        if b / a > 2:
            return f"suspect: one-day gain of {b / a - 1:.0%} on {rows[i][0]}"
        frozen = frozen + 1 if a == b else 0
        if frozen >= 20:
            return f"suspect: price frozen for 20 days up to {rows[i][0]}"
    return None


def coverage(first, last, start, end):
    start = max(day(start), date(1996, 1, 1))
    end = min(day(end), date.today())
    return max(0.0, (min(day(last), end) - max(day(first), start)).days / max((end - start).days, 1))


def missing_companies():
    """Companies in the reference index history that we have no membership record for."""
    cm.fetch()
    con = sqlite3.connect("file:stocks.db?mode=ro", uri=True)
    members = con.execute("SELECT Ticker, Start_Date, End_Date FROM membership").fetchall()
    companies, _ = cm.load_reference()
    monthly, missing, _ = cm.compare(companies, members, {})
    why = {(r["ticker"], r["date"]): r["reason"] for r in csv.DictReader(open("data/external/fja_changes.csv"))
           if r["action"] == "remove"}
    out = []
    for i, gone in missing.items():
        c = companies[i]
        if len(gone) == sum(any(s <= m[0] < e for s, e in c["spells"]) for m in monthly):
            start, end = min(s for s, _ in c["spells"]), max(e for _, e in c["spells"])
            out.append({"id": f"{c['last']}|{start}", "name": c["name"], "tickers": [c["last"]] + sorted(c["tickers"] - {c["last"]}),
                        "spells": c["spells"],
                        "start": start, "end": end, "reason": why.get((c["last"], end), "still in index")})
    return sorted(out, key=lambda c: c["id"])


def missing_spells(ids):
    """Index membership dates for recovered companies, in the shape of our membership table."""
    import pandas as pd
    rows = [(c["id"], s, e) for c in missing_companies() if c["id"] in ids for s, e in c["spells"]]
    return pd.DataFrame(rows, columns=["Ticker", "Start_Date", "End_Date"])


def fetch_yahoo(ticker, start, end):
    """Return (company name, rows). Extra year before for momentum, extra month after for the last return."""
    import yfinance as yf
    t = yf.Ticker(ticker.replace(".", "-"))
    first = (max(day(start), date(1996, 1, 1)) - timedelta(days=400)).isoformat()
    last = (min(day(end), date.today()) + timedelta(days=35)).isoformat()
    h = t.history(start=first, end=last, auto_adjust=True)
    info = (t.info or {}) if len(h) else {}
    rows = [(d.strftime("%Y-%m-%d"), *map(float, r)) for d, r in
            zip(h.index, h[["Open", "High", "Low", "Close", "Volume"]].itertuples(index=False)) if r[3] == r[3]]
    return info.get("longName") or info.get("shortName") or "", rows


def try_yahoo(c, fetch):
    best = ("no data", "", "", 0.0, [])
    for t in c["tickers"]:
        name, rows = fetch(t, c["start"], c["end"])
        if not rows:
            continue
        cov = coverage(rows[0][0], rows[-1][0], c["start"], c["end"])
        status = ("no overlap" if cov == 0 else "different company" if name and not same_company(name, c["name"])
                  else "name unknown" if not name else "partial prices" if cov < 0.9 else "accepted")
        if status == "accepted":
            return price_problem(rows) or status, t, name, cov, rows
        if cov >= best[3]:
            best = (status, t, name, cov, rows)
    return best


def tiingo_list():
    """Tiingo's free public ticker list (no account needed): dates only, no names, no prices."""
    path = "data/interim/tiingo_tickers.zip"
    try:
        if not os.path.exists(path):
            urllib.request.urlretrieve(TIINGO, path)
        z = zipfile.ZipFile(path)
        found = defaultdict(list)
        for r in csv.DictReader(io.TextIOWrapper(z.open(z.namelist()[0]))):
            if r["startDate"] and r["endDate"]:
                found[r["ticker"].upper()].append((r["startDate"], r["endDate"]))
        return found
    except Exception as e:
        print("Tiingo list unavailable:", e)
        return None


def write_report(companies, results, tiingo):
    done = [c for c in companies if c["id"] in results]
    count = Counter(results[c["id"]][0].split(":")[0] for c in done)
    maybe = {c["id"]: bool(tiingo) and any(coverage(a, b, c["start"], c["end"]) >= 0.9 for t in c["tickers"]
                                         for a, b in tiingo.get(t.replace(".", "-"), [])) for c in done}
    out = ["# Recovery of missing companies", "", "Generated by `recover_missing.py`. `stocks.db` is unchanged.", "",
           f"Missing companies checked: {len(done)} of {len(companies)}. Accepted from Yahoo: {count['accepted']}.", "",
           "| Why it left the index | Checked | Accepted from Yahoo | Not accepted, but Tiingo dates fit |", "|---|---|---|---|"]
    for k in sorted({c["reason"] for c in done}):
        g = [c for c in done if c["reason"] == k]
        ok = sum(results[c["id"]][0] == "accepted" for c in g)
        more = sum(maybe[c["id"]] and results[c["id"]][0] != "accepted" for c in g)
        out.append(f"| {k} | {len(g)} | {ok} ({ok / len(g):.0%}) | {more if tiingo else 'not checked'} |")
    out += ["", "Tiingo matches use dates only, so they are leads and not confirmed companies.", "",
            "**Warning:** if companies removed for size are recovered but acquired or bankrupt ones are not, "
            "the recovered data is still survivor-biased.", "", "## Outcomes", ""]
    out += [f"- {k}: {v}" for k, v in count.most_common()]
    out += ["", "## Every company", "", "| Ticker | Member | Left | Reason | Result | Yahoo name | Coverage |", "|---|---|---|---|---|---|---|"]
    for c in done:
        s, t, n, cov = results[c["id"]]
        out.append(f"| {t or c['tickers'][0]} | {c['name']} | {c['end']} | {c['reason']} | {s} | {n} | {cov:.0%} |")
    with open(REPORT, "w") as f:
        f.write("\n".join(out) + "\n")
    print("\n".join(out[:out.index("## Every company")]))

def run(limit=None, fetch=fetch_yahoo, pause=0.6, out=OUT):
    os.makedirs("data/interim", exist_ok=True)
    con = sqlite3.connect(out)
    con.executescript("""CREATE TABLE IF NOT EXISTS results (Id TEXT PRIMARY KEY, Status TEXT, Ticker TEXT, Name TEXT, Coverage REAL);
        CREATE TABLE IF NOT EXISTS prices (Id TEXT, Ticker TEXT, Date TEXT, Open REAL, High REAL, Low REAL, Close REAL,
                                           Volume REAL, PRIMARY KEY (Id, Date));""")
    companies = missing_companies()
    done = {r[0] for r in con.execute("SELECT Id FROM results")}
    failures, todo = 0, [c for c in companies if c["id"] not in done][:limit]
    for n, c in enumerate(todo, 1):
        try:
            status, t, name, cov, rows = try_yahoo(c, fetch)
            failures = 0
        except Exception as e:  # network or rate limit: not recorded, so a rerun tries again
            failures += 1
            print(f"  {c['id']}: {type(e).__name__}, will retry next run")
            if failures == 5:
                print("Five errors in a row. Yahoo is probably limiting us: wait an hour and rerun.")
                break
            time.sleep(pause * 20)
            continue
        if status == "accepted" or status.startswith("suspect"):
            con.executemany("INSERT OR REPLACE INTO prices VALUES (?,?,?,?,?,?,?,?)", [(c["id"], t, *r) for r in rows])
        con.execute("INSERT OR REPLACE INTO results VALUES (?,?,?,?,?)", (c["id"], status, t, name, cov))
        con.commit()
        print(f"{n:4d} {c['tickers'][0]:6s} {c['name'][:32]:32s} {status}")
        time.sleep(pause)
    results = {r[0]: r[1:] for r in con.execute("SELECT * FROM results")}
    write_report(companies, results, tiingo_list())


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--limit", type=int, help="only try this many companies")
    run(p.parse_args().limit)
