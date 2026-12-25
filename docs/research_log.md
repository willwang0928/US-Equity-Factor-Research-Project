# Research Log

Running log of hypotheses, what was tried, what worked, what didn't (including negative results), and why each design decision was made.

## Template

### YYYY-MM-DD — Title

**Hypothesis:**

**What was tried:**

**Result:**

**Why (design rationale):**

## Entries

### 2026-08-03 — Membership reconstruction algorithm

**Hypothesis:** To build a survivorship-bias-free universe, historical S&P 500 membership needs to be reconstructed from add/remove events over time, not taken from today's constituent list.

**What was tried:** Loaded Wikipedia's table of S&P 500 index changes (Added/Removed tickers + dates). Wrote a loop walking through events in chronological order, tracking currently-active constituents and recording completed membership intervals as they closed.

**Result:** Hit two bugs: (1) dates were stored as plain text, so sorting wasn't actually chronological — fixed with `pd.to_datetime`; (2) some "Removed" events referenced tickers that were never recorded as "Added" (Wikipedia's pre-1976 data is incomplete), causing a crash — fixed by skipping with a logged note instead of crashing. Final version also captures still-active tickers (never removed) with `None` as end date. Produced 384 reconstructed membership intervals.

**Why (design rationale):** Using only today's S&P 500 list would hide every company that was removed (bankruptcy, M&A, delisting), making backtests look artificially strong (survivorship bias). Reconstructing real membership windows lets later factor analysis restrict to companies actually eligible on any given historical date.

### 2026-08-06 — Membership persisted to DB + OHLCV pipeline

**Hypothesis:** Reconstructed data needs to live in the actual SQLite database (not notebook memory) to persist across sessions; a price pipeline needs to be proven on one ticker before scaling to hundreds.

**What was tried:** Cleared fake test rows from `membership`, converted `Timestamp` objects to date strings, inserted all 384 records. Built a `yfinance`-based OHLCV pipeline, proved it end-to-end on AAPL, then scaled it into a loop over all 384 historical tickers, using each ticker's own `membership.Start_Date` as the download start and `auto_adjust=True` to avoid split/dividend price distortion.

**Result:** 384 membership records persisted. The OHLCV loop needed several rounds of debugging (Timestamp-binding errors, a missing `continue` that caused some failed tickers to be double-counted) before a clean run: 651,843 rows inserted for 307/384 tickers; 77 failed with no data available, almost entirely due to real M&A/bankruptcy/delisting (e.g. `ABK`, `ALXN`, `CERN`, `ATVI`, `TWTR`, `SIVB`, `FRC`).

**Why (design rationale):** Downloading from each ticker's actual index-join date (rather than a fixed date) preserves real history instead of an arbitrarily truncated window. `auto_adjust=True` ensures price series reflect true investor returns, not split/dividend artifacts. Missing tickers are logged as an honest, documented limitation rather than silently dropped.

### 2026-08-07 — Data quality spot-check uncovered two pipeline bugs

**Hypothesis:** Before building factors on top of the 651,843-row `tickers` table, it needs a basic quality pass — duplicates, nulls, zero/negative prices and volume — to catch pipeline errors before they silently corrupt downstream calculations.

**What was tried:** Ran a sequence of SQL checks against `tickers`: duplicate `(Ticker, Date)` pairs (structurally impossible — that pair is the table's composite primary key), null OHLCV values (none found), and zero/negative price or volume (`WHERE Volume <= 0`). The volume check surfaced two tickers, `CPWR` and `CVG`, with thousands of zero-volume rows each — far beyond an isolated no-trade day. Digging into `CPWR` specifically: `membership.End_Date` correctly showed 2011-12-31 (when it left the S&P 500 index), but the `tickers` table had rows for `CPWR` all the way out to 2026-07-31, with real (nonzero-volume) trades mixed in as late as 2026-08-05 — over a decade past when the real Compuware stopped existing as a public company.

Traced this to the OHLCV download loop (in `USProjectTester.ipynb`): (1) it called `yf.download(ticker, start=start_date, end=date.today(), ...)` for every ticker, never referencing `membership.End_Date` at all, so delisted tickers kept requesting/receiving years of data past when they should have stopped; and (2) an earlier, unrelated cell used `date` as a `for`-loop variable name (`for ticker, date, open_price, ... in real_tickers[...]`), which shadowed the `datetime.date` class imported at the top of the notebook — so once that cell had been run in the session, `date.today()` in the download loop crashed with `'str' object has no attribute 'today'` for every currently-active ticker (`End_Date is None`), silently failing 325 tickers on the first fix attempt.

**Result:** Fixed both: `query1` now selects `End_Date` alongside `Ticker`/`Start_Date`; the download loop computes `end = end_date if end_date else date.today()` and passes that to `yf.download`; the shadowing loop variable was renamed to `tick_date`. Cleared `tickers`, restarted the kernel (to guarantee no other stale/shadowed state survived), and re-ran the full pipeline: 581,612 rows for 300/384 tickers, 84 failures (up from 77 — expected, since a few tickers previously received phantom post-delisting data instead of correctly failing/truncating). `CPWR` now correctly maxes out at 2011-12-30. Noted but not yet fixed: a handful of tickers (`JOYG`, `KORS`, `LUK`, `TSO`, `WLP`) still show `End_Date IS NULL` in `membership` despite being real historical renames/acquisitions (Joy Global, Michael Kors→Capri, Leucadia→Jefferies, Tesoro→Andeavor, WellPoint→Anthem) — likely gaps in the Wikipedia-sourced add/remove event table from the 2026-08-03 membership reconstruction, where a ticker rename wasn't captured as a clean "Removed" event.

**Why (design rationale):** A pipeline that silently downloads data past a security's real lifetime produces exactly the kind of quiet, plausible-looking corruption that's hardest to catch later (flat prices, occasional real-looking volume) — it wouldn't have thrown an error, just poisoned any factor or backtest touching those tickers. Bounding every download by the ticker's actual `membership` window, and fixing the variable-shadowing bug outright (rather than just re-running cells in the right order) closes off a class of bug that would otherwise resurface unpredictably.

**Follow-up — OHLC internal-consistency check:** Also checked for logically impossible rows (`High < Low`, or `Open`/`Close` falling outside `[Low, High]`). A naive strict-inequality check flagged ~250 rows, but nearly all were floating-point noise from the `auto_adjust` recalculation (differences on the order of 1e-13 — e.g. `Close` a few units in the 15th decimal place below `Low`). Rewrote the check with a $0.01 tolerance; first attempt still over-flagged because the tolerance was subtracted (`Open > High - 0.01`) instead of added (`Open > High + 0.01`) on the two "shouldn't exceed High" conditions — `High - 0.01` makes the threshold looser, not stricter, so it matched the extremely common case of `Open`/`Close` landing exactly at `High`. After fixing the sign, only 2 genuine violations remain out of 581,612 rows: `NCC` (2013-11-15) and `UA` (2021-05-05), both with `Open` a few cents below `Low`. Decision: leave both rows in place rather than editing or dropping them — the sample is too small to matter for any factor/backtest, and there's no reliable way to know the "correct" value to substitute. Revisit only if either ticker surfaces as an outlier in an actual factor calculation later.

Still open: the `End_Date IS NULL` rename gaps (`JOYG`, `KORS`, `LUK`, `TSO`, `WLP`) in `membership` — carried forward rather than declared "done" prematurely.

### 2026-08-08 — Single-day extreme-price-jump check surfaced two more bad tickers

**Hypothesis:** Beyond internal OHLC consistency, `tickers` should be checked for implausible single-day price moves — a day-over-day `Close` change beyond some threshold (started at ±20%) — since these can indicate either genuine volatility or further pipeline/data-source corruption, similar to what the zero-volume and OHLC checks had already caught.

**What was tried:** Used `LAG(Close, 1) OVER (PARTITION BY Ticker ORDER BY Date)` to pull each row's previous trading day's `Close` alongside the current one, wrapped as a subquery, then filtered for `|percent change| > 20%`. The initial run returned a long list dominated by explainable volatility (COVID-crash-week moves in `AAL`, `DAL`, `CCL`, etc.), but two tickers stood out for the wrong reasons:

- `NCC`: hundreds of rows alternating between two price levels roughly every Friday, for six-plus years straight — not plausible market behavior. Looked up the ticker and confirmed `NCC` is used by multiple, unrelated companies across exchanges; `yfinance` had evidently returned a blended/mismatched series under that one symbol.
- `CPWR`: prices forming a "staircase" (same value repeated for many consecutive days, consistent with thin trading), but reaching implausible levels for the real company (Compuware) — e.g. ~$230/share in December 2006, versus its actual $5-$20 range through most of 2007-2011. Confirmed via `membership` that `CPWR` only has one clean interval (1998-12-11 to 2011-12-31), ruling out a multiple-download/adjustment-mismatch theory. Root cause not fully pinned down, but the price levels are clearly wrong.

**Result:** Deleted `NCC` and `CPWR` from both `tickers` and `membership` (kept both tables consistent, since a `membership` row with no matching `tickers` data would create silent null-price rows in any later join). Re-ran the jump check at a stricter ±100% threshold to separate remaining noise from real problems — the only survivor was `UA` on `2021-05-05`, which is the already-known, already-accepted OHLC violation from the 2026-08-07 check (not a new issue). Re-running the ±100% check after the deletions returned an empty list.

**Why (design rationale):** A handful of corrupted tickers with wild but "in-range-looking" price swings are worse than obviously-missing data, because they'd silently distort any factor or backtest touching them (e.g. momentum or volatility factors would treat `NCC`'s weekly bounce as real signal). Given the project's ~384-ticker universe and the goal of being representative rather than exhaustive, decided against deeper root-cause forensics on two individually-minor small/micro-cap names — deleting them outright was judged the better time/rigor tradeoff, documented here as an explicit, honest exclusion rather than a silent one.

Still open: the `End_Date IS NULL` rename gaps (`JOYG`, `KORS`, `LUK`, `TSO`, `WLP`) in `membership` — carried forward rather than declared "done" prematurely.

### 2026-08-10 — Date-format bug in `tickers.Date` and closing the rename gaps

**Hypothesis:** Before writing a final Phase 1 data-layer summary, the dataset needs one more honest look — is anything else structurally wrong that the earlier checks (nulls, zero-volume, OHLC consistency, price jumps) wouldn't have caught? And can the still-open rename-gap tickers finally be closed out?

**What was tried:** Ran `MIN(Date)`/`MAX(Date)` on `tickers` as a sanity check before summarizing and got back `'00-01-03'` / `'99-12-31'` — not real dates. `SELECT DISTINCT LENGTH(Date)` showed every single row (all 581,612) stored as an 8-character `YY-MM-DD` string instead of the intended 10-character `YYYY-MM-DD` — a bug in the OHLCV insert step (likely a `strftime` format slip), separate from `membership.Start_Date`/`End_Date`, which were already correct 4-digit-year strings. Checked actual impact: only two tickers, `CCL` (data from 1998) and `DIS` (data from 1976), have any pre-2000 rows, so only those two could have had chronology scrambled by 2-digit lexical sort (`'00-...'` sorting before `'99-...'`) in the prior OHLC-consistency and price-jump `ORDER BY Date` checks.

Fixed with a single `UPDATE`: prefix each `Date` with `'20'` if the 2-digit year is ≤26, else `'19'` — safe because the dataset's true range (1976–2026, per `membership.Start_Date`) has no gap that would make the pivot ambiguous. Re-ran the OHLC-consistency and >20% price-jump checks scoped to just `CCL`/`DIS` post-fix: zero OHLC violations, 9 jumps all attributable to real market history (Black Monday 1987 for `DIS`; post-9/11 reopening and COVID crash/recovery for `CCL`) — confirms the earlier checks weren't hiding anything for these two.

Separately, closed the `JOYG`/`KORS`/`LUK`/`TSO`/`WLP` rename gaps flagged on 2026-08-07. First discovered these five have **zero rows** in `tickers` (the OHLCV pipeline's `yf.download` silently failed on all of them — old/retired ticker symbols yfinance no longer resolves), so unlike `CPWR` they weren't polluting data, just sitting there with `End_Date IS NULL` implying (wrongly) that they're still active constituents. Set `End_Date` to each company's real rename/acquisition date: `JOYG` 2017-04-28 (Komatsu acquisition), `KORS` 2018-12-03 (renamed Capri Holdings/`CPRI`), `LUK` 2018-03-01 (renamed Jefferies Financial Group/`JEF`), `TSO` 2017-08-01 (renamed Andeavor/`ANDV`), `WLP` 2014-12-03 (renamed Anthem/`ANTM`). Checked whether the successor tickers (`CPRI`, `JEF`, `ANDV`, `ANTM`) already exist in `membership` under their new symbols — they don't (only `MPC` exists, an unrelated pre-existing 2011 entry) — so those four successor intervals remain a known, undone gap in the reconstructed membership history, not silently papered over.

**Result:** `tickers.Date` is now uniformly `YYYY-MM-DD` across all 581,612 rows (`MIN`/`MAX` now read `1976-07-01` / `2026-08-06`, matching `DIS`'s and the latest download date). All five rename-gap tickers now have correct `End_Date` values in `membership`. `CCL`/`DIS` re-checks came back clean.

**Why (design rationale):** A silently-wrong date format is worse than a crash — every prior query that touched `tickers.Date` ran without error and mostly returned correct-looking results, because the bug only bites at a century boundary. Catching it now, before Phase 2 factor code starts doing date arithmetic and rolling windows across `tickers`, avoids baking a hard-to-detect off-by-century bug into every downstream calculation. For the rename gaps: correcting `End_Date` on the five old tickers closes the "silently still active" mischaracterization, but adding the four successor-ticker membership intervals would require researching real historical S&P 500 index-change dates for each — out of scope for this pass, so it's logged as an explicit, bounded limitation (consistent with how `NCC`/`CPWR` and the 77-84 failed-download tickers were handled) rather than either faking dates or quietly leaving the mischaracterization in place.

Phase 1 data layer is now considered complete, documented in `docs/data_layer.md`. Known, explicitly-accepted limitations carried into Phase 2: `NCC`/`CPWR` excluded entirely; ~84 tickers with no price data due to real M&A/bankruptcy/delisting; successor tickers for the five 2026-08-10 renames (`CPRI`, `JEF`, `ANDV`, `ANTM`) not yet added to `membership`; two uncorrected OHLC violations (`NCC`-era finding superseded by deletion; `UA` 2021-05-05 remains, single-row, immaterial).

### 2026-08-16 — Backfilling OHLCV after the membership fix, plus a pipe-character corruption bug

**Hypothesis:** A prior fix to `reconstruct_membership()` (backfilling tickers present in Wikipedia's *current* S&P 500 table but absent from the historical changes table — the source of the AAPL/MSFT gap) grew `membership` from 384 to 650 tickers. `tickers` (OHLCV) was never re-synced against the new membership list, so it needed checking and filling in.

**What was tried:** Compared `SELECT COUNT(DISTINCT Ticker)` between `membership` (650) and `tickers` (301) — 349 tickers short, not just the ~265 originally assumed. Rather than rerun the full `download_ohlcv()` (which unconditionally `DELETE`s and redownloads all 650, wasteful and slow), wrote a new `download_missing_ohlcv(cursor)` that queries only `membership` tickers absent from `tickers` (`WHERE Ticker NOT IN (SELECT Ticker FROM tickers)`) and reuses the existing fetch/insert loop, leaving `download_ohlcv()` untouched so `build_database()` still reproduces a full clean rebuild from scratch. Tested on a 3-ticker slice before running on all 351.

Full run surfaced a real bug: `ALLE` failed with `Incorrect number of bindings supplied` — the ticker value in `membership` was literally `'ALLE |'`, a duplicate of the clean `'ALLE'` row. Traced to the source: Wikipedia's historical-changes table has `'ALLE |'` / `'JCP |'` in the `Added Ticker` / `Removed Ticker` cells (rendering artifact from `pd.read_html`), not just for this one row. Fixed by stripping `" |"` from both columns right after load (`changes["Added Ticker"].str.strip(" |")`, same for `Removed Ticker`), then re-ran `reconstruct_membership()` — confirmed `ALLE` deduplicated cleanly.

Checking `Removed Ticker` for the same bug on `JCP` surfaced a separate, unrelated finding: `JCP` (JCPenney) has **zero** rows in the changes table under either column — it was already an S&P member before Wikipedia's changes-table tracking begins, so it was never recorded as "Added." Since it's also not in the *current* constituents table (removed in 2013), neither of `reconstruct_membership()`'s two recovery paths can catch it. It's simply invisible to the pipeline.

**Result:** `download_missing_ohlcv()` ran on 351 tickers: 264 succeeded, 87 failed — nearly all explainable the same way as the original 2026-08-06/07 failures (M&A/bankruptcy/delisting tickers yfinance no longer resolves, e.g. `ABK`, `JOYG`, `KORS`, `LUK`, `TSO`, `WLP`, `TWTR`, `SIVB`, `FRC`). The `ALLE |`/`JCP |` pipe-strip fix is applied in `build_database.py`. `tickers` now covers all resolvable tickers from the corrected 650-ticker `membership` table.

**Why (design rationale):** A scoped incremental backfill (`download_missing_ohlcv`) avoids re-downloading 301 tickers' worth of already-correct data just to add 349 new ones — same reproducibility guarantee for `build_database()` from scratch, much cheaper for the common case of "membership grew, prices didn't." The pipe-character bug is the same class of issue as the 2026-08-10 date-format bug: a source-data artifact that produced a *duplicate, silently-wrong* row rather than an obvious crash on first glance (it only crashed once something tried to `yf.download('ALLE |', ...)`), reinforcing that Wikipedia table scrapes need string-cleaning, not just structural parsing.

**Open issue, not fixed this session:** `JCP`-class gap — any ticker removed from the S&P 500 that was *already a member before Wikipedia's changes-table history begins* is currently invisible to `reconstruct_membership()` (no "Added" event to match, and not in the current constituents list to backfill from). Scope of how many other tickers this affects is unknown; would need either a different historical-membership source or manual research to close. Carried forward as an explicit limitation, same treatment as the prior session's successor-ticker gap.

### 2026-08-17 — 12-1 momentum score per ticker/rebalance-date (`momentum.ipynb`)

**Hypothesis:** With `active` giving every (ticker, rebalance-date) pair for actual S&P 500 constituents, and `tickers` now covering OHLCV for the corrected 650-ticker `membership` universe, the next piece (task #15) is a momentum score per row — using the standard academic definition (Jegadeesh-Titman 12-1 momentum: return from 12 months ago to 1 month ago, deliberately skipping the most recent month to avoid short-term reversal contamination) rather than a naive trailing-12-month return.

**What was tried:** Added `Target_1mo_ago` and `Target_12mo_ago` columns to `active` via `active['Date'] - pd.DateOffset(months=N)` (calendar-month arithmetic, not `timedelta`, to avoid drift from variable month lengths). Loaded `tickers` (Ticker, Date, Close) into a `prices` DataFrame, then used two chained `pd.merge_asof(..., by="Ticker", direction="backward")` calls to snap each target date to the nearest actual trading-day close, per ticker.

Hit two real `merge_asof` bugs along the way, both from the `on`-column sort requirement:
1. `ValueError: left keys must be sorted` after re-running the `active`-build cell out of notebook order, which silently wiped a prior `sort_values` that hadn't been re-applied — a Jupyter execution-order trap, fixed by re-running cells in dependency order (later confirmed reproducible from a clean **Restart & Run All**, which ruled out stale state and pointed at the sort logic itself).
2. The real bug underneath that: sorting by `['Ticker', 'Date']` (grouping key first) is *wrong* for `merge_asof`, even with `by=` set — the `on` column must be monotonic **globally** across the whole DataFrame, not just within each ticker's group; sorting by ticker first resets the date ordering at every group boundary. Fixed by sorting `[date_col, 'Ticker']` (date primary) in all three spots: `prices`, `active` before the 1-month merge, and the intermediate frame before the 12-month merge.

Separately, both merges introduced a column-name collision on `Date` (both `active` and `prices` have a `Date` column) that pandas silently resolved via `_x`/`_y` suffixing; the first merge's `Close` was explicitly renamed (`Close_1mo_ago`) but the `Date_x`/`Date_y`/`Date` mess was left unresolved until a `.head()` sanity check showed a `Date` column that was actually the second merge's matched-lookup date, not the row's real rebalance date — caught before it could propagate into the momentum calc. Cleaned up with an explicit `drop(columns=[...])` + `rename(columns={'Date_x': 'Date'})`.

**Result:** `trading_target_dates` now holds one row per (ticker, rebalance-date) with `Close_1mo_ago`, `Close_12mo_ago`, and `Momentum = Close_1mo_ago / Close_12mo_ago - 1` (601 rows sampled/spot-checked for `CAT`: momentum ~17-38% through late 1976, ~118-145% through 2025-2026, both directionally consistent with CAT's actual price history). NaNs appear as expected for ticker/date combinations before that ticker's earliest available price data (e.g. `ABT`, `BAX`, `COP` in mid-1976) — not a bug, just no 12-month lookback data existing yet that early.

**Why (design rationale):** `merge_asof`'s sort requirement is a common, non-obvious gotcha: the intuitive fix (sort by the grouping key, then the date) is exactly backwards — the library needs a globally monotonic `on` column regardless of `by`, and quietly errors rather than silently misbehaving, which is the safer failure mode but still cost real debugging time. Column-suffix collisions from repeated merges on same-named columns (`Date`, `Close`) are the same class of "silently confusing, not silently wrong" issue as the `ALLE |` pipe-corruption bug from 2026-08-16 — worth continuing to sanity-check merge output columns explicitly (`.columns`, `.head()`) rather than assuming a merge did what was intended.

### 2026-12-23 — Quarantine layer for bad prices, and three reused tickers

**Hypothesis:** The August checks (nulls, zero volume, OHLC consistency, price jumps) cannot catch a price series that looks normal but belongs to the wrong company. Checking when prices start against when the ticker joined the index should.

**What was tried:** Scanned all 569 tickers (AI-assisted, read-only) for jumps, spike-and-reverse days, zero volume, and prices starting long after the index join date. The first plan was to delete eight tickers and flatten one DHR return. William changed it before anything was written: quarantine instead of delete, keep all membership records, verify identities from outside sources, investigate CVG first, and no return changes without independent evidence.

**Result:** `clean_data.py` adds two tables and one view and leaves `tickers` and `membership` unchanged. New code should read `prices_clean`.
- Reused tickers, verified externally: `FB` (a ProShares ETF), `PCLN` (a Pictet ETF), `ACT` (Enact Holdings). `META` and `BKNG` already hold the correct histories.
- `CVG`: 50 missing days and 868 zero-volume days, because the series is not Convergys. It closes 2000 at $2.63; the company's 10-K says $45.31. Which security it is remains unknown.
- `CBE`: investigating saved this one. 253 of 259 rows are plausible, so only 6 stray days near $0.08 are excluded.
- `MEE`: two price levels mixed together with almost no volume. All rows excluded.
- `NCC`, `CPWR`: the August deletion is not reflected in this database. The rows are present again, cause not confirmed.
- `DHR`: the vendor over-adjusted for the 2016 Fortive spin-off, creating a fake +61% day. Issuer prices give +1.56%, so earlier prices are rescaled by 1.5636. Other days' returns are unchanged.
- `BUD`: prices are the AB InBev ADR, not the former S&P member. Marked `review`, not excluded, pending a decision.
- One-day moves over 100% fell from 341 to 2 (`HIG` 2008-12-05, `WMB` 2002-07-29). Both look like real crisis-era moves; not independently verified.

Full before-and-after numbers: `docs/data_audit.md`.

**Why (design rationale):** Quarantining keeps every decision reversible and visible. A rule that would have deleted CBE outright would also have thrown away one of the few former members with usable prices.

**Correction to earlier entries:** This dataset is NOT survivorship-bias-free, despite the README and Phase 1 notes. `reconstruct_membership()` skips removals with no matching "Added" event. 225 of those tickers appear nowhere in `membership`, including `LEH`, `FNM`, `FRE` and `EK`. In July 2008, 266 members are found instead of about 500, and 248 of them are still open-ended. Cleaning prices does not fix this.

**Pre-registered hypothesis (William, before any backtest):** Universe construction will substantially affect momentum performance, because former constituents are severely underrepresented. The direction of the effect on Sharpe is uncertain.

**Next:** Investigate the missing former constituents as a separate step.

### 2026-12-24 — `BUD` moved from review to excluded

**Decision (William):** Exclude the `BUD` prices, after asking whether the company qualified as an S&P 500 member during the dates we have prices for.

**Why:** It did not. The member was Anheuser-Busch, acquired by InBev on 2008-11-18. Our prices start 2009-07-01 and belong to AB InBev, a Belgian company outside the index. The two periods never overlap, so keeping the prices would let a backtest buy a stock that was not in the index.

**What changed:** `BUD` status in `clean_data.py` is now `excluded` (4,301 rows). Raw prices and the membership record are kept.

**Known issue, not fixed:** `membership` still shows `BUD` as active since 1976 with no end date. Its removal was never captured, so other open-ended records may be wrong in the same way. This belongs to the missing-constituents step.

### 2026-12-24 — Step 2 begins: choosing a second membership source

**Question:** For every ticker and date, was the company really in the index? Wikipedia's change table cannot answer this alone.

**Two error types to measure separately:** (1) companies missing from `membership` (225 known, e.g. `LEH`); (2) companies recorded as never leaving (e.g. `BUD`).

**Candidate for comparison:** `github.com/fja05680/sp500`, a point-in-time list from 1996. The maintainer says Wikipedia's list is incomplete, that some symbols may be missing in the first ~5 years, and suggests starting in 2001. It has no prices and treats a ticker change as a removal plus an addition, so renames must not be counted as errors.

**Decision:** Compare only. `membership` is not changed in this step. No data has been downloaded yet.

### 2026-12-24 — Step 2 result: 81% of companies that left the index are missing

**What was tried:** `compare_membership.py` compares `membership` month by month (1996-01 to 2026-07) with fja05680/sp500, pinned to commit `6dbde3d`. Name changes are linked, so `FB` and `META` count as one company. Approved by William as compare-only: `membership` was not changed.

**Correction to the previous entry:** The source was rewritten in December 2026. It now uses each day's real tickers, records renames, and is described as reliable from 1996, so the earlier "start in 2001" caution came from an outdated page.

**Result:**
- 749 companies left the index since 1996. We have no record of 608 (81%).
- 491 are still in the index. We have no record of 2 (0.4%).
- Coverage with usable prices: 34% in July 2000, 49% in 2008, 69% in 2015, 99% in 2026.

**Interpretation:** The gap is not random. Whether a company is in our data depends almost entirely on whether it survived, which is the definition of survivorship bias. The earlier count of 225 only covered tickers in Wikipedia's change table and understated the problem.

**The "never removed" error is small:** The clear cases are `BUD`, `CCR`, `ACT` and `COG`. Most other mismatches are mergers where the reference starts a new company and we keep one (e.g. `LIN` for Praxair), or date differences of under a month.

**Limits:** The reference is a careful free source, not an S&P record. Mergers and 7 unlinked ticker changes mean 608 is approximate. It has no prices, so this shows who is missing, not how those stocks performed.

**Consequence for the experiment:** Even our full historical universe is heavily survivor-tilted, so comparing it with today's members measures only part of the bias. Results from early years deserve the least trust.

**Possible full fix (later):** CRSP through Columbia's WRDS subscription has historical members and delisted stock data. Undergraduate access is through library workstations or a faculty-sponsored research assistant account.

### 2026-12-24 — Step 2b: looking for the missing companies in free data

**Decision (William):** Try to recover missing prices first, check them for bad data, then move on to the backtest.

**What was built:** `recover_missing.py` tries Yahoo for every missing company and saves to a separate file (`data/interim/recovered.db`). `stocks.db` is not changed.

**Rules for accepting a company:** Yahoo's name matches, prices cover at least 90% of its time in the index, and no impossible prices. Suspect prices are kept but not accepted.

**Why the name check matters:** Matching on dates alone gave two "finds" already in our database, and both were wrong. Chrysler matched `C` (now Citigroup) and Washington Mutual matched `WM` (now Waste Management).

**Risk to remember:** 220 of the 610 missing companies were removed for size and many still trade, so Yahoo may have them. About 350 were acquired or went bankrupt, and Yahoo usually drops those. Recovery could make the data larger while leaving it survivor-biased.

### 2026-12-24 — Step 3: backtest rules, written before seeing any result

**Question:** How much does a momentum strategy's performance depend on the assumptions behind the backtest?

**Base case:** Signal is the return from 12 months ago to 1 month ago. At each month end, rank index members, buy the top 10% and short the bottom 10% in equal weights, hold one month. Cost is 0.10% of every dollar traded.

**Change one at a time:** cost 0% / 0.30%; today's members applied to all past dates; 20% / 30% held; lookback 6 / 9 months; each half of the period.

**Period:** 2000-2015 only. 2016-2026 is locked: the code refuses to run it without an explicit unlock, to be used once at the end.

**Main measure:** Change in Sharpe ratio of the long-short portfolio against the base case, with a 95% range from a paired 12-month block bootstrap. A range that includes zero means the change cannot be told apart from luck.

**Hypothesis (William, 2026-12-23):** The choice of companies will matter substantially; the direction is uncertain.

**Known limits:** No borrowing fees for shorts, trades at the same month-end close used for the signal, and early years have many missing companies.

### 2026-12-24 — Problem found: no prices from before a company joined

**What:** `build_database.py` downloads prices only from the day each company joined the index. 340 of today's 500 members have no prices before 1999 for this reason.

**Why it matters:** Momentum needs the previous 12 months, so new members were skipped for their first year. The "today's members" test is also invalid, because a naive backtest would use those companies' whole past.

**Fix:** `fetch_history.py` downloads 1998 onward into the separate file. A series is accepted only if its daily returns match ours on shared days and it passes the bad-price checks. `stocks.db` is not changed.

### 2026-12-24 — Step 3 first run (preliminary, original data only)

**Result:** Base-case Sharpe is -0.20 (95% range -0.67 to 0.39). Average IC is 0.005 (t = 0.35). No evidence that momentum worked in this data in 2000-2015.

**Checked before believing it:** Six tests in `test_backtest.py` pass, including one that changes future prices and confirms past results do not move. The worst month, April 2009 (-52.0% before costs), was rebuilt separately from daily prices and matched exactly. Daniel and Moskowitz, "Momentum Crashes", document the same March-May 2009 crash in full US data.

**Sensitivity:** Costs have a clear but small effect (+0.05 with none, -0.10 at 0.30%). Lookback has larger point estimates, but the ranges include zero. The "today's members" row is not valid until the history is downloaded.

**Possible bias, not proven:** Missing companies include losers that failed. A short position would have profited from them, so their absence may make long-short momentum look worse, not better.

**Next:** Run both downloads, then rerun the same experiment with the same rules. The settings will not be changed to get a better number.

### 2026-12-24 — Yahoo trial, and Tiingo chosen as second price source

**Yahoo trial (15 companies):** 0 found. Yahoo answered normally but no longer holds these companies.

**Tiingo's public ticker list, checked for all 610:** dates fit for 212 (35%), partly fit for 24, and do not fit for 374. Some of the 212 are reused tickers (Chrysler `C`, Washington Mutual `WM`), so about 200 is the realistic ceiling.

**Still uneven:** dates fit for 55% of companies removed for size but 23% of acquired ones. Lehman, Enron and WorldCom are absent. The remaining gap still depends on what happened to the company.

**Decision:** Yahoo first, then `recover_tiingo.py` only for what Yahoo missed, because Tiingo's free plan allows 50 requests an hour. Same coverage and bad-price checks. The name must match, or prices must stop within 15 days of the index exit.

**Bug fixed:** Two companies could share an ID when they used the same ticker and start date (Sears and Sprint, both `S` from 1996). IDs now include the exit date.

### 2026-12-24 — Data sourcing strategy

**Why:** William stopped adding providers one at a time and asked for a fixed strategy, comparing Yahoo, Tiingo and EODHD on delisted coverage, reputation, price adjustment and reproducibility.

**Approved by William:**
- A fixed provider order, one provider per security, and never joining two providers' prices into one history.
- Compare daily returns where providers overlap.
- Record the source of every price history: provider, ticker, download date, coverage and file fingerprint.
- Run the free EODHD coverage check, choose the final order, then stop looking for providers. Freeze the data by 2026-12-25.

**Changed by William:**
- No fixed pass mark yet. The proposed 70% match rate and "two of Lehman, Enron, WorldCom" were not adopted. The decision will use coverage by year, reason for removal, and actual availability of prices.
- The return-comparison limits (250 shared days, at most 1% of days differing by more than 1 percentage point) are preliminary screening rules. Passing them does not prove data quality.
- Assumed delisting losses belong only in separate sensitivity experiments. They are never written into price histories as if observed.

**Proposed order, not final:** EODHD, Tiingo, Yahoo. The argument for one main provider is that survivors and failed companies should come from the same source, so provider differences do not look like survivorship effects.

### 2026-12-24 — EODHD coverage check built (`check_eodhd.py`), not yet run

**Free step:** Matches names in EODHD's ticker lists to the 483 missing companies that were members in 2000-2015.

**Limit:** The lists contain no dates, so a name match does not prove that prices exist. EODHD says companies delisted before 2018 should be confirmed individually. Measuring real availability needs the paid plan (`--history`).

**The reference's reasons hide failures:** Enron, WorldCom and Kmart are labelled "market cap", not "bankruptcy". The report adds a hand-made group of 15 companies that failed or were taken over by the government near their exit. It is descriptive only.

### 2026-12-24 — FINAL data sources: Yahoo first, Tiingo second

**Decision (William):** No paid data. The project should be something anyone can rebuild for free. This removes EODHD. No further providers will be added, and the dataset is frozen by 2026-12-25.

**Order:** 1. Yahoo. 2. Tiingo, only for companies Yahoo does not have. One provider per security, never joined.

**Cost of this choice:** Tiingo's dates fit about 200 of the 610 missing companies, so most stay missing, including Lehman, Enron and WorldCom. Survivors will mostly come from Yahoo and recovered delisted companies mostly from Tiingo, so a provider difference could look like a survivorship effect.

**How that risk is checked:** `validate_sources.py` compares daily returns for 30 randomly chosen companies that both providers have, plus `DHR`, `HIG` and `WMB`. The limits are screening rules only. It cannot test companies that only Tiingo has, which stay labelled as single source.

**Source tracking:** Each added history gets a row in the `provenance` table: provider, ticker, download time, date range, row count and fingerprint.

**`check_eodhd.py`:** Never run. Kept only as a record of what was considered.

### 2026-12-24 — Yahoo pass finished, matches reviewed by hand

**Result:** 71 of 610 missing companies accepted: 61 removed for size, 6 acquired, 4 other.

**Wrong matches found among the accepted:** The buyer sometimes keeps the bought company's name and ticker, so the name check passed. `TT` is today's Trane Technologies (formerly Ingersoll Rand), not the old Trane. The same problem applies or may apply to `ITT` (1996-98), `TRV`, `USB`, `WEN` and `DD`.

**New rule:** If a company was acquired or replaced but its price still moves more than 20 days after it left the index, it is marked suspect. The prices are kept in the file but not used. Exception: Goodyear, which the reference labels "acquired" although it is still listed as itself.

**Right companies wrongly rejected:** 33 name mismatches were read one by one. Six are the same company under a new name (`CNX`, `NOV`, `OI`, `PCG`, `TEL`, `XRAY`) and are listed with reasons in `identity.py`. The other 27 stay rejected, for example Chrysler against Citigroup.

**Decided before rerunning the backtest,** so these choices were not influenced by its results.

### 2026-12-24 — DATASET FROZEN (before running the backtest on it)

**Recovered:** 148 of 610 missing companies accepted after the Tiingo pass, 147 after the final check. Usable coverage of real members rose from 34% to 50% in 2000, 49% to 70% in 2008, and 69% to 86% in 2015.

**Still uneven:** 43% of companies removed for size were recovered, but only 13% of acquired ones. Lehman, Enron and WorldCom are still missing.

**Provider check:** Yahoo and Tiingo pass the screening on 33 of 33 companies. This does not test companies only Tiingo has.

**Final bad-price check:** Every one-day move above +60% or below -37% in 1998-12 to 2015-12 was read.
- `KSU` rose 99.7% on its last day in the index. This looks like a missed split. The earlier limit only caught gains over 100%, so the check now looks for moves that match split ratios.
- `JCI` before 2007-07-02 is Tyco's history, and the 53% drop is Tyco splitting into three companies. The longer download is not used, so `JCI` keeps our original prices.
- `AES`, `HIG` and `WMB` also match split ratios, but both providers show the same moves, so they are kept.
- Large 2008-2009 moves in banks and insurers (such as `GNW` and `LNC`) were left alone. No price was edited.

**Rule from here:** The data does not change because of a backtest result. Fingerprints are in `docs/data_freeze.md`.

### 2026-12-24 — Step 3 result on the frozen data

**Base case:** Sharpe -0.13 (95% range -0.62 to 0.45), 2000-2015. No evidence that this momentum strategy worked. The worst month was April 2009 (-57%).

**Which assumption mattered most:** None of the changes moved the long-short Sharpe by more than 0.10. Costs are the only effect that is clear of luck, and it is small. All of the others have ranges that include zero.

**Hypothesis (company choice will matter substantially): not supported for the long-short Sharpe.** Using today's members changed it by +0.02 (range -0.16 to +0.22).

**Follow-up, looked at after seeing that result, so it is exploratory:** Using today's members raised the average return of all stocks in the test from about 11.3% to 16.4% a year. It raised the winners we buy and the losers we short by similar amounts, so the effect mostly cancels in a long-short portfolio. A long-only investor would have been fooled; the long-short test hides the bias.

**Limits:** Coverage is 50% in 2000 and 86% in 2015, so the "historical members" version is still survivor-tilted and the true gap may be larger. Lehman, Enron and WorldCom are missing. No borrowing fees.

**Not done:** 2016-2026 is still locked. Settings were not changed after seeing results.

### 2026-12-25 — Interactive page

**Why (William):** The terminal output was hard to follow and he wanted something interactive.

**What was built:** `export_demo.py` runs 48 combinations of the existing settings on the frozen data for a private web page. The page shows each month's trades, lets you change the rules, and compares real past members with today's. It holds summary results and top stocks, not price histories.

**Care taken:** The page counts how many versions the viewer tries and warns that more tries make lucky results easier. The official result is still the base case fixed in advance. 2016-2026 stays locked.

### 2026-12-25 — CORRECTION: "survivorship bias" was mostly the wrong name

**What was wrong:** The 2026-12-24 entry blamed survivorship bias for the gap between real past members (11.3% a year) and today's members (16.4%). That gap mixes two mistakes. Found in a review William asked for before the presentation.

**How it was separated:** `bias_split.py` adds a middle case, real past members without the companies that later left.

| Average yearly points | All stocks | Winners bought | Losers shorted |
|---|---|---|---|
| Survivorship: later leavers dropped | +1.1 (0.2 to 2.2) | +1.6 (-0.5 to 3.6) | +4.7 (1.2 to 8.0) |
| Look-ahead: companies added before they joined | +4.0 (3.0 to 5.1) | +8.8 (5.3 to 12.6) | +4.9 (0.8 to 8.9) |

**Corrected conclusion:** Most of the gap is look-ahead, because today's list includes companies years before they were successful enough to join. The survivorship part is probably understated, since most departed companies are still missing. In the long-short portfolio the two push in opposite directions (Sharpe -0.13, then -0.24, then -0.11), and neither step is clearly different from zero. Exploratory.

**Other findings from the review:**
- April 2009 confirmed by a separate rebuild on the frozen data: 37 bought +0.1%, 37 shorted +56.9%, so -56.8% before costs and -56.9% after. Without that month the Sharpe is -0.03. Without March-May 2009 it is +0.07.
- The Sharpe range is similar for block lengths of 1 to 24 months. Average return is -4.4% a year, Newey-West t = -0.5. The result is inconclusive. It does not show that momentum fails.
- "Clear of luck" was the wrong label for costs, which lower returns by construction. Eight comparisons were made with no multiple-testing correction.
- The first preliminary result (-0.20) was seen before the data recovery decisions. The rules were fixed before it, but the data work was not fully blind.
- Using the excluded `GGP`, `NAV` and `PBG` prices leaves the Sharpe at -0.13. Three positions had no exit price and were given 0%.

**What changed:** Survivorship-free claims removed from `README.md`, `docs/data_layer.md`, `docs/project_overview.md` and `build_database.py`. The README now states AI assistance. The sensitivity table and interactive page were relabelled. No price or result changed.

### 2026-12-25 — Presentation prepared

Six main slides and seven backup slides for the Zheng interview (2026-12-28), using only numbers from the frozen results. The talk presents the Sharpe result as inconclusive, labels the bias split as exploratory, says that most companies that left are still missing, and states that AI wrote most of the code.

### 2026-12-25 — Second review: gaps closed before the presentation

William asked for any remaining problems to be fixed.

**Claims that could not be reproduced:** The block-length check, the t-test and the "without April 2009" numbers came from one-off checks outside the repository. `robustness.py` now produces all of them, plus a second, separate implementation of the base case that matches to 1e-16.

**New stress tests (added after the main result; none replaces the base case):**

| Check | Sharpe |
|---|---|
| Base case | -0.13 |
| Trade one day after the signal | -0.20 |
| Borrowing fee of 1% / 3% a year on shorts | -0.16 / -0.22 |
| Best case for 15 missing failures: shorted every one, each fell to zero | -0.04 |

Even the most generous assumption about the missing failures does not make the result positive. The assumed losses are used only in that test and never written into price histories.

**Multiple comparisons:** The eight bias ranges were widened to 99.4% (Bonferroni). Only look-ahead for all stocks (+2.7 to +5.6) and for winners (+4.0 to +14.4) still excludes zero. The survivorship effects do not. They should be described as suggestive.

**Mistake caught while writing the test:** The first version of the one-day-later check used a January 2016 price for the last trade. That is inside the locked period. It now stops at December 2015. The rounded result did not change.

**Wording:** The membership reference is "separate", not "independent", because it is also checked against Wikipedia. The 33 of 33 provider result covers tested companies, not all shared ones.

**Housekeeping:** Run instructions added to the README, missing packages added to `requirements.txt`, the August data notes marked as out of date, and two tests added so the published result cannot drift.

### 2026-12-25 — Slides restyled and reworded

New visual style, and a new backup slide for the stress tests (now six main and eight backup slides). Wording on the slides now matches the second review: "separate" index history, survivorship as suggestive only, and "33 of 33 tested companies". No price or result changed.

### 2026-12-25 — AI statement moved to a backup slide

William decided the talk should focus on the research question, design decisions, evaluation and findings. The AI statement was removed from the last main slide. AI-assisted programming is mentioned once when the project is introduced, and the full breakdown stays as a backup slide. The README statement is unchanged. No price or result changed.
