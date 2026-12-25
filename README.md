# US Equity Factor Research Project

An independently-built quantitative research pipeline that constructs original equity factors for the US stock market, tests whether they predict returns, combines them into a composite signal, and validates that signal out-of-sample.

**Core research question:** Do a small set of original, economically-motivated factors (momentum, value, volatility) show real, out-of-sample predictive power on US equity returns — and does combining them produce a stronger signal than any one alone?

This project mirrors the core research loop (build factor → check IC → combine → verify) end-to-end in plain Python/pandas, without relying on a platform's built-in backtesting engine.

## Plan

**Phase 1 — Data Infrastructure**
Clean OHLCV data pipeline for a US equity universe (starting with S&P 500), stored in SQLite. Uses *historical* index constituents (not just today's list) to reduce survivorship bias.

**Phase 2 — First Factor & Backtest Mechanics**
Momentum factor. Self-implemented backtest loop: rank stocks → decile buckets → forward returns → IC/Sharpe.

**Phase 3 — Multi-Factor Composite**
Add value (book-to-price) and volatility factors. Combine into a composite score. Realistic transaction costs and slippage from this point forward. A reserved, untouched time period becomes the out-of-sample test set.

**Phase 4 — Risk Layer**
Position sizing, drawdown limits, and beta-neutralization of the signal (self-implemented).

**Phase 5 — Out-of-Sample Validation**
Run the finished strategy on the reserved period. Report the result honestly, whatever it is.

**Phase 6 — Optional Stretch: ML Layer**
Regression / gradient-boosted model combining the factors, using time-ordered cross-validation (never shuffled folds).

## How to run it

Python 3.11 or newer. All data sources are free. Databases are not in this repository, so step 1 downloads them.

```
pip install -r requirements.txt
python3 main.py                  # 1. S&P 500 membership and Yahoo prices (long)
python3 clean_data.py            # 2. quarantine bad data, write docs/data_audit.md
python3 compare_membership.py    # 3. measure who is missing
python3 recover_missing.py       # 4. look for missing companies on Yahoo
python3 fetch_history.py         # 5. prices from before each company joined
python3 recover_tiingo.py        # 6. second source, needs a free TIINGO_API_KEY (hours)
python3 validate_sources.py      # 7. do the two sources agree?
python3 freeze_data.py           # 8. final checks and fingerprints
python3 test_backtest.py         # engine tests
python3 sensitivity.py           # main experiment
python3 bias_split.py            # survivorship against look-ahead
python3 robustness.py            # stress tests
```

Yahoo and Tiingo revise old prices, so a fresh download will not match `docs/data_freeze.md` exactly.

## Principles

- No frictionless backtests — transaction costs and slippage are modeled from Phase 3 onward
- Survivorship bias is measured, not solved: price coverage of real index members runs from 50% in 2000 to 86% in 2015, and most companies that left the index since 1996 are still missing (see [`docs/data_freeze.md`](docs/data_freeze.md)).
- A genuine out-of-sample test set, reserved from the start and never tuned on
- Honest reporting of results, strong or weak
- A running research log (`docs/research_log.md`) documenting hypotheses, what worked, what didn't, and why each design decision was made

## Status

Phases 1 and 2 are complete: the data layer was audited and frozen, and a momentum backtest was run on 2000-2015. The result is inconclusive (Sharpe -0.13, 95% range -0.62 to 0.45). See [`docs/sensitivity.md`](docs/sensitivity.md), [`docs/bias_split.md`](docs/bias_split.md) and the [research log](docs/research_log.md). 2016-2026 is still locked.

Most of the code was written with AI assistance (Claude). Design decisions and their reasons are in the research log.
