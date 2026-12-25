# Final dataset

Frozen 2026-12-25T03:51+00:00 by `freeze_data.py`.

## Fingerprints (SHA-256)

- `stocks.db`: `d7321fa03efcdc775a7e4647e2af68af1c74875f68041c5d294b00d0f1e93e0e`
- `data/interim/recovered.db`: `b357c087ccb8b884fa72eab1360f1f5cfaafafb0d7d2ea75aa73a5e4b6c6c2df`

## Share of real index members with usable prices (31 July)

| Year | Members | Before recovery | After recovery |
|---|---|---|---|
| 2000 | 500 | 172 (34%) | 248 (50%) |
| 2001 | 500 | 181 (36%) | 264 (53%) |
| 2002 | 500 | 194 (39%) | 278 (56%) |
| 2003 | 500 | 202 (40%) | 288 (58%) |
| 2004 | 500 | 207 (41%) | 293 (59%) |
| 2005 | 500 | 212 (42%) | 299 (60%) |
| 2006 | 500 | 222 (44%) | 316 (63%) |
| 2007 | 500 | 232 (46%) | 335 (67%) |
| 2008 | 500 | 246 (49%) | 352 (70%) |
| 2009 | 500 | 267 (53%) | 376 (75%) |
| 2010 | 500 | 278 (56%) | 385 (77%) |
| 2011 | 500 | 288 (58%) | 393 (79%) |
| 2012 | 500 | 303 (61%) | 406 (81%) |
| 2013 | 500 | 316 (63%) | 417 (83%) |
| 2014 | 501 | 330 (66%) | 425 (85%) |
| 2015 | 502 | 346 (69%) | 430 (86%) |

## Missing companies

- no data: 438
- accepted: 147
- different company: 27
- suspect: 12
- partial prices: 1

## Prices kept in the file but not used

- `AGN|1996-01-02|2015-03-23`: suspect: still trading after it was acquired, may be the buyer's prices
- `AMCR`: suspect: price frozen for 20 days up to 2012-07-06
- `DD|1996-01-02|2017-09-01`: suspect: still trading after it was acquired, may be the buyer's prices
- `FERG`: suspect: price frozen for 20 days up to 2010-06-17
- `GGP|2007-07-02|2008-11-13`: suspect: one-day gain of 144% on 2008-11-24
- `GME`: suspect: one-day gain of 135% on 2021-01-27
- `ITT|1996-01-02|1998-02-23`: suspect: still trading after it was acquired, may be the buyer's prices
- `JCI`: suspect: history before 2007-07-02 is Tyco's; the 53% drop that day is Tyco splitting into three companies, not a loss
- `KSU|1999-04-05|2000-07-13`: suspect: +99.7% on 2000-07-13 looks like a missed split
- `NAV|1996-01-02|2006-12-20`: suspect: price frozen for 20 days up to 1996-12-30
- `NKTR`: suspect: one-day gain of 156% on 2025-06-24
- `PBG|2001-05-14|2010-03-01`: suspect: one-day gain of 102% on 2001-12-04
- `SW`: suspect: price frozen for 20 days up to 2008-07-16
- `TRV|1996-01-02|1998-10-08`: suspect: still trading after it was acquired, may be the buyer's prices
- `TT|2002-05-13|2008-06-06`: suspect: still trading after it was acquired, may be the buyer's prices
- `TWX|1996-01-02|2001-01-12`: suspect: still trading after it was acquired, may be the buyer's prices
- `USB|1996-01-02|2001-02-26`: suspect: still trading after it was acquired, may be the buyer's prices
- `WEN|1996-01-02|2008-09-30`: suspect: still trading after it was acquired, may be the buyer's prices
