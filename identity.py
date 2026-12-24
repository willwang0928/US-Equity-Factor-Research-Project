"""
Is this price history really the company we are missing? Used by the download scripts; nothing to run here.
A matching ticker is not enough (tickers are reused) and a matching name is not enough (buyers keep the bought name).
"""
import re
from datetime import date, timedelta

NOISE = set("the inc incorporated corp corporation co company companies cos ltd limited plc group holdings holding "
            "industries enterprises class common stock new of and nv sa".split())
GENERIC = set("american general united first national international standard allied new southern northern western".split())

# Same company under a new name, so the automatic name check fails. Each was reviewed by hand (docs/research_log.md).
KNOWN_RENAMES = {"CNX|2006-06-28|2016-03-04": "CONSOL Energy became CNX Resources", "NOV|2005-03-14|2021-09-20": "National Oilwell Varco became NOV",
                 "OI|1997-08-04|2000-12-11": "Owens-Illinois became O-I Glass", "PCG|1996-01-02|2019-01-18": "PG&E Corp is the listed parent",
                 "TEL|2007-07-02|2009-06-26": "Tyco Electronics became TE Connectivity", "XRAY|2008-11-14|2024-04-03": "Dentsply became Dentsply Sirona"}
# The reference says "acquired", but the company was not: it is still listed as itself.
STILL_ITSELF = {"GT|1996-01-02|2019-02-27": "Goodyear"}


def words(name):
    name = name.lower().replace("'", "").replace(".", "")
    return [w for w in re.sub(r"[^a-z0-9 ]", " ", name).split() if w not in NOISE]


def same_company(a, b):
    """Strict on purpose: first two meaningful words must match (one is enough only if it is not a generic word)."""
    a, b = words(a), words(b)
    n = min(2, len(a), len(b))
    return n > 0 and a[:n] == b[:n] and (n == 2 or a == b or a[0] not in GENERIC)


def successor_problem(c, prices):
    """An acquired or replaced company should stop trading. If its price still moves 20+ days after it left the index,
    the prices probably belong to the buyer. A flat price is only leftover filler. prices: [(date, close)]"""
    if c["reason"] not in ("acquired", "rename") or c["id"] in STILL_ITSELF:
        return None
    cutoff = (min(date.fromisoformat(c["end"]), date.today()) + timedelta(days=20)).isoformat()
    after = [p for d, p in prices if d > cutoff]
    moves = sum(a != b for a, b in zip(after, after[1:]))
    return "suspect: still trading after it was acquired, may be the buyer's prices" if moves >= 3 else None


def review(con, companies):
    """Re-check earlier results with the rules above. Suspect prices are kept in the file but not used."""
    for c in companies:
        row = con.execute("SELECT Status FROM results WHERE Id = ?", (c["id"],)).fetchone()
        if row and row[0] == "different company" and c["id"] in KNOWN_RENAMES:
            con.execute("DELETE FROM results WHERE Id = ?", (c["id"],))      # so it is downloaded again
        elif row and row[0] == "accepted":
            problem = successor_problem(c, con.execute("SELECT Date, Close FROM prices WHERE Id = ? ORDER BY Date", (c["id"],)).fetchall())
            if problem:
                con.execute("UPDATE results SET Status = ? WHERE Id = ?", (problem, c["id"]))
                print(f"  {c['tickers'][0]} {c['name']}: {problem}")
    con.commit()
