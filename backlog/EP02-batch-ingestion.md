# EP02 · Batch ingestion to bronze (REST, JSON and files)

**Goal.** Every batch source lands untouched in `lh_bronze` Files and becomes a bronze Delta table, driven by control tables and logged per run.
**Done when.** A second run of every ingestion for the same window changes no bronze counts (T031).

## FT06 · Control framework

### US007 · Metadata-driven, logged ingestion
As an operator, I want sources, watermarks and run results in control tables, so that adding a source is a row, not a new pipeline, and every run can be traced.
- `ctl` tables and procedures exist; `nb_lib_common` gives every notebook the same config, paths and exit payload.

#### T020 · Create the `ctl` schema, tables and seed procedure in `wh_gold`
- **Story:** US007
- **ADO:** #36
- **Owner:** Claude writes, Bharat runs
- **Estimate:** 45 min
- **Sprint:** 2
- **Depends on:** T019
- **DP-700:** 2.1
- **Status:** done
- **Read first:** docs/data-contracts.md §5 (ctl), docs/conventions.md §5
**Do**
1. Claude checks the Fabric Warehouse supported-types page and the `CREATE OR ALTER`/`DROP IF EXISTS` support, then writes `sql/ctl/001_ctl_tables.sql` (schema `ctl`, the four tables) and `sql/ctl/002_usp_seed_config.sql` (`ctl.usp_seed_config` inserting the five sources if absent: `weather_archive`, `weather_forecast`, `gbfs_station_information`, `gbfs_system_regions`, `trips`; and a watermark row for `weather_archive` set from a parameter).
2. Bharat runs both in `wh_gold` (New SQL query, paste, Run), then `EXEC ctl.usp_seed_config @weather_start = '2026-04-01';`.
3. Run both scripts a second time: no error, no duplicate rows (idempotency).
4. Commit the workspace (`T020: ctl schema`).
**Acceptance**
- [x] Four `ctl` tables with the contract's columns and types.
- [x] `SELECT * FROM ctl.source_config` returns five rows after two runs of the seed.
- [x] `sql/ctl/*.sql` committed in the repo; the warehouse change committed from the workspace.
**Result:** Schema ctl with source_config, watermark, run_log and dq_result (36 columns match the contract) and ctl.usp_seed_config live in wh_gold (dev); the seed gives 5 sources and one weather_archive watermark (2026-04-01) and stays at 5 and 1 after a second run of all three scripts; PKs on source_config and watermark are NOT ENFORCED; scripts in sql/ctl/; workspace commit a0d4091f typed T020: ctl schema. The query editor needed no GO and accepted CREATE OR ALTER PROCEDURE.

#### T021 · Logging, watermark and window procedures
- **Story:** US007
- **ADO:** #37
- **Owner:** Claude writes, Bharat runs
- **Estimate:** 30 min
- **Sprint:** 2
- **Depends on:** T020
- **DP-700:** 1.4, 2.1
- **Status:** done
- **Read first:** docs/data-contracts.md §5 (ctl), docs/conventions.md §5, §6
**Do**
1. Claude writes five files in `sql/ctl/`, one procedure each (`003_usp_run_start.sql`, `004_usp_run_end.sql`, `005_usp_watermark_set.sql`, `006_usp_weather_windows.sql`, `007_usp_month_list.sql`), because `CREATE OR ALTER PROCEDURE` must be first in its batch (`docs/conventions.md` §5, T020):
   - `ctl.usp_run_start @run_id, @parent_run_id, @pipeline_name, @step_name, @environment` (inserts a `started` row)
   - `ctl.usp_run_end @run_id, @step_name, @status, @details_json, @error_message` (updates the row; reads `rows_read`, `rows_written`, `rows_rejected` from `@details_json` with `JSON_VALUE`)
   - `ctl.usp_watermark_set @source_id, @value, @run_id`
   - `ctl.usp_weather_windows @from_date, @to_date` returning one row per calendar-month chunk (`start_date`, `end_date`), built from a numbers list (no recursive CTE)
   - `ctl.usp_month_list @first_month, @last_month` returning one row per `YYYYMM` month in the range (for `pl_backfill`)
2. Bharat runs the five files, then the test calls Claude gives (start, end with a sample exit JSON, windows for 2026-04-01 to 2026-07-15, months, and a watermark set twice on a test source).
3. Commit the workspace.
**Acceptance**
- [x] A started-then-ended test row in `ctl.run_log` with the counts parsed from the JSON.
- [x] `usp_weather_windows` returns 4 rows for the test range, the last ending 2026-07-15.
- [x] `usp_month_list '202607', '202609'` returns 3 rows.
- [x] Test rows deleted afterwards.
**Result:** Five procedures live in wh_gold (dev), one file each in sql/ctl/003 to 007: usp_run_start, usp_run_end, usp_watermark_set, usp_weather_windows, usp_month_list. A started-then-ended test row held the counts parsed from the exit JSON (4512345, 4509876, 2469); a second end failed with 50023 as designed; windows gave 4 rows ending 2026-07-15 (as text); months gave 3 rows (trip_month); a watermark set twice on a test source left one row; test rows deleted. Workspace commit 93208c2 typed T021: ctl logging procs.

#### T022 · `nb_lib_common` version 1: config, paths, lineage and the exit payload
- **Story:** US007
- **ADO:** #38
- **Owner:** Bharat builds (Claude guides)
- **Estimate:** 60 min
- **Sprint:** 2
- **Depends on:** T016, T019
- **DP-700:** 1.4
- **Status:** done
- **Read first:** docs/conventions.md §2, §4, §6; docs/data-contracts.md §1
**Do**
1. Claude gives the function list and their signatures; Bharat writes the bodies in `nb_lib_common` (the notebook from T016):
   - `get_config()` → dict of every `vl_citibike` variable (Fabric-only; uses the syntax proved in T018)
   - `landing_dir(source_id, ingest_date, run_id)` → the contract path
   - `parse_landing_path(path)` → `(source_id, ingest_date, run_id)`
   - `add_lineage_columns(df, source_file_col, run_id)` → adds `_source_file`, `_ingest_ts`, `_run_id` (kept in its T016 form, Bharat's decision on Nov 3, 2026: the caller names the column that holds the file path, so the function stays testable on a plain DataFrame)
   - `exit_payload(notebook, run_id, rows_read, rows_written, rows_rejected, watermark=None, dq=None, message="")` → JSON string in the contract shape
   - `table_path(lakehouse, table)` → the table's OneLake path in the current workspace (Fabric-only)
2. Fabric-only imports (`notebookutils`) sit inside the functions that need them, so CI can import the notebook.
3. Claude writes `tests/test_lib_paths.py` for the three pure functions.
4. Commit the workspace; Claude pulls and runs the tests.
**Acceptance**
- [x] The six functions exist with the given signatures.
- [x] Path and payload tests pass.
- [x] `get_config()["env_name"]` returns `dev` in a test cell (cell removed before commit).
**Result:** nb_lib_common holds six functions in five cells (commit 6547aaa); tests/test_lib_paths.py 143 cases pass; test cell printed 12 dev and fs.ls read lh_bronze Tables; add_lineage_columns kept in its T016 form (decision A); the Source control pane writes the branch as dev/fabric (branch dev, folder fabric)

## FT07 · REST and JSON ingestion with pipelines

### US008 · Hourly weather history in bronze
As an analyst, I want every hour of weather since the backfill start, so that demand can be compared with the conditions riders faced.
- Weather JSON lands per run in the contract path; a re-run re-fetches a 7-day overlap and never leaves a gap.

#### T023 · `pl_ingest_weather_archive` with fixed values, one month
- **Story:** US008
- **ADO:** #41
- **Owner:** Claude builds
- **Estimate:** 60 min
- **Sprint:** 4
- **Depends on:** T022
- **DP-700:** 2.2
- **Status:** done
- **Read first:** docs/sources.md §1, docs/data-contracts.md §1
**Do**
1. New connection: HTTP, base URL `https://archive-api.open-meteo.com`, authentication Anonymous. Name it `conn_open_meteo_archive`. (REST until ADR-031: the REST connector fails on this API with "Found invalid data while decoding".)
2. New pipeline `pl_ingest_weather_archive`. Copy activity `cp_weather_archive`: source HTTP, file format JSON, relative URL with the April 2026 query from `docs/sources.md` §1 typed in full; sink `lh_bronze` Files, folder `bronze/weather_archive/ingest_date=<today>/run_id=manual-<stamp>/`, file `weather_archive_2026-04-01_2026-04-30.json`, format JSON.
3. Run. Open the file: the `hourly.time` array has 720 entries.
**Acceptance**
- [x] The file exists in the contract path with 720 hours.
- [x] The run is green; its duration is in the Result line.
**Result:** Dec 3: pl_ingest_weather_archive in dev (workspace commit da6b252), cp_weather_archive copies the April 2026 archive through the HTTP connection conn_open_meteo_archive (ADR-031: the REST connector failed with 'Found invalid data while decoding') to Files/bronze/weather_archive/ingest_date=2026-12-03/run_id=manual-20261203165000/weather_archive_2026-04-01_2026-04-30.json; run 42565866 green in 18 s (copy 15 s), 40.739 KB, 720 hours from 2026-04-01T00:00 to 2026-04-30T23:00, no nulls. UI: a connection made from the Copy activity gets the user's first name added to its name.

#### T024 · Parameterise the weather pipeline: watermark, overlap window, monthly chunks, logging
- **Story:** US008
- **ADO:** #42
- **Owner:** Claude builds
- **Estimate:** 90 min
- **Sprint:** 4
- **Depends on:** T021, T023
- **DP-700:** 1.4, 2.1
- **Status:** done
- **Read first:** docs/conventions.md §1, §3, §6; docs/decisions.md ADR-018
**Do**
1. Parameters: `run_id` (default `manual`), `parent_run_id` (default empty). Library variables: `vl_citibike` (`weather_latitude`, `weather_longitude`, `weather_hourly_vars`, `env_name`).
2. `sp_run_start` → `lkp_watermark` (`SELECT watermark_value FROM ctl.watermark WHERE source_id = 'weather_archive'`).
3. `set_v_from`: watermark minus 7 days (the overlap that catches the archive's late days); `set_v_to`: yesterday (UTC). Claude gives the expression building blocks; Bharat writes the expressions.
   - Note from T020: `ctl.watermark` for `weather_archive` is seeded at `2026-04-01`, the first day to load, so watermark minus 7 days would start the first window on 2026-03-25. Decide here whether `set_v_from` is clamped to `weather_backfill_start` (the dev value is the same date) or the seed is moved one day earlier.
   - Decided in T024 (Dec 3, 2026): clamped. `v_from` = the later of (watermark − 7 days) and `weather_backfill_start`, so the seed keeps meaning "first day to load" in every environment and prod (backfill start 2026-07-01) cannot reach back before its own start. `v_to` is built from `pipeline().TriggerTime`, not `utcNow()`, so every activity of one run agrees on "yesterday".
4. `lkp_windows`: `EXEC ctl.usp_weather_windows @from_date, @to_date`.
   - Note from T021: `start_date` and `end_date` come back as text `YYYY-MM-DD` (varchar(10)), not as a date type, so `@item().start_date` goes straight into the URL; what a date column would look like in the Lookup output was not checked.
5. `fe_windows` (sequential) → `cp_weather_archive` with the relative URL built from the window and the library variables, and the sink path from `run_id` and the window.
   - Built (T024): the path part of the URL comes from `weather_archive_url` itself, `join(skip(split(<url>, '/'), 3), '/')` = `v1/archive`, so no URL is typed; the connection keeps only the host (ADR-031). A hand run (`run_id` = `manual`) becomes `manual-<yyyyMMddHHmmss>` of the trigger time in `set_v_run_id`, as `docs/data-contracts.md` §1 asks. Copy retry 2 after 30 s.
6. `sp_watermark_set` to `v_to` after the loop; `sp_run_end` with a JSON built from the loop count.
   - Built (T024): a failure path as well. `fe_windows` Failed → `sp_run_end_failed` (status `failed`, the window in the message, watermark not moved) → `fail_run` (a Fail activity, so the run still reports Failed instead of being swallowed by the handler). Not yet forced to fail; T067 plants a failure.
   - Found in T024: in Fabric `@pipeline().Pipeline` returns the pipeline's item id, not its name (the first two runs logged `c8419d3a-...` as `pipeline_name`); `@pipeline().PipelineName` gives the name. `docs/conventions.md` §3.
   - Note from T021: a Warehouse UPDATE conflicts with any other UPDATE on the same table at that moment (error 24556, Microsoft Learn "Transactions in Fabric Data Warehouse"), and `sp_run_end` and `sp_watermark_set` both UPDATE. Set retry 2 after 30 seconds on both Stored procedure activities.
7. Run twice. Second run: same windows re-fetched, new files in a new `run_id` folder, watermark unchanged.
**Acceptance**
- [x] No URL, latitude or date is typed anywhere in the pipeline (all from parameters, the library or lookups).
- [x] Watermark moved to yesterday; `ctl.run_log` has two started/succeeded pairs.
- [x] A second run is green and lands files under its own `run_id`.
**Result:** pl_ingest_weather_archive in dev reads the watermark, fetches (watermark - 7 days, clamped to weather_backfill_start) to yesterday in month windows, moves the watermark only after the loop, logs to ctl.run_log; 3 runs green (9 windows, then 2 and 2), watermark 2026-12-02, workspace commit a06b5370. Fabric's @pipeline().Pipeline is the item id; PipelineName is used.

### US009 · Station reference data every day
As an analyst, I want a daily snapshot of the station list and regions, so that station history can be built from it.
- Both feeds land daily from one generic copy, driven by `ctl.source_config`.

#### T025 · `pl_ingest_gbfs_reference`, driven by `ctl.source_config`
- **Story:** US009
- **ADO:** #44
- **Owner:** Claude builds
- **Estimate:** 90 min
- **Sprint:** 5
- **Depends on:** T024, T029
- **DP-700:** 1.4, 2.2
- **Status:** done
- **Read first:** docs/sources.md §3, docs/data-contracts.md §1, §5 (ctl.source_config)
**Do**
1. Connection: HTTP, base URL `https://gbfs.lyft.com`, anonymous: `conn_gbfs`.
   - Note from T020: the seed row holds `relative_url` = `station_information.json` and `system_regions.json` against the variable `gbfs_base_url` (`https://gbfs.lyft.com/gbfs/2.3/bkn/en`), not against `https://gbfs.lyft.com`. Settle in this task which form wins; one `UPDATE` of `ctl.source_config` aligns the rows, and T015 found that an HTTP connection needs the trailing slash in its address. `landing_folder` is stored with the `Files/` prefix; drop it in the expression if the Copy sink wants a path relative to `Files`.
   - Decided in T025 (Dec 5, 2026): the seed rows stay as they are and no `UPDATE` was needed. `conn_gbfs` holds only the host, `https://gbfs.lyft.com/` (HTTP, Anonymous, privacy level None, created with the Fabric REST API Connections - Create Connection), the same split as `conn_open_meteo_archive` (ADR-031): the relative URL is the path of `gbfs_base_url`, `join(skip(split(<url>, '/'), 3), '/')` = `gbfs/2.3/bkn/en`, then `/` and the row's `relative_url`. So `base_url_variable` keeps its meaning and no URL is typed in the pipeline. The sink drops `Files/` from `landing_folder` because the lakehouse dataset's root folder is already `Files`.
2. Pipeline: `sp_run_start` → `lkp_sources` (`SELECT source_id, relative_url, landing_folder FROM ctl.source_config WHERE load_pattern = 'snapshot' AND is_enabled = 1`) → `fe_sources` (parallel, batch count 2) → `cp_gbfs_feed`: HTTP source, relative URL from the item; format **Binary** both sides, so the file lands byte for byte; sink path from `landing_folder`, today and `run_id`.
   - Built (T025): parameters `run_id` (default `manual`, which becomes `manual-<yyyyMMddHHmmss>` as in T024) and `parent_run_id`; library variables `env_name` and `gbfs_base_url`; file name = `relative_url`. Copy retry 2 after 30 s. Failure path as T024: `fe_sources` Failed → `sp_run_end_failed` → `fail_run`. Written as its Git file and created with the Fabric REST API from a scratch notebook; Fabric's commit (`88f60c8`) equals the file key for key.
3. `sp_run_end` with the item count.
   - Built (T025): `details_json` = `{"status":"succeeded","pipeline":...,"run_id":...,"files":<lookup count>}`.
4. Turn `gbfs_system_regions` off in `ctl.source_config` and run: only one feed lands. Turn it back on.
5. Run `nb_bronze_load_json` with `source_ids` = the two GBFS source ids, twice (moved here from T029 by ADR-029, which proved the loader on weather only).
   - Run (T025) through a throwaway pipeline `pl_t025_scratch` (one Notebook activity with those `source_ids`), deleted afterwards: the F4 runs one Spark session at a time, so the loader could not start from the scratch notebook's session. `pl_daily` picks the GBFS sources up in pass C.
**Acceptance**
- [x] Two files land per run in the contract paths.
- [x] Disabling a source row stops that copy without editing the pipeline.
- [x] The landed files are byte-identical to a browser download (size matches).
- [x] `bronze_gbfs` matches the contract's columns and types; its row count equals the number of landed GBFS files; the second loader run writes 0 rows.
**Result:** pl_ingest_gbfs_reference in dev (workspace commit 88f60c8) copies every enabled snapshot row of ctl.source_config, binary, through conn_gbfs (host only, path from gbfs_base_url); 3 runs green: 2 files, 1 file with gbfs_system_regions off, 2 files; landed sizes = browser download (801,647 and 375 bytes); bronze_gbfs to contract, 5 rows = 5 files, second loader run 0.

### US010 · Monthly trip files in bronze
As an analyst, I want each month's trip file landed and unzipped, so that Spark can read millions of trips from OneLake.
- One parameterised pipeline lands any month; re-running a month replaces it exactly.

#### T026 · `pl_ingest_trips_month`
- **Story:** US010
- **ADO:** #46
- **Owner:** Claude builds
- **Estimate:** 75 min
- **Sprint:** 5
- **Depends on:** T015, T021
- **DP-700:** 2.1, 2.2
- **Status:** done
- **Read first:** docs/sources.md §4, docs/data-contracts.md §1, docs/risks.md R3, R13
**Do**
1. Parameters `trip_month` (`YYYYMM`), `run_id`, `parent_run_id`. Library variable `trips_base_url`.
2. `sp_run_start` → `del_month_folder`: Delete activity on `lh_bronze` Files `bronze/trips/month=<trip_month>/` (the only delete a pipeline may do; ignore "not found").
   - Built (T026, Dec 5, 2026), in a safer order: `sp_run_start` → `cp_trips_stage` → `gm_month_exists` (Get Metadata, `exists`) → `if_month_exists` → `del_month_folder` → `cp_trips_unzip`. The folder is cleared only after the new zip has landed, so a month whose file has gone (404) keeps its CSVs; a Delete on a missing path fails, so the existence check is the "ignore not found". Recursive delete of the whole month folder, so a month whose CSV names change leaves no stale file.
3. Two Copy activities, as proved in T015 (ADR-027): `cp_trips_stage` (HTTP to the staging path, Binary, no compression, URL built from `trips_base_url` and `trip_month`), then `cp_trips_unzip` (the staged zip, ZipDeflate, preserve-name tick off, into `bronze/trips/month=<trip_month>/`).
   - Decided in T026: the connection holds only the host. New cloud connection `conn_tripdata`, HTTP, `https://s3.amazonaws.com/`, Anonymous, privacy level None, made with the Fabric REST API as `conn_gbfs` (T025), so no first name was added. The relative URL is the path of `trips_base_url`, `join(skip(split(<url>, '/'), 3), '/')` = `tripdata`, then `/<trip_month>-citibike-tripdata.zip` (variable `v_relative_url`), so the variable library stays the one place for the address. The T015 connection `conn_tripdata bharat` is no longer used and was left in place. Both copies time out at 1 hour, retry 2 after 30 s; the unzip source is Binary with ZipDeflate and `preserveZipFileNameAsFolder` false.
4. `gm_month_folder`: Get Metadata child items; `if_has_files`: fail with "no CSV extracted for <month>" if the count is 0.
   - Built (T026): a Filter `flt_csv` keeps child items of type File ending `.csv`, and `if_has_files` tests its `FilteredItemsCount`; its false branch sets the error and runs `fail_no_csv`. `sp_run_end` writes `{"trip_month", "zip_bytes", "csv_files", "csv_bytes"}` in `details_json`.
5. Failure path on `cp_trips_stage` and on `cp_trips_unzip`: `sp_run_end` with status `failed` and the activity's error message (a 404 means "file not published yet").
   - Built (T026) with the generic handler of `pl_daily`: `set_v_error_stage`, `set_v_error_clear` (the month folder could not be cleared) and `set_v_error_unzip` keep the activity's error (cut to 3,500 characters); one `sp_run_end_failed` runs when `sp_run_end` failed or was skipped, then `fail_pipeline`. A 404 on the stage copy becomes "the trip file for <month> is not published yet (HTTP 404 for tripdata/<month>-citibike-tripdata.zip)" ahead of Fabric's own text. Run-log step name `cp_trips_month`. Parameter `trip_month` has no default, so a run cannot start without it. Written as its Git file and created with the Fabric REST API from a scratch notebook; Fabric's commit (`1e65c3c`) equals the file key for key.
6. Run for `202604` twice; then once for `209901` to see the clean failure.
   - Run (T026): 202604 twice, 121 s and 101 s end to end (stage 26 s, unzip 29 s in run 2), both times 4 CSVs with the same names and sizes as T015 left them (`-part1.csv` 188,712,300, `-part2` 188,279,572, `-part3` 187,986,980, `-part4` 188,564,748 bytes; 753,543,600 in all; zip 164,592,563) and new modified times, so the folder was rewritten; run 2's activity runs show `del_month_folder` Succeeded before `cp_trips_unzip`. 209901 failed in 156 s (the stage copy's two retries on a 404 take about a minute) with the readable message in `ctl.run_log`; no folder was made for 209901 under the month or staging paths.
**Note (T015, ADR-027).** The connection is `conn_tripdata bharat` (Fabric adds ` bharat` to the name typed) with the data source path `https://s3.amazonaws.com/tripdata/`. The trailing slash matters: without it Fabric requests the wrong path and returns a 404. A Copy activity takes its base address from the connection, so settle here whether `trips_base_url` can feed it or the connection stays the one place for the address; the relative URL is `<trip_month>-citibike-tripdata.zip`. CSV names differ by month (`-partN.csv` in 2026-04, `_N.csv` in 2026-06): read a month folder by `*.csv`. Measured in T015: 2026-04 took 23 s and 25 s, 2026-06 (1.051 GB) 63 s and 31 s. The staged zip is overwritten on a rerun, never deleted.
**Acceptance**
- [x] `202604` lands its CSVs; the second run leaves the same file names and sizes.
- [x] The `209901` run fails with a logged, readable message in `ctl.run_log`.
**Result:** pl_ingest_trips_month in dev (workspace commit 1e65c3c): stage zip through conn_tripdata (host only, path from trips_base_url), clear month folder only after the zip lands, unzip, CSV check; 202604 twice = 4 CSVs, same names and sizes (753,543,600 B), 209901 fails with 'not published yet (HTTP 404)' in ctl.run_log

## FT08 · Code-based REST ingestion

### US011 · An API ingested in code, with retries
As a data engineer, I want one source ingested in Python with retries and backoff, so that I can explain and show resilient API code, not only connectors.
- `nb_ingest_weather_forecast` survives a transient failure and lands one file per run.

#### T027 · `nb_ingest_weather_forecast`
- **Story:** US011
- **ADO:** #49
- **Owner:** Bharat builds (Claude guides)
- **Estimate:** 75 min
- **Sprint:** 6
- **Depends on:** T022
- **DP-700:** 2.2
- **Status:** done
- **Read first:** docs/sources.md §2, docs/conventions.md §4, §6
**Version 1.1 (ADR-029).** Not in version 1.0; built after T080, and only if the trial still has days left. When it is built it also runs `nb_bronze_load_json` for `weather_forecast` (T029 proved the loader on the archive only) and adds `nb_weather_forecast` to stage 1 of `pl_daily`.
**Do**
1. Add to `nb_lib_common`: `http_get_json(session, url, params, timeout=30, max_attempts=5, backoff_base=2)` retrying only on 429, 5xx and connection errors, with jitter; returns the parsed JSON and the attempt count.
2. Notebook `nb_ingest_weather_forecast` (default lakehouse `lh_bronze`), parameters `run_id`. Build the request from `get_config()`, call `http_get_json`, write the raw response text to the landing path with `notebookutils.fs.put` (overwrite false).
3. Exit payload: `rows_written` = hours in the response, `message` = attempts used.
4. Run once from the notebook, once from a test pipeline `Notebook` activity passing `run_id = @pipeline().RunId`.
**Acceptance**
- [x] One file per run in the contract path, 120 hours each (3 past + 2 future days).
- [x] The pipeline's activity output shows the exit JSON.
- [x] No URL is typed in the notebook.
**Result:** Wed Dec 9, 2026: http_get_json in nb_lib_common (retries 429, 5xx, connection errors and timeouts with jittered backoff, honours Retry-After up to 60 s, https only); nb_ingest_weather_forecast landed weather_forecast_<stamp>.json with 120 hours from a hand run and from a pipeline Notebook activity (exit JSON in the activity output, attempts=1); URL built from get_config(), none typed. pl_daily stage 1 gained nb_weather_forecast (51 to 56 activities) and nb_bronze_json now loads weather_forecast; dev pl_daily green (bronze_weather 3 forecast rows, silver forecast 48 hours).

#### T028 · Unit tests for the HTTP helper and the path builders
- **Story:** US011
- **ADO:** #50
- **Owner:** Claude builds
- **Estimate:** 45 min
- **Sprint:** 6
- **Depends on:** T016, T027
- **DP-700:** 3.2
- **Status:** done
- **Read first:** docs/conventions.md §4
**Version 1.1 (ADR-029).** Not in version 1.0; built after T080, and only if the trial still has days left. Its test file joins the `tests` job of the CI workflow with no change to the workflow (T075).
**Do**
1. `tests/test_http.py` with a fake session: success first time; 503 then success (2 attempts); 404 (no retry, raises); five 503s (raises after 5); timeout then success. Backoff sleeps patched to zero.
2. Run locally (Claude's workspace).
**Acceptance**
- [x] Five tests pass; none makes a real network call.
**Result:** Wed Dec 9, 2026: tests/test_http.py, 35 tests on a FakeSession with sockets blocked: the five card cases (200 first try, 429 then 200, 503 exhausted, 404 not retried, connection error then 200) plus Retry-After, jitter bounds, non-https refused and non-JSON body. No real network call.

## FT09 · Bronze tables

### US012 · Raw files become queryable bronze tables with lineage
As a data engineer, I want every landed file turned into bronze rows exactly once, so that silver reads tables, not folders, and every row says where it came from.
- Bronze tables match the contract; re-runs add nothing.

#### T029 · `nb_bronze_load_json` with Structured Streaming `availableNow`
- **Story:** US012
- **ADO:** #53
- **Owner:** Claude builds
- **Estimate:** 75 min
- **Sprint:** 4
- **Depends on:** T017, T024
- **DP-700:** 2.1, 2.3
- **Status:** done
- **Read first:** docs/decisions.md ADR-008, docs/data-contracts.md §1–2, docs/risks.md R5
**Pass B (ADR-029).** Built and proved here on `weather_archive` only, the one JSON source that lands files in pass B. The code stays general over `source_ids`. The two GBFS sources go through it in T025 (pass C) and `weather_forecast` in T027 (version 1.1).
**Do**
1. Parameter `source_ids` (comma list, default all four JSON sources), `run_id`.
2. For each source: `readStream` text, `wholetext`, path `Files/bronze/<source_id>/*/*/*.json`, add `_metadata.file_path` as `_source_file`; in `foreachBatch`, parse `_ingest_date` and `_run_id` from the path with `parse_landing_path`, pull the envelope fields with `get_json_object`, append to `bronze_weather` or `bronze_gbfs`.
3. Checkpoint `Files/_checkpoints/<source_id>/`; `trigger(availableNow=True)`; `awaitTermination()`.
4. Exit payload with rows written per source.
5. Run with `source_ids` = `weather_archive`, then run again with no new files.
6. *(Added Dec 3, ADR-032.)* The first code cell sets `lh_bronze` as the default lakehouse by name with `%%configure`; nothing is attached in the Explorer, so no lakehouse or workspace id reaches Git.
**Acceptance**
- [x] `bronze_weather` matches the contract's columns and types (`bronze_gbfs` is checked in T025).
- [x] Second run writes 0 rows.
- [x] Row count equals the number of landed files per source.
**Result:** nb_bronze_load_json in dev (built by Claude, cells uploaded through the Fabric items API from a scratch notebook because typed code gets re-indented): readStream text/wholetext over Files/bronze/<source>/*/*/*.json, foreachBatch parses lineage with parse_landing_path and appends with txnAppId/txnVersion, checkpoint per source, availableNow; bronze_weather created by DDL with the contract types and NOT NULLs, partitioned by _ingest_date. Run 1 (default source_ids; the three other sources have no folder yet and report 0): 14 rows = 14 landed files (runs 1, 9, 2, 2), schema = contract, 0 bad envelopes; run 2: 0 rows; run 3 after ADR-032 (lakehouse by name, no Explorer attachment): 0 rows. Workspace commits 930b82a, 99627c8 (ids out of the Git file), 7c1db59 (unused import found by the CI notebook lint). _source_file carries ids, not names. Not run: source_ids=weather_archive alone, a pipeline Notebook activity.

#### T030 · `nb_bronze_load_trips`
- **Story:** US012
- **ADO:** #54
- **Owner:** Claude builds
- **Estimate:** 60 min
- **Sprint:** 5
- **Depends on:** T026
- **DP-700:** 2.1, 2.2
- **Status:** done
- **Read first:** docs/data-contracts.md §2 (bronze_trips), docs/sources.md §4
**Do**
1. Parameters `trip_month`, `run_id`.
2. Read all CSVs under `Files/bronze/trips/month=<trip_month>/` (recursive) with an explicit all-string schema of the 13 columns, `header=true`; add `trip_month`, lineage columns.
   - Built (T030, Dec 5, 2026): `recursiveFileLookup` with `pathGlobFilter *.csv`; `enforceSchema false`, so Spark compares every file's header with the 13 names by position and fails the read on a changed format (proved locally on a renamed column; a bare `count()` prunes the columns and skips the check, the write does not); `escape '"'` for RFC 4180 doubled quotes (a quoted comma and a doubled quote read back exactly in a local test); row-level problems are not rejected in bronze (PERMISSIVE). `trip_month` is checked as `YYYYMM` with a month 01-12 before it reaches a path or the predicate. `_source_file` from `_metadata.file_path`; `_run_id` and `_ingest_ts` from `nb_lib_common.add_lineage_columns`. A missing month folder, or a folder with no CSV, raises before the write, because an empty frame with `replaceWhere` would wipe the month. The table is created first from contract DDL (`NOT NULL` on `trip_month` and the lineage columns, partitioned by `trip_month`).
3. Write `bronze_trips` partitioned by `trip_month` with `mode("overwrite").option("replaceWhere", "trip_month = '<m>'")`.
4. Exit payload with rows written.
   - Built (T030): rows written come from the Delta history of this write (`numOutputRows`), after checking that the last commit is a WRITE whose predicate names the month; rows read = rows written, rejected 0, watermark null, the file count and table version in `message`. Written as its Git file, tested on a local Spark 4.1.1 for the read (no Delta jars locally), created with the Fabric REST API from a scratch notebook; Fabric's commit (`77d92aa`) is byte-identical to the tested file. Empty markdown lines must be `# ` with the space: without it Fabric read the header cell back changed, so the definition was sent again.
**Acceptance**
- [x] `bronze_trips` has the 2026-04 rows; the count equals the sum of CSV lines minus headers (checked once with a file-level count).
- [x] Re-running gives the same count; `DESCRIBE HISTORY` shows an overwrite of one partition only.
**Result:** nb_bronze_load_trips in dev (workspace commit 77d92aa): 202604 = 3,860,371 rows = 3,860,375 CSV lines minus 4 headers, per file equal; rerun in a fresh session 3,860,371 again; DESCRIBE HISTORY v1 and v2 are WRITE Overwrite with predicate trip_month = '202604' only, v2 removed v1's 3 files

#### T031 · Prove bronze is idempotent
- **Story:** US012
- **ADO:** #55
- **Owner:** Claude builds
- **Estimate:** 30 min
- **Sprint:** 5
- **Depends on:** T025, T029, T030
- **DP-700:** 2.1
- **Status:** done
- **Read first:** docs/architecture.md §7
**Do**
1. Note bronze counts per table and source.
2. Run `pl_ingest_gbfs_reference`, `nb_bronze_load_json` (twice), `nb_bronze_load_trips` for 202604.
   - Done (T031, Dec 5, 2026): the pipeline through the Fabric Jobs API from a scratch notebook; each notebook by Run all with its defaults (`source_ids` all four, `trip_month` 202604), one Spark session at a time because the F4 allows one (a Run all started within about 30 s of stopping the previous session was refused with TooManyRequestsForCapacity and started on retry). Counts per JSON source compare the files matching the loader's glob `Files/bronze/<source>/*/*/*.json` with the distinct `_source_file` values in the table, both ways.
3. Note counts again: JSON tables grow by exactly the new files; trips unchanged.
4. Claude writes the before/after table into the Result line and the explained notes.
**Acceptance**
- [x] The counts behave exactly as step 3 says.
**Result:** Bronze reruns add nothing (dev, Dec 5): pl_ingest_gbfs_reference landed 2 GBFS files; nb_bronze_load_json run 1 wrote 2 rows (one per new file), run 2 wrote 0 and made no Delta version; nb_bronze_load_trips 202604 again 3,860,371 rows (v3 Overwrite, predicate trip_month = '202604'). Before -> after: weather_archive 32 -> 32 (32 files), weather_forecast 0 -> 0 (none landed in dev), gbfs_station_information 3 -> 4 (4 files), gbfs_system_regions 2 -> 3 (3 files), bronze_trips 202604 3,860,371 -> 3,860,371; after the runs 0 files not loaded and 0 rows without a file
