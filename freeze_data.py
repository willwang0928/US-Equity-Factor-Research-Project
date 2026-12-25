"""
Last data step: apply reviewed exclusions, look for missed stock splits, then record fingerprints of the final dataset.
Run:  python3 freeze_data.py        writes docs/data_freeze.md. stocks.db is not changed, and no price is edited or deleted.
"""
import hashlib
import sqlite3
from datetime import datetime, timezone

import compare_membership as cm
from backtest import eligible, load

EXTRA, USED_FROM, USED_TO = "data/interim/recovered.db", "1998-12-01", "2015-12-31"
# Found by reading every one-day move over 60% up or 37% down. Decided before any backtest was run on the new data.
REVIEWED = {"JCI": "history before 2007-07-02 is Tyco's; the 53% drop that day is Tyco splitting into three companies, not a loss"}
# These look like splits but both providers show the same move, so they are kept.
CONFIRMED = {"AES", "HIG", "WMB"}


def split_like(rows):
    """First one-day move that is almost exactly 2x, 3x ... 10x (or a half, a third ...): probably an unadjusted split."""
    for (_, a), (d, b) in zip(rows, rows[1:]):
        if a > 0 and b > 0 and USED_FROM <= d <= USED_TO:
            r = max(b / a, a / b)
            if r > 1.9 and abs(r / round(r) - 1) < 0.02 and round(r) <= 10:
                return f"suspect: {b / a - 1:+.1%} on {d} looks like a missed split"
    return None


def main():
    con = sqlite3.connect(EXTRA)
    con.execute("PRAGMA journal_mode = MEMORY")
    notes = []
    for table, results, key in (("prices", "results", "Id"), ("history", "history_results", "Ticker")):
        for k, in con.execute(f"SELECT {key} FROM {results} WHERE Status = 'accepted'").fetchall():
            rows = con.execute(f"SELECT Date, Close FROM {table} WHERE {key} = ? ORDER BY Date", (k,)).fetchall()
            problem = (f"suspect: {REVIEWED[k]}" if table == "history" and k in REVIEWED else None) or \
                (None if k.split("|")[0] in CONFIRMED else split_like(rows))
            if problem:
                con.execute(f"UPDATE {results} SET Status = ? WHERE {key} = ?", (problem, k))
                notes.append(f"- `{k}`: {problem}")
    con.commit()
    kept = con.execute("SELECT Status, COUNT(*) FROM results GROUP BY substr(Status, 1, 7) ORDER BY 2 DESC").fetchall()
    suspects = con.execute("SELECT Id, Status FROM results WHERE Status LIKE 'suspect%' UNION SELECT Ticker, Status FROM history_results "
                           "WHERE Status LIKE 'suspect%'").fetchall()
    companies, _ = cm.load_reference()
    out = ["# Final dataset", "", f"Frozen {datetime.now(timezone.utc).isoformat(timespec='minutes')} by `freeze_data.py`.", "",
           "## Fingerprints (SHA-256)", ""]
    for path in ("stocks.db", EXTRA):
        with open(path, "rb") as f:
            out.append(f"- `{path}`: `{hashlib.file_digest(f, 'sha256').hexdigest() if hasattr(hashlib, 'file_digest') else hashlib.sha256(f.read()).hexdigest()}`")
    out += ["", "## Share of real index members with usable prices (31 July)", "", "| Year | Members | Before recovery | After recovery |", "|---|---|---|---|"]
    before, after = load("original"), load("all")
    for y in range(2000, 2016):
        m, real = f"{y}-07", sum(any(s <= f"{y}-07-31" < e for s, e in c["spells"]) for c in companies)
        have = [len(eligible(mem, m, "historical") & set(px.columns[px.loc[m].notna()])) for px, _, mem in (before, after)]
        out.append(f"| {y} | {real} | {have[0]} ({have[0] / real:.0%}) | {have[1]} ({have[1] / real:.0%}) |")
    out += ["", "## Missing companies", ""] + [f"- {s.split(':')[0]}: {n}" for s, n in kept]
    out += ["", "## Prices kept in the file but not used", ""] + [f"- `{k}`: {s}" for k, s in suspects]
    with open("docs/data_freeze.md", "w") as f:
        f.write("\n".join(out) + "\n")
    print("\n".join(notes + out))


if __name__ == "__main__":
    main()
