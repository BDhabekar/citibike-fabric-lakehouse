# EP03 · Silver transformations (PySpark)

**Goal.** Typed, flattened, deduplicated and conformed silver tables, with data-quality results recorded and bad rows quarantined, never silently dropped.
**Done when.** All silver tables in `docs/data-contracts.md` §3 (except `station_status_hourly`, built in EP04) exist, pass their checks, and their shared functions have unit tests.

## FT10 · Data-quality framework

### US013 · Checks as data, results recorded
As an operator, I want every silver load to record which checks ran and how many rows failed, so that quality is visible over time and a bad load stops the pipeline.
- One rule runner, used by every silver notebook, producing the `dq` list of the exit contract.

#### T032 · DQ runner and quarantine writer in `nb_lib_common`
- **Story:** US013
- **ADO:** #59
- **Owner:** Claude builds
- **Estimate:** 60 min
- **Sprint:** 4
- **Depends on:** T029
- **DP-700:** 2.2, 3.2
- **Status:** done
- **Read first:** docs/conventions.md §6, docs/data-contracts.md §3 (quarantine)
**Do**
1. A rule is a dict: `name`, `severity` (`error`/`warn`), `condition` (a Spark SQL expression that is true for a *good* row), `threshold_pct`.
2. `apply_rules(df, rules)` → `(good_df, bad_df, results)`: `bad_df` carries `dq_rule` and `dq_reason` for the first error rule a row fails; warn rules only count. `results` is the list for the exit payload.
3. `write_quarantine(bad_df, table, run_id)` appends to `quarantine_<table>` in `lh_silver`.
4. `raise_if_failed(results)` raises with a readable message when any error rule exceeds its threshold.
**Acceptance**
- [x] The three functions exist; `apply_rules` never reads storage (testable in CI).
- [x] A scratch run on 10 made-up rows routes the 2 bad rows to quarantine with the right reasons.
**Result:** nb_lib_common has apply_rules, quarantine_frame, write_quarantine, raise_if_failed and DataQualityError (Fabric commit 5db8b59, byte-identical to the tested file); 44 tests in tests/test_lib_dq.py. Scratch run in dev on 10 made-up hours: 8 good, 2 quarantined to lh_silver quarantine_t032_scratch (temperature_in_range 61.0, precipitation_not_negative -0.2, reasons as written), all columns strings plus _quarantined_ts; thresholds at 5% raised DataQualityError naming both rules. Arriving _run_id kept as _source_run_id.

#### T033 · Tests for the DQ runner
- **Story:** US013
- **ADO:** #60
- **Owner:** Claude builds
- **Estimate:** 30 min
- **Sprint:** 4
- **Depends on:** T032
- **DP-700:** 3.2
- **Status:** done
- **Read first:** docs/conventions.md §4
**Do**
1. `tests/test_lib_dq.py` (T032 had already written the runner's tests there, so T033 adds its cases to the same file): good rows pass; one error rule; two error rules (first one wins in `dq_rule`); warn rule counted not quarantined; threshold exceeded raises; nulls in the checked column count as failures.
**Acceptance**
- [x] All tests pass locally.
**Result:** 6 new test cases in tests/test_lib_dq.py (50 there, 222 in all, pass on pyspark 4.1.1 / Python 3.13 / Java 21): clean frame end to end, one error rule alone, first error rule wins in both list orders, threshold edge through raise_if_failed; warn-counted, threshold-raises and null-fails were already covered by T032's tests. Two deliberate breaks of the runner were caught (3 and 5 failures). Card named tests/test_dq.py; the file is test_lib_dq.py.

## FT11 · Weather silver

### US014 · One row per hour of weather
As an analyst, I want one weather row per UTC hour, preferring measured archive values over forecasts, so that joins with trips are exact and recent days improve automatically.
- `weather_hourly` matches the contract and the upsert rule in ADR-018.

#### T034 · Flatten Open-Meteo's parallel arrays
- **Story:** US014
- **ADO:** #63
- **Owner:** Claude builds
- **Estimate:** 60 min
- **Sprint:** 4
- **Depends on:** T032
- **DP-700:** 2.2
- **Status:** done
- **Read first:** docs/sources.md §1, docs/data-contracts.md §3 (weather_hourly)
**Do**
1. In `nb_lib_common`: `explode_open_meteo_hourly(df_payload)` takes rows with a `payload` string, parses it with an explicit schema (`hourly` as a struct of arrays), `arrays_zip`s the arrays, `explode`s, and returns one row per hour with the contract's column names (UTC `hour_utc` from `time`, which is GMT).
2. Claude adds `tests/test_weather_explode.py` with a 3-hour payload, including a `null` value and a missing variable.
**Acceptance**
- [x] The function returns 3 rows for the test payload, columns named as in the contract.
- [x] The test passes.
**Result:** explode_open_meteo_hourly(df_payload) in nb_lib_common (explicit schema, arrays cut to the length of time then arrays_zip + explode, missing variable = null column, hour_utc = time as UTC minus utc_offset_seconds, hour_local New York, other input columns carried); 3 rows with the contract columns from the test payload; tests/test_weather_explode.py 14 tests, 236 in all, pass; three deliberate breaks caught. Not yet in the dev workspace: T035 sends nb_lib_common to Fabric with the notebook that uses it.

#### T035 · `nb_silver_weather_hourly` with source-priority upsert
- **Story:** US014
- **ADO:** #64
- **Owner:** Claude builds
- **Estimate:** 75 min
- **Sprint:** 4
- **Depends on:** T034
- **DP-700:** 2.1, 2.2
- **Status:** done
- **Read first:** docs/decisions.md ADR-018, docs/data-contracts.md §3 (weather_hourly)
**Do**
1. Read `bronze_weather` rows newer than the silver table's last `_source_file` set (Claude explains the choice: anti-join on `_source_file` against a small processed list, or a `_ingest_ts` watermark).
2. Explode; set `data_kind`, `source_priority`, `generated_at_utc`; drop archive rows whose measured values are all null; deduplicate within the batch (best priority, then newest).
3. `apply_rules` (hour unique, temperature range, precipitation ≥ 0); quarantine bad rows.
4. `MERGE` into `weather_hourly` with the ADR-018 conditions.
5. Exit payload with counts and `dq`.
6. Run, then run again (no change). In version 1.0 only archive rows exist, so the forecast side of the priority rule is proved by the tests in T036; it is seen on real files when T027 lands the forecast (version 1.1).
**Acceptance**
- [x] One row per hour from 2026-04-01 to the last hour the archive returned (the hours up to tomorrow + 1 come with the forecast source in version 1.1).
- [x] An archive row is never replaced by a forecast row (Claude's check query returns 0).
- [x] Second run reports 0 rows written.
**Result:** nb_silver_weather_hourly in dev (workspace commit 3b7cdbb): reads bronze_weather rows with _ingest_ts past the newest generated_at_utc in silver, explodes them with explode_open_meteo_hourly, drops all-null archive hours, checks hour_present, temperature_in_range and precipitation_not_negative on every candidate hour (before the dedup, so a bad value in one file does not hide a good one in another), quarantines to quarantine_weather once per file and hour, keeps the best row per hour (priority, then newest file), MERGEs on hour_utc with the ADR-018 condition, then checks hour_unique (error) and archive_gap_at_most_2h (warn) over the table. Run 1: 14 files, 7,008 hours read, 5,904 inserted, 0 quarantined; run 2: 0 read, 0 written, no new Delta version. weather_hourly holds 2026-04-01 00:00 to 2026-12-02 23:00 UTC, 5,904 rows = 5,904 hours, last hour = last measured archive hour in bronze; 0 archive hours held by a forecast row. nb_lib_common with T034's function pulled into the workspace by Update all (0702a31). UI difference: a notebook job from the Job Scheduler API failed with HTTP 430 TooManyRequestsForCapacity while another Spark session was open on the F4; one session at a time works.

#### T036 · Tests for the weather priority rule
- **Story:** US014
- **ADO:** #65
- **Owner:** Claude builds
- **Estimate:** 30 min
- **Sprint:** 4
- **Depends on:** T035
- **DP-700:** 2.1
- **Status:** done
- **Read first:** docs/decisions.md ADR-018
**Do**
1. Move the batch dedup logic into a pure function in `nb_lib_common` (Bharat commits; Claude edits per conventions §9 if needed) and test: archive beats forecast; newer forecast beats older; forecast never beats archive; all-null archive row dropped.
**Acceptance**
- [x] Four tests pass.
**Result:** ADR-018 lives in nb_lib_common (best_weather_rows, weather_all_null_archive, WEATHER_UPSERT_CONDITION), nb_silver_weather_hourly calls it; 17 tests in tests/test_weather_priority.py (the card's 4 plus tie-break, all-null forecast kept, and the MERGE condition on 6 cases), 253 in all; in dev the library pick over all 7,008 bronze hours equals weather_hourly (5,904 rows, 0 differ) and the notebook reran green with 0 written

## FT12 · Station silver

### US015 · Station history that survives renames and removals
As an analyst, I want every version of every station kept, so that a trip is matched to the station as it was on the day of the trip.
- `region` and `station_scd2` match the contract and ADR-011.

#### T037 · `nb_silver_region`
- **Story:** US015
- **ADO:** #68
- **Owner:** Claude builds
- **Estimate:** 30 min
- **Sprint:** 5
- **Depends on:** T025, T029, T032
- **DP-700:** 2.2
- **Status:** done
- **Read first:** docs/data-contracts.md §3 (region), docs/sources.md §3
**Do**
1. Take the newest `gbfs_system_regions` row from `bronze_gbfs`, parse `data.regions[]` with an explicit schema, explode, overwrite `region`.
2. Check: `region_id` unique, `region_name` not null. *(T037: run on the whole snapshot before the write, with `region_id` present and `last_updated` present; one failure keeps the last good table. Every region in the feed is kept, ADR-037.)*
**Acceptance**
- [x] `region` has one row per region in the latest file.
**Result:** nb_silver_region in dev (workspace commit 4ab4c04) rebuilds region from the newest gbfs_system_regions file (feed last_updated, then _ingest_ts, then _source_file; two files share an _ingest_ts in dev), explicit schema, four error rules on the whole snapshot before an INSERT OVERWRITE, no write when unchanged, then the SQL endpoint refresh (ADR-036); all 7 regions kept (ADR-037, Bharat). Run 1: 7 read, 7 written, checks 7/0; run 2 in a fresh session: 7 read, 0 written, no Delta version. Table 7 rows = 7 distinct ids. Helpers in nb_lib_common with 22 tests, 306 in all

#### T038 · SCD Type 2 function with deterministic keys
- **Story:** US015
- **ADO:** #69
- **Owner:** Claude builds
- **Estimate:** 75 min
- **Sprint:** 5
- **Depends on:** T032
- **DP-700:** 2.1, 2.2
- **Status:** done
- **Read first:** docs/decisions.md ADR-010, ADR-011, ADR-028; docs/data-contracts.md §3 (station_scd2)
**Do**
1. Claude teaches SCD2 on a 3-station made-up example first (new, changed, missing) before any code.
2. In `nb_lib_common`: `scd2_changes(current_df, snapshot_df, snapshot_ts)` → a DataFrame of actions (`insert_new`, `close`, `insert_version`, `close_missing`) with the new rows' `station_version_key = xxhash64(station_id, valid_from_utc)` and `attr_hash`. An `insert_new` row takes `valid_from_utc = 1900-01-01 00:00:00`; an `insert_version` row takes `snapshot_ts` (ADR-028).
3. Pure function: DataFrames in, DataFrame out; the MERGE is done by the notebook (T039).
**Acceptance**
- [x] On the made-up example the function returns exactly the actions Claude predicted in the lesson.
**Result:** scd2_changes in nb_lib_common returns insert_new (from 1900-01-01), close, insert_version (from the snapshot time) and close_missing rows with xxhash64 keys and a sha2 attr_hash; the lesson example gave exactly the four predicted rows, re-applying gave 0; whole table in (closed versions tell a returning station from a new one); refuses an empty snapshot, blank or repeated ids, a naive datetime and an out-of-order snapshot; 9 tests in tests/test_scd2.py, 315 in all; reaches Fabric with T039

#### T039 · `nb_silver_station_scd2`
- **Story:** US015
- **ADO:** #70
- **Owner:** Claude builds
- **Estimate:** 60 min
- **Sprint:** 5
- **Depends on:** T025, T038
- **DP-700:** 2.1, 2.2
- **Status:** done
- **Read first:** docs/data-contracts.md §3 (station_scd2), docs/decisions.md ADR-011
**Do**
1. Read unprocessed `gbfs_station_information` snapshots from `bronze_gbfs`, oldest first.
2. For each snapshot: parse `data.stations[]`, round coordinates, compute actions with `scd2_changes`, apply them with one `MERGE` (closes and inserts together).
3. Checks: one current row per station, no overlapping windows; quarantine none (a failure here raises).
4. Exit payload.
5. Run on the snapshots so far; run again (no change).
**Acceptance**
- [x] One current version per station id.
- [x] Re-run writes 0 rows.
- [x] Claude's overlap check query returns 0.
**Result:** nb_silver_station_scd2 in dev: 4 station_information files, run 1 wrote 2,526 rows (2,520 new, 3 changed), table 2,523 versions / 2,520 current; run 2 fresh session 0 read 0 written; overlap query 0, every station one current version; checks are 'at most one current' because a missing station has none (ADR-011)

#### T040 · Tests for SCD2
- **Story:** US015
- **ADO:** #71
- **Owner:** Claude builds
- **Estimate:** 45 min
- **Sprint:** 5
- **Depends on:** T038
- **DP-700:** 2.1
- **Status:** done
- **Read first:** docs/decisions.md ADR-011
**Do**
1. `tests/test_scd2.py`: new station; unchanged station (no action); capacity change (close + insert); station missing (close); same snapshot twice (no action); coordinates differing only after the 6th decimal (no action); keys stable across two runs; a new station's first version opens at `1900-01-01` and its next version at the snapshot time (ADR-028).
**Acceptance**
- [x] Eight tests pass.
**Result:** 8 card tests in tests/test_scd2.py (new, unchanged, capacity change, missing, same snapshot twice, sub-6th-decimal coordinates, stable keys, 1900 then snapshot time), 17 in the file; two deliberate library breaks caught

## FT13 · Trips silver

### US016 · Clean trips in UTC with quality flags
As an analyst, I want one clean row per ride with UTC and local times, so that trips join exactly to weather and station history.
- `trips` matches the contract; rejected rides are in quarantine with a reason.

#### T041 · `nb_silver_trips`
- **Story:** US016
- **ADO:** #74
- **Owner:** Claude builds
- **Estimate:** 90 min
- **Sprint:** 5
- **Depends on:** T030, T032
- **DP-700:** 2.2
- **Status:** done
- **Read first:** docs/data-contracts.md §3 (trips), docs/decisions.md ADR-009, docs/sources.md §4
**Do**
1. Parameters `trip_month`, `run_id`. Read the month from `bronze_trips`.
2. Parse timestamps with the format recorded in T015; convert to UTC with `to_utc_timestamp(..., 'America/New_York')`; compute `duration_sec`, `start_hour_utc`, `trip_date_local`, `start_hour_local`, flags.
3. Deduplicate on `ride_id` (keep the lexically last `_source_file`), count drops.
4. `apply_rules` with the contract's error and warn rules; quarantine.
5. Write with `replaceWhere trip_month = '<m>'`.
6. Exit payload with counts and `dq`.
**Acceptance**
- [x] `trips` for 2026-04 matches the contract; `ride_id` unique.
- [x] Quarantine rows have reasons; the reject share is under `dq_max_reject_pct` (or the run fails, as designed).
- [x] A ride starting at 2026-04-15 08:00 local shows 12:00 UTC (daylight time, UTC-4).
**Result:** nb_silver_trips in dev: 202604 bronze 3,860,371, 0 duplicate ride_id, 766 quarantined (duration, 0.02% < 1%), 3,859,605 written, ride_id unique; rerun same count (replaceWhere); 2026-04-15 08:00:00.35 local = 12:00:00.35 UTC

#### T042 · Tests for the trip rules
- **Story:** US016
- **ADO:** #75
- **Owner:** Claude builds
- **Estimate:** 45 min
- **Sprint:** 5
- **Depends on:** T041
- **DP-700:** 2.2
- **Status:** done
- **Read first:** docs/data-contracts.md §3 (trips)
**Do**
1. Move the row-shaping logic into `nb_lib_common.shape_trips(df)` if it is not already there (protocol §9).
2. `tests/test_trips.py`: normal ride; end before start; 59 s; 25 h; unknown member type; empty end station (kept, flagged); a ride across the Nov 1 clock change (UTC duration correct); duplicate `ride_id`.
**Acceptance**
- [x] Eight tests pass.
**Result:** tests/test_trips.py 13 tests: the card's 8 (normal, end before start, 59 s, 25 h, unknown member, empty end station kept, Nov 1 clock change = 3 h, duplicate keeps last file) plus parse, 0% ride_id, 1% threshold edges, round trip, quarantine columns; shape_trips, dedupe_trips, trip_rules in nb_lib_common

#### T043 · Station-id conformance check between trips and stations
- **Story:** US016
- **ADO:** #76
- **Owner:** Claude builds
- **Estimate:** 45 min
- **Sprint:** 5
- **Depends on:** T039, T041
- **DP-700:** 2.2
- **Status:** done
- **Read first:** docs/sources.md §4
**Do**
1. Query: share of `trips.start_station_short_name` values (non-null) that match a `station_scd2.short_name` valid at the trip's start time; list the top 20 unmatched names with counts.
2. Claude explains the result and what gold does with unmatched rides (unknown member `-1`).
3. The share becomes a warn rule in `dq.usp_run_checks` (added to it in T065) with the threshold Claude proposes from this number.
**Acceptance**
- [x] Match share and top unmatched list in the Result line and the explained notes.
**Result:** Start-station match 202604: 3,758,666 of 3,857,666 named rides = 97.434%; top unmatched 5788.13 Lafayette St & E 8 St 11,281, 5847.01 Christopher St & Greenwich St 7,954, 5561.06 Lafayette St & Jersey St 7,837 (stations gone before the first snapshot); unmatched go to -1 in gold; warn rule proposed at 95% for T065

## FT14 · Lakehouse table optimisation

### US017 · Silver tables stay fast as they grow
As an operator, I want partitioning, file sizes and old versions managed, so that queries stay fast and storage does not grow without limit.
- Choices are written down with their reason; a maintenance notebook runs weekly.

#### T044 · Table layout and `nb_ops_table_maintenance`
- **Story:** US017
- **ADO:** #79
- **Owner:** Bharat builds (Claude guides)
- **Estimate:** 45 min
- **Sprint:** 6
- **Depends on:** T041
- **DP-700:** 3.3
- **Status:** done
- **Read first:** docs/data-contracts.md §2–3 (partitions); docs/decisions.md ADR-024
**Version 1.1 (ADR-029).** Not in version 1.0; built after T080, and only if the trial still has days left.
**Do**
1. Claude lays out the options (partitioning, V-Order, optimize-write, Z-order, VACUUM retention) with their cost, checks Microsoft's current property names, and recommends. The environment runs Runtime 2.0 (ADR-024): read its defaults first (deletion vectors on for new tables, adaptive target file size, `OPTIMIZE` fast mode, optimize-write no longer set) so no setting is chosen against 1.3 behaviour.
2. Apply the chosen table properties to the silver tables.
3. `nb_ops_table_maintenance`: for each bronze and silver table, `OPTIMIZE` (with Z-order where chosen) and `VACUUM` with 7-day retention; exit payload with files before/after.
4. Run once; note the file counts.
**Acceptance**
- [x] Settings and reasons written in the Result line and ADR log (Claude adds the next free ADR number; ADR-022 to ADR-024 are taken).
- [x] The notebook runs green; file counts before/after recorded.
**Result:** Wed Dec 9, 2026 (ADR-040): retention 7 days on every table; V-Order on silver; optimizeWrite on weather_hourly, station_scd2, station_status_hourly and region; nb_ops_table_maintenance runs OPTIMIZE then VACUUM 168 h (refuses less). Files before/after: bronze_weather 14/14, bronze_gbfs 10/10, bronze_trips 3/3, weather_hourly 2/2, region 1/1, station_scd2 7/7, trips 4/3, quarantine_trips 990/1; green.
