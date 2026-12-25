"""
Reproducible data-cleaning step. Run after build_database.py:  python clean_data.py

Nothing is deleted or edited. The raw `tickers` and `membership` tables stay as downloaded.
  quarantine         which price rows are excluded, why, and the evidence
  price_adjustments  documented corrections to a vendor adjustment error
  prices_clean       VIEW = raw prices - excluded rows, with corrections applied
Factor and backtest code should read `prices_clean`, never `tickers`.
"""
import sqlite3
from datetime import date, timedelta

DB_PATH = "stocks.db"
AUDIT_PATH = "docs/data_audit.md"
ALL = ("1900-01-01", "2999-12-31")

# (ticker, start, end, status, reason, evidence). status: excluded | review
QUARANTINE = [
    ("NCC", *ALL, "excluded", "Blended series; not in membership", "research_log 2026-08-08"),
    ("CPWR", *ALL, "excluded", "Implausible price levels; not in membership", "research_log 2026-08-08"),
    ("FB", *ALL, "excluded", "Reused ticker: ProShares S&P 500 Dynamic Buffer ETF, not Facebook (see META)",
     "https://www.proshares.com/our-etfs/strategic/fb (inception 2025-06-24)"),
    ("PCLN", *ALL, "excluded", "Reused ticker: Pictet Cleaner Planet ETF, not Priceline (see BKNG)",
     "https://finance.yahoo.com/quote/PCLN/analysis/ (inception 2025-10-15)"),
    ("ACT", *ALL, "excluded", "Reused ticker: Enact Holdings, not Watson/Actavis",
     "https://www.clearygottlieb.com/news-and-insights/news-listing/enact-holdings-%24291-million-ipo"),
    ("CVG", *ALL, "excluded", "Not Convergys: close 2000-12-29 is $2.63 vs $45.31 in its 10-K; 2001 moves the opposite way",
     "https://www.sec.gov/Archives/edgar/data/0001062047/000102140802003659/d10k.txt"),
    ("MEE", *ALL, "excluded", "Two price levels (~$0.46 and ~$40) mixed day to day; ~0 volume; 196 days missing",
     "Internal check, 2010-01-04 to 2010-01-25"),
    ("BUD", *ALL, "excluded", "Reused ticker: AB InBev ADR (from 2009-07-01), a Belgian company, not S&P member Anheuser-Busch (acquired 2008-11-18)",
     "https://247wallst.com/banking-finance-and-taxes/2009/09/11/budweiser-returns-for-us-investors-bud-tap-sam-hook-abv/"),
]
# Cooper Industries is genuine except for single days printed near $0.08 (real range $51-$79).
for d in ("2011-11-22", "2012-05-21", "2012-11-21", "2012-11-26", "2012-11-28", "2012-11-30"):
    QUARANTINE.append(("CBE", d, d, "excluded", "Stray price near $0.08; neighbours are $51-$79", "Internal check"))

# DHR / Fortive spin-off. Issuer-published average of high and low:
#   DHR 2016-07-01 $101.91 | DHR 2016-07-05 $78.94 | FTV 2016-07-05 $49.11 (1 FTV per 2 DHR)
DHR_TRUE_RATIO = (78.94 + 49.11 / 2) / 101.91  # 1.0156 = holder's real one-day growth
DHR_EVIDENCE = "https://investors.danaher.com/canadian-shareholder-info ; Danaher Form 8937"


def mid(cur, ticker, day):
    return cur.execute("SELECT (High + Low) / 2 FROM tickers WHERE Ticker=? AND Date=?", (ticker, day)).fetchone()[0]


def build_clean_layer(cur):
    cur.execute("DROP VIEW IF EXISTS prices_clean")
    cur.execute("DROP TABLE IF EXISTS quarantine")
    cur.execute("DROP TABLE IF EXISTS price_adjustments")
    cur.execute("""CREATE TABLE quarantine (Ticker TEXT, Start_Date TEXT, End_Date TEXT, Status TEXT,
                   Reason TEXT, Evidence TEXT, PRIMARY KEY (Ticker, Start_Date))""")
    cur.executemany("INSERT INTO quarantine VALUES (?,?,?,?,?,?)", QUARANTINE)

    # The vendor over-adjusted pre-spin prices, creating a fake +61% day. Rescale them so the
    # one-day move equals the issuer-documented value. Other days' returns do not change.
    factor = mid(cur, "DHR", "2016-07-05") / mid(cur, "DHR", "2016-07-01") / DHR_TRUE_RATIO
    cur.execute("""CREATE TABLE price_adjustments (Ticker TEXT, Before_Date TEXT, Factor REAL,
                   Reason TEXT, Evidence TEXT, PRIMARY KEY (Ticker, Before_Date))""")
    cur.execute("INSERT INTO price_adjustments VALUES (?,?,?,?,?)",
                ("DHR", "2016-07-05", factor, "Fortive spin-off over-adjusted by vendor", DHR_EVIDENCE))
    cur.execute("""CREATE VIEW prices_clean AS
        SELECT t.Ticker, t.Date, t.Open * COALESCE(a.Factor, 1) AS Open, t.High * COALESCE(a.Factor, 1) AS High,
               t.Low * COALESCE(a.Factor, 1) AS Low, t.Close * COALESCE(a.Factor, 1) AS Close, t.Volume
        FROM tickers t
        LEFT JOIN price_adjustments a ON a.Ticker = t.Ticker AND t.Date < a.Before_Date
        WHERE NOT EXISTS (SELECT 1 FROM quarantine q WHERE q.Ticker = t.Ticker AND q.Status = 'excluded'
                          AND t.Date BETWEEN q.Start_Date AND q.End_Date)""")
    return factor


def scan(cur, source, checkpoints):
    """One pass: row count, tickers, one-day moves over 100%, and tickers priced near each checkpoint."""
    windows = {}
    for cp in checkpoints:
        for k in range(8):
            windows[(date.fromisoformat(cp) - timedelta(days=k)).isoformat()] = cp
    rows, tickers, jumps, priced, last = 0, set(), 0, {cp: set() for cp in checkpoints}, (None, None)
    for ticker, day, close in cur.execute(f"SELECT Ticker, Date, Close FROM {source} ORDER BY Ticker, Date"):
        rows += 1
        tickers.add(ticker)
        if last[0] == ticker and abs(close / last[1] - 1) > 1:
            jumps += 1
        last = (ticker, close)
        if day in windows:
            priced[windows[day]].add(ticker)
    return rows, tickers, jumps, priced


def write_audit(cur, factor):
    cps = [f"{y}-07-31" for y in (1980, 1990, 1995, 2000, 2003, 2005, 2008, 2010, 2013, 2015, 2018, 2020, 2023, 2026)]
    before, after = scan(cur, "tickers", cps), scan(cur, "prices_clean", cps)
    out = ["# Data audit: before and after cleaning", "", "Generated by `clean_data.py`. Do not edit by hand.", "",
           "| Check | Before (`tickers`) | After (`prices_clean`) |", "|---|---|---|",
           f"| Price rows | {before[0]:,} | {after[0]:,} |", f"| Tickers with prices | {len(before[1])} | {len(after[1])} |",
           f"| One-day moves over 100% | {before[2]} | {after[2]} |", "",
           "## Historical constituent coverage", "",
           "Members = tickers our reconstruction says were in the index. The real index has about 500 companies.", "",
           "| Date | Members found | Priced before | Priced after | Priced after, vs ~500 | Members still open-ended |",
           "|---|---|---|---|---|---|"]
    for cp in cps:
        mem = dict(cur.execute("SELECT Ticker, MAX(End_Date IS NULL) FROM membership WHERE Start_Date<=? AND "
                               "(End_Date IS NULL OR End_Date>=?) GROUP BY Ticker", (cp, cp)).fetchall())
        b, a = len(before[3][cp] & mem.keys()), len(after[3][cp] & mem.keys())
        out.append(f"| {cp} | {len(mem)} | {b} | {a} | {a / 5:.0f}% | {sum(mem.values())} |")
    out += ["", "## Quarantined securities", "", "| Ticker | Rows | Status | Reason | Evidence |", "|---|---|---|---|---|"]
    for t, s, e, st, why, ev in cur.execute("SELECT * FROM quarantine ORDER BY Status, Ticker, Start_Date").fetchall():
        n = cur.execute("SELECT COUNT(*) FROM tickers WHERE Ticker=? AND Date BETWEEN ? AND ?", (t, s, e)).fetchone()[0]
        out.append(f"| {t}{'' if s == ALL[0] else ' ' + s} | {n:,} | {st} | {why} | {ev} |")
    out += ["", "## Price corrections", "",
            f"- DHR before 2016-07-05 multiplied by {factor:.4f}. One-day growth on the spin-off date becomes "
            f"{DHR_TRUE_RATIO - 1:+.2%}, from issuer prices. Evidence: {DHR_EVIDENCE}"]
    late = cur.execute("""SELECT m.Ticker, m.Start_Date, MIN(t.Date) FROM membership m JOIN tickers t ON t.Ticker=m.Ticker
        GROUP BY m.Ticker HAVING julianday(MIN(t.Date)) - julianday(MIN(m.Start_Date)) > 365
        AND MIN(t.Date) > '1990-01-01'""").fetchall()
    out += ["", "## Reused-ticker check", "",
            "Prices starting over a year after joining the index can mean the ticker now belongs to another company:", ""]
    out += [f"- {t}: joined {s}, prices start {f}" for t, s, f in late]
    with open(AUDIT_PATH, "w") as f:
        f.write("\n".join(out) + "\n")


if __name__ == "__main__":
    con = sqlite3.connect(DB_PATH)
    con.execute("PRAGMA journal_mode=MEMORY")
    adj = build_clean_layer(con.cursor())
    con.commit()
    write_audit(con.cursor(), adj)
    con.close()
    print(f"Clean layer built. Audit written to {AUDIT_PATH}")
