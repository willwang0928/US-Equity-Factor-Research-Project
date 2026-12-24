"""Records where every added price history came from. Used by the download scripts; nothing to run here."""
import hashlib
from datetime import datetime, timezone


def record(con, key, provider, ticker, rows):
    """One row per history: provider, ticker, download time, date range, row count and a fingerprint of the prices."""
    con.execute("""CREATE TABLE IF NOT EXISTS provenance (Id TEXT PRIMARY KEY, Provider TEXT, Ticker TEXT, Downloaded TEXT,
                                                          First_Date TEXT, Last_Date TEXT, Row_Count INTEGER, Sha256 TEXT)""")
    con.execute("INSERT OR REPLACE INTO provenance VALUES (?,?,?,?,?,?,?,?)",
                (key, provider, ticker, datetime.now(timezone.utc).isoformat(timespec="seconds"), rows[0][0], rows[-1][0],
                 len(rows), hashlib.sha256(repr([tuple(r) for r in rows]).encode()).hexdigest()))
