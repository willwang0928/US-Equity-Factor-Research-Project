"""
Coverage check: how many of our missing S&P 500 companies does EODHD have?
Setup: export EODHD_API_KEY=your_key      (never put the key in a file)
Run:   python3 check_eodhd.py             free plan, 2 requests: matches EODHD's ticker lists to our missing companies
       python3 check_eodhd.py --history   paid plan only: downloads the matched histories and measures real coverage

The free lists have names but NO dates, so a match only means "worth checking", not "prices exist".
Raw downloads are saved unchanged in data/raw/eodhd with a fingerprint. stocks.db is not changed.
Output: docs/eodhd_coverage.md
"""
import argparse
import csv
import gzip
import hashlib
import io
import json
import os
import re
import urllib.error
import urllib.request
from collections import Counter, defaultdict
from datetime import datetime, timezone

import recover_missing as rm

API, RAW, REPORT = "https://eodhd.com/api/", "data/raw/eodhd", "docs/eodhd_coverage.md"
FIRST, LAST = "2000-01-01", "2015-12-31"   # the period the backtest uses
# Failed or were taken over by the government around the time they left the index. The reference labels several of them
# "market cap" (e.g. Enron), so its reasons alone hide failures. Hand-made list, for description only.
# The end-date test in report() skips earlier companies that used the same tickers (Mirage Resorts, the first CIT).
FAILED = {"ENE", "WCOM", "KM", "GX", "MIR", "DPH", "DCN", "DAL", "CPN", "LEH", "WM", "FNM", "FRE", "GM", "CIT"}


def get(path, name):
    """Download once, keep the raw file, and record where it came from."""
    target = f"{RAW}/{name}.gz"
    if not os.path.exists(target):
        key = os.environ.get("EODHD_API_KEY")
        if not key:
            raise SystemExit("Set EODHD_API_KEY first (see the top of this file).")
        try:
            body = urllib.request.urlopen(f"{API}{path}&api_token={key}", timeout=120).read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                body = b""
            else:
                raise SystemExit(f"EODHD answered {e.code} for {name}: {e.read()[:200].decode(errors='replace')}") from None
        os.makedirs(RAW, exist_ok=True)
        with gzip.open(target, "wb") as f:
            f.write(body)
        with open(f"{RAW}/manifest.csv", "a", newline="") as f:
            csv.writer(f).writerow([name, datetime.now(timezone.utc).isoformat(timespec="seconds"), len(body), hashlib.sha256(body).hexdigest()])
    with gzip.open(target, "rb") as f:
        return f.read().decode()


def base(code):
    """LEH_old, LEH1 and LEHQ may all be the ticker LEH."""
    return re.sub(r"(_old|_OLD|\d)+$", "", code).replace("-", ".")


def symbols(get=get):
    out = []
    for flag, status in ((1, "delisted"), (0, "active")):
        rows = json.loads(get(f"exchange-symbol-list/US?delisted={flag}&fmt=json", f"us_symbols_{status}"))
        out += [(r["Code"], r.get("Name") or "", status) for r in rows if "Stock" in (r.get("Type") or "")]
    return out


def match(companies, listing):
    """Grade each company: 'ticker and name', 'name only', 'ticker only' or 'none', with up to 5 candidate codes."""
    by_ticker, by_word = defaultdict(list), defaultdict(list)
    for s in listing:
        by_ticker[base(s[0])].append(s)
        if rm.words(s[1]):
            by_word[rm.words(s[1])[0]].append(s)
    out = {}
    for c in companies:
        same_ticker = [s for t in c["tickers"] for v in (t, t + "Q") for s in by_ticker.get(v, [])]
        both = [s for s in same_ticker if rm.same_company(s[1], c["name"])]
        first = rm.words(c["name"])[:1]
        name = [s for s in by_word.get(first[0], []) if rm.same_company(s[1], c["name"])] if first else []
        grade, found = next(((g, f) for g, f in (("ticker and name", both), ("name only", name), ("ticker only", same_ticker)) if f), ("none", []))
        out[c["id"]] = (grade, found[:5])
    return out


def history(c, found, get=get):
    """Best real coverage of the company's index membership inside the backtest period, over its candidate codes."""
    start, end, best = max(c["start"], FIRST), min(c["end"], LAST), (0.0, "", "", "")
    for code, _, _ in found:
        text = get(f"eod/{code}.US?from=1998-12-01&to=2016-12-31&fmt=csv", f"eod_{code}")
        days = sorted(r["Date"] for r in csv.DictReader(io.StringIO(text)) if r.get("Date", "")[:2] in ("19", "20"))
        if days:
            best = max(best, (rm.coverage(days[0], days[-1], start, end), code, days[0], days[-1]))
    return best


def report(companies, matched, priced, tiingo):
    checked = priced is not None
    named = lambda c: matched[c["id"]][0] in ("ticker and name", "name only")
    has = lambda c: checked and named(c) and priced[c["id"]][0] >= 0.9
    dates = lambda c: any(rm.coverage(a, b, max(c["start"], FIRST), min(c["end"], LAST)) >= 0.9 for t in c["tickers"]
                          for a, b in (tiingo or {}).get(t.replace(".", "-"), []))
    show = lambda g: f"{len(g)} | {sum(map(named, g))} ({sum(map(named, g)) / max(len(g), 1):.0%}) | " + \
        (f"{sum(map(has, g))} ({sum(map(has, g)) / max(len(g), 1):.0%})" if checked else "not checked") + f" | {sum(map(dates, g)) if tiingo else 'n/a'}"
    head = "| Missing | Name found at EODHD | EODHD prices cover 90%+ | Tiingo dates fit (name not checked) |"
    line = "|---|---|---|---|---|"
    out = ["# EODHD coverage of our missing companies", "", "Generated by `check_eodhd.py`. Only companies that were index members in "
           "2000-2015 and are missing from our data.", ""]
    if not checked:
        out += ["**A name match does not prove prices exist.** The free lists have no dates. Run with `--history` on a paid plan to measure that.", ""]
    out += ["## Overall", "", "| Group " + head, line, f"| All | {show(companies)} |", "", "## By reason for leaving", "", "| Reason " + head, line]
    out += [f"| {k} | {show([c for c in companies if c['reason'] == k])} |" for k, _ in Counter(c["reason"] for c in companies).most_common()]
    failed = [c for c in companies if c["tickers"][0] in FAILED and c["end"] > "2001-07"]
    out += [f"| **Failed near exit (hand-made list, overlaps rows above)** | {show(failed)} |", "", "## By year (members on 31 July)", "", "| Year " + head, line]
    for y in range(2000, 2016):
        out.append(f"| {y} | {show([c for c in companies if any(s <= f'{y}-07-31' < e for s, e in c['spells'])])} |")
    out += ["", "## Match quality", ""] + [f"- {k}: {v}" for k, v in Counter(g for g, _ in matched.values()).most_common()]
    out += ["", "`ticker only` means the ticker exists under another company's name, usually a reused ticker. It is not counted as found."]
    summary = len(out)
    out += ["", "## Every company", "", "| Ticker | Member | Left | Reason | Match | EODHD candidates | Prices |", "|---|---|---|---|---|---|---|"]
    for c in companies:
        g, f = matched[c["id"]]
        p = f"{priced[c['id']][0]:.0%} {priced[c['id']][1]} {priced[c['id']][2]} to {priced[c['id']][3]}" if checked and priced[c["id"]][1] else ""
        out.append(f"| {c['tickers'][0]} | {c['name']} | {c['end']} | {c['reason']} | {g} | {'; '.join(f'{a} ({b[:30]}, {s})' for a, b, s in f)} | {p} |")
    with open(REPORT, "w") as f:
        f.write("\n".join(out) + "\n")
    print("\n".join(out[:summary]))


def main(with_history=False, get=get):
    companies = [c for c in rm.missing_companies() if c["start"] <= LAST and c["end"] > FIRST]
    matched = match(companies, symbols(get))
    priced = None
    if with_history:
        priced = {}
        for n, c in enumerate(companies, 1):
            grade, found = matched[c["id"]]
            priced[c["id"]] = history(c, found if grade != "ticker only" else [], get)
            if n % 50 == 0:
                print(f"  {n} of {len(companies)} checked")
    report(companies, matched, priced, rm.tiingo_list())


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--history", action="store_true", help="paid plan: download matched price histories")
    main(p.parse_args().history)
