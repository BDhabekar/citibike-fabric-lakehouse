# EP05 · Gold warehouse (T-SQL star schema)

**Goal.** A star schema in `wh_gold` loaded by idempotent procedures, with reporting views and gold-level checks.
**Done when.** All `dim`, `fact` and `rpt` objects in `docs/data-contracts.md` §5 exist, loads re-run cleanly, and `dq.usp_run_checks` passes.

## FT18 · Star schema

### US021 · A model analysts can query
As an analyst, I want trips and station-hours in a star schema with conformed dimensions, so that any BI tool or SQL user gets the same answers.
- Facts and dimensions match the contract; every load can be re-run for its window.

#### T054 · DDL for `dim`, `fact`, `rpt`, `dq`, `sec` and `gold`
- **Story:** US021
- **ADO:** #99
- **Owner:** Claude builds
- **Estimate:** 45 min
- **Sprint:** 4
- **Depends on:** T018, T020
- **DP-700:** 2.1, 1.2
- **Status:** done
- **Read first:** docs/data-contracts.md §5, docs/conventions.md §5
**Do**
1. Claude checks the supported data types and `PRIMARY KEY NONCLUSTERED NOT ENFORCED` syntax on Microsoft's Fabric Warehouse pages, then writes `sql/gold/001_schemas_and_tables.sql`.
2. Bharat runs it twice (second run: no error).
   - Built (T054, Dec 3, 2026): Claude ran it twice in the `wh_gold` query editor; the editor copy had each CREATE TABLE on one line, the repo file is the same statements laid out for reading. Types: Spark double → `float`, long → `bigint`, boolean → `bit`, timestamp → `datetime2(6)`; one primary key per table on its grain, NONCLUSTERED NOT ENFORCED. Views, procedures and the RLS function and policy come with their own cards.
3. Commit the workspace. Claude reads the warehouse folder Fabric wrote under `/fabric` and confirms each table is there as a database-project file.
**Acceptance**
- [x] Every table in the contract exists with its types.
- [x] The warehouse item in Git lists the tables (database project).
**Result:** Schemas dim, fact, rpt, dq, sec, gold and the eight contract tables in wh_gold (dev) from sql/gold/001_schemas_and_tables.sql, run twice with no error; workspace commit 66adb99d wrote one database-project file per table and schema under fabric/wh_gold.Warehouse/.

#### T055 · `gold.usp_load_dim_date`
- **Story:** US021
- **ADO:** #100
- **Owner:** Claude builds
- **Estimate:** 30 min
- **Sprint:** 4
- **Depends on:** T054
- **DP-700:** 2.1
- **Status:** done
- **Read first:** docs/data-contracts.md §5 (dim.date)
**Do**
1. Claude gives the skeleton (a numbers list from `VALUES` cross joins, no recursive CTE); Bharat writes the column expressions.
2. Run it; then run it again.
**Acceptance**
- [x] 730 rows (2026-01-01 to 2027-12-31); `day_of_week` 1 = Monday; Sat and Sun flagged weekend.
- [x] Second run leaves 730 rows.
**Result:** gold.usp_load_dim_date in wh_gold (dev): numbers list from VALUES cross joins, delete and insert in one transaction with a row-count check; run 1 and run 2 both 730 rows 2026-01-01 to 2027-12-31, 208 weekend days, day_of_week 1 = Monday (2026-12-07), 2027-01-01 in ISO week 53; created over ODBC from a scratch notebook so the stored text is the repo file (Fabric stores CREATE OR ALTER as CREATE)

#### T056 · Dataflow Gen2 `df_weather_codes` into `dim.weather_code`
- **Story:** US021
- **ADO:** #101
- **Owner:** Bharat builds (Claude guides)
- **Estimate:** 45 min
- **Sprint:** 6
- **Depends on:** T008, T054
- **DP-700:** 1.4, 2.2
- **Status:** done
- **Read first:** docs/decisions.md ADR-006
**Version 1.1 (ADR-029).** Not in version 1.0; built after T080, and only if the trial still has days left. When it is built, `pl_post_deploy` gains the `df_weather_codes` refresh (it was a step of T078) and `dim.weather_code` joins `sm_citibike`.
**Do**
1. Claude explains when a Dataflow Gen2 is the right tool (a small reference table maintained by business users, Power Query skills) and when it is not.
2. New item → Dataflow Gen2 → `df_weather_codes`. Source: `lh_bronze` → Files → `seed/wmo_weather_codes.csv`. Types: `weather_code` whole number, others text. Trim text.
3. Destination: `wh_gold`, table `dim.weather_code`, update method **Replace**.
4. Publish; refresh; refresh again.
**Acceptance**
- [x] `dim.weather_code` has the seed's row count, once, after two refreshes.
**Result:** Wed Dec 9, 2026: df_weather_codes (Dataflow Gen2 CI/CD, relative lakehouse and warehouse references, no ids in Git) reads lh_bronze Files/seed/wmo_weather_codes.csv and replaces dim.weather_code; two refreshes (05:51 and 05:54 UTC) both Completed, 28 rows and 28 distinct codes after each. pl_post_deploy now refreshes it after sp_dim_date (activity df_weather_codes, retry 2, failure path set_v_error_weather_codes into sp_run_end_failed), added in the pipeline editor and wired in its Edit JSON code view on the live definition, so the warehouse references kept their live ids (workspace commit 0f020f5; the earlier item-API write had broken them). Dev run at 18:57 IST Succeeded and the dataflow refreshed at 18:59 IST. Still open: the commit of sm_citibike's weather_code table (refused at 17:49 IST, capacity in interactive rejection).

#### T057 · `gold.usp_load_dim_region` and `gold.usp_load_dim_station`
- **Story:** US021
- **ADO:** #102
- **Owner:** Claude builds
- **Estimate:** 75 min
- **Sprint:** 5
- **Depends on:** T037, T039, T054, T064
- **DP-700:** 2.1, 2.2
- **Status:** done
- **Read first:** docs/data-contracts.md §5 (dim.region, dim.station), docs/decisions.md ADR-017
**Do**
1. Both procedures: in one transaction, delete all rows, insert from `lh_silver.dbo.region` / `lh_silver.dbo.station_scd2`, then insert the unknown member.
2. Run each twice.
3. Add the station branch to `pl_daily` (moved here from T064 by ADR-029): `ex_gbfs_reference` in stage 1, `nb_silver_region` and `nb_silver_station` in stage 3, `sp_dim_region` then `sp_dim_station` at the start of stage 4. Run `pl_daily` twice.
**Acceptance**
- [x] Row counts equal silver + 1 (unknown member); unchanged after the second run.
- [x] Two green `pl_daily` runs with the five new steps in `ctl.run_log`.
**Result:** gold.usp_load_dim_region and gold.usp_load_dim_station (sql/gold/006, 007): dim.region 8 = 7 + Unknown, dim.station 2,524 = 2,523 + -1, same after run 2; pl_daily 29 -> 51 activities (ex_gbfs_reference, nb_silver_region, nb_silver_station, sp_dim_region, sp_dim_station with logging and failure handlers), green twice (t057-run1, t057-run2)

#### T058 · `gold.usp_load_dim_weather_hour @from_utc, @to_utc`
- **Story:** US021
- **ADO:** #103
- **Owner:** Claude builds
- **Estimate:** 45 min
- **Sprint:** 4
- **Depends on:** T035, T054
- **DP-700:** 2.1
- **Status:** done
- **Read first:** docs/data-contracts.md §5 (dim.weather_hour), docs/decisions.md ADR-017
**Do**
1. Delete the window, insert from `lh_silver.dbo.weather_hourly` with `date_key_local`, `hour_of_day_local` (from `hour_local`) and `is_wet_hour`.
2. Load 2026-04-01 to today + 2 days; reload the last 10 days.
**Acceptance**
- [x] One row per hour that silver holds in the window; the reload leaves the same count.
**Result:** gold.usp_load_dim_weather_hour in wh_gold (dev), half-open window from lh_silver.dbo.weather_hourly, delete and insert in one transaction; load 2026-04-01 to 2026-12-07 wrote 5,904 rows = silver (0 rows differ either way, local keys and wet flag 0 mismatches, 717 wet hours, 0 date orphans, EDT and EST spot hours right); reload of the last 10 days wrote 216 and left 5,904; reversed window gives 50111

#### T059 · `gold.usp_load_fact_trip @trip_month`
- **Story:** US021
- **ADO:** #104
- **Owner:** Claude builds
- **Estimate:** 105 min
- **Sprint:** 5
- **Depends on:** T041, T057, T061
- **DP-700:** 2.1, 2.2
- **Status:** done
- **Read first:** docs/data-contracts.md §5 (fact.trip), docs/decisions.md ADR-010, ADR-013, ADR-017
**Do**
1. Claude teaches the "as of" lookup on an SCD2 dimension with a 2-station, 3-trip made-up example before any SQL.
2. Delete the month; insert from `lh_silver.dbo.trips` with `LEFT JOIN dim.station` on `short_name` and `started_at_utc` inside the validity window (start and end separately), `COALESCE(key, -1)`, `start_region_id` from the start station's version, `trip_date_key` from the local date.
3. Run for 202604 twice.
4. Claude adds `rpt.v_trip_daily_weather` in its own file under `sql/gold/` (one view per file, because `CREATE OR ALTER VIEW` must start its batch; T061) (moved here from T061 by ADR-029); Bharat runs it and `SELECT TOP 10`.
**Acceptance**
- [x] Row count equals silver valid trips for 202604; `ride_id` unique.
- [x] Unknown-key share matches the conformance number from T043 (within rounding).
- [x] `rpt.v_trip_daily_weather` has one row per local date with trips.
**Result:** gold.usp_load_fact_trip (sql/gold/008): 202604 = 3,859,605 rows twice = silver, ride_id unique, 0 orphan keys; start unknown 100,939 (2.615%) = T043's 99,000 unmatched + 1,939 without a start station; rpt.v_trip_daily_weather (sql/gold/009) 30 days, 3,859,605 trips

#### T060 · `gold.usp_load_fact_station_hour @from_utc, @to_utc`
- **Story:** US021
- **ADO:** #105
- **Owner:** Bharat builds (Claude guides)
- **Estimate:** 45 min
- **Sprint:** 6
- **Depends on:** T052, T057
- **DP-700:** 2.1
- **Status:** done
- **Read first:** docs/data-contracts.md §5 (fact.station_hour)
**Version 1.1 (ADR-029).** Not in version 1.0; built after T080, and only if the trial still has days left. When it is built it carries everything that hangs on `fact.station_hour`: `sp_fact_station_hour` in stage 4 of `pl_daily`, `rpt.v_station_rush_empty` in its own file under `sql/gold/`, the station-hour checks in `dq.usp_run_checks`, `fact.station_hour` in the policy `sec.rls_region`, the table and the two rush-hour measures in `sm_citibike`, and the report page **Empty at rush hour**. That release is tagged `v1.1.0`.
**Do**
1. Delete the window; insert from `lh_silver.dbo.station_status_hourly` joined to `dim.station` by `station_id` as of `hour_utc`; `region_id`, `is_weekday` from `dim.date`.
2. Load everything so far; reload the last day.
**Acceptance**
- [x] Row count equals silver for the window; key unique; reload leaves the same count.
**Result:** Wed Dec 9, 2026: gold.usp_load_fact_station_hour (delete and insert the window, silver read through sp_executesql, station version as of the hour, unknown stations to -1) in pl_daily stage 4; rpt.v_station_rush_empty; four dq rules; RLS predicate and grants on fact.station_hour; report page Empty at rush hour. fact.station_hour = silver for the window: 7,560 rows and keys after run 1, 10,080 after run 2, 0 unknown stations, all four station_hour rules passed in both runs; the reload by run 2 gave the same per-hour counts. The rush view is empty until the feed covers a weekday rush hour (data so far 00:00-04:00 NY time). Model table and measures uploaded to dev; their workspace commit is pending (capacity throttled).

#### T061 · Reporting views in `rpt`
- **Story:** US021
- **ADO:** #106
- **Owner:** Claude builds
- **Estimate:** 15 min
- **Sprint:** 4
- **Depends on:** T058
- **DP-700:** 2.2
- **Status:** done
- **Read first:** docs/data-contracts.md §5 (rpt)
**Do**
1. Claude writes `sql/gold/004_rpt_v_pipeline_health.sql` with `rpt.v_pipeline_health` (planned as `002_rpt_views.sql`; `002` and `003` went to T055 and T058, and a view must start its batch, so one view per file). The other two views need facts that are loaded later: `rpt.v_trip_daily_weather` comes in T059 (pass C) and `rpt.v_station_rush_empty` in T060 (version 1.1), each in its own file.
2. Bharat runs it and runs `SELECT TOP 10` on the view.
**Acceptance**
- [x] `rpt.v_pipeline_health` returns one row per run.
**Result:** rpt.v_pipeline_health in wh_gold (dev) from sql/gold/004_rpt_v_pipeline_health.sql: one row per run_id from ctl.run_log (status failed/open/succeeded, duration, steps, row sums, parent_run_id) with check counts from ctl.dq_result; TOP 10 shows the 3 logged runs, view rows 3 = distinct runs 3, 0 duplicates

## FT19 · Gold quality and performance

### US022 · Gold that reconciles and stays fast
As an analyst, I want gold to reconcile with silver and to answer quickly, so that I trust the numbers and the report stays responsive.
- Checks run after every load; slow queries are found and explained.

#### T062 · `dq.usp_run_checks @run_id, @scope`
- **Story:** US022
- **ADO:** #109
- **Owner:** Claude builds
- **Estimate:** 30 min
- **Sprint:** 4
- **Depends on:** T058
- **DP-700:** 3.1, 3.2
- **Status:** done
- **Read first:** docs/data-contracts.md §5 (dq, ctl.dq_result)
**Do**
1. Claude writes `sql/gold/005_dq_usp_run_checks.sql` (planned as `003_dq_checks.sql`; renumbered in T061) with the `daily` scope as pass B needs it: silver vs gold row reconciliation for `dim.weather_hour` over the loaded window, and key uniqueness on `dim.weather_hour` and `dim.date`. The `monthly` scope and the station checks (trip reconciliation per month, key uniqueness on `fact.trip` and `dim.station`, orphan keys, unknown-member share, one current station version per id) are added in T065 (pass C); the station-hour checks in T060 (version 1.1).
2. Each check writes a `ctl.dq_result` row; any failed error check ends with `THROW`.
3. Bharat runs it; then breaks one thing on purpose (a duplicate hour in a scratch copy of `dim.weather_hour`, per Claude's script), runs again, sees the failure, cleans up. *(Built Dec 4, 2026: the procedure reads `dim.weather_hour` itself, so a scratch copy would not be seen; the duplicate went into `dim.weather_hour` and the cleanup reloaded that hour with `gold.usp_load_dim_weather_hour`.)*
**Acceptance**
- [x] A clean run writes all-passed rows.
- [x] The planted duplicate makes the procedure fail with a readable message.
**Result:** dq.usp_run_checks @run_id, @scope in wh_gold (dev) from sql/gold/005_dq_usp_run_checks.sql, scope daily: weather_hour_reconciles_with_silver, weather_hour_key_unique, date_key_unique (error, 0%), one ctl.dq_result row each, THROW 50122 listing failed checks; clean run all passed (5904, 5904, 730 checked, 0 failed); a planted duplicate hour failed with 'data-quality check failed for run t062-planted: dim.weather_hour.weather_hour_key_unique: 1 of 5905 rows'; reload of that hour cleaned it and the next run passed; unknown scope gives 50121

#### T063 · Warehouse performance review
- **Story:** US022
- **ADO:** #110
- **Owner:** Claude builds
- **Estimate:** 30 min
- **Sprint:** 6
- **Depends on:** T061
- **DP-700:** 3.3
- **Status:** done
- **Read first:** docs/data-contracts.md §5
**Version 1.1 (ADR-029).** Not in version 1.0; built after T080, and only if the trial still has days left.
**Do**
1. Run the three `rpt` views twice each; read Query insights (`queryinsights.exec_requests_history`, `long_running_queries`) for their times.
2. Claude explains statistics, result-set caching and data clustering options that exist at the time (checked on Microsoft's pages), recommends at most one change, and Bharat applies it.
3. Re-run and compare.
**Acceptance**
- [x] Before/after times in the Result line; the reason for the change (or for no change) in the explained notes.
**Result:** Fri Dec 11, 2026: dev wh_gold (fact.trip 3,859,605 rows) warm times: v_trip_daily_weather 0.336 s, v_station_rush_empty 0.189 s (0 rows, no weekday rush hour in the data yet), v_pipeline_health 0.141 s, all three 0.534 s. No change made: statistics are automatic, result set caching (on by default) cannot apply (RLS on fact.trip and fact.station_hour, RANK() OVER, ctl.run_log under 100,000 rows), data clustering helps only filtered queries. Candidate if prod slicer queries slow: CLUSTER BY (trip_date_key) on fact.trip. Query insights in dev had no rows after Dec 9 13:32 UTC, so the editor's timings were used.
