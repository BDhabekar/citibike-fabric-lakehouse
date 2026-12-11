# Data contracts

Every table the project creates, with its grain (what one row is), key, columns and checks. A notebook or procedure that writes a table must produce exactly these columns with these types. Adding, renaming or retyping a column is a change-control decision (`docs/architecture.md` §10).

Type notation: Spark types for lakehouse tables, T-SQL types for the warehouse, KQL types for the Eventhouse. Columns starting with `_` are lineage columns, added by the pipeline rather than taken from the source.

---

## 1. Landing files (`lh_bronze` → Files)

| source_id | Path | Written by |
|---|---|---|
| `weather_archive` | `Files/bronze/weather_archive/ingest_date=YYYY-MM-DD/run_id=<run_id>/weather_archive_<start>_<end>.json` | `pl_ingest_weather_archive` |
| `weather_forecast` | `Files/bronze/weather_forecast/ingest_date=YYYY-MM-DD/run_id=<run_id>/weather_forecast_<yyyyMMddHHmmss>.json` | `nb_ingest_weather_forecast` |
| `gbfs_station_information` | `Files/bronze/gbfs_station_information/ingest_date=YYYY-MM-DD/run_id=<run_id>/station_information.json` | `pl_ingest_gbfs_reference` |
| `gbfs_system_regions` | `Files/bronze/gbfs_system_regions/ingest_date=YYYY-MM-DD/run_id=<run_id>/system_regions.json` | `pl_ingest_gbfs_reference` |
| `trips` | `Files/bronze/trips/month=YYYYMM/` (the CSVs from the zip) | `pl_ingest_trips_month` |
| trips staging | `Files/bronze/_staging/trips/month=YYYYMM/<YYYYMM>-citibike-tripdata.zip` (the zip as downloaded; ADR-027) | `pl_ingest_trips_month` |
| seed | `Files/seed/wmo_weather_codes.csv` | uploaded once from `seed/` in this repo |
| checkpoints | `Files/_checkpoints/<source_id>/` | `nb_bronze_load_json` |

`ingest_date` is the UTC date of the run. `run_id` is the pipeline run id (`@pipeline().RunId`), or `manual-<yyyyMMddHHmmss>` for a hand run. A trip month folder is the only landing path a pipeline may delete, and only its own month, just before re-copying it. The staged zip is never deleted: a rerun overwrites the same file name.

---

## 2. Bronze tables (`lh_bronze` → Tables)

### `bronze_weather`
**Grain:** one row per landed weather file. **Key:** `_source_file`. **Partition:** `_ingest_date`.

| Column | Type | Null | Notes |
|---|---|---|---|
| `source_id` | string | no | `weather_archive` or `weather_forecast` |
| `payload` | string | no | the whole file, untouched |
| `latitude` | double | yes | parsed from payload |
| `longitude` | double | yes | |
| `utc_offset_seconds` | int | yes | must be 0 (requests use `timezone=GMT`) |
| `_source_file` | string | no | full OneLake path as Spark reports it (`_metadata.file_path`): `abfss://<workspace id>@onelake.dfs.fabric.microsoft.com/<lakehouse id>/Files/...`, with ids, not names (seen in T029) |
| `_ingest_date` | date | no | from the folder name |
| `_run_id` | string | no | from the folder name |
| `_ingest_ts` | timestamp | no | when bronze loaded it (UTC) |

### `bronze_gbfs`
**Grain:** one row per landed GBFS file. **Key:** `_source_file`. **Partition:** `_ingest_date`.

| Column | Type | Null | Notes |
|---|---|---|---|
| `source_id` | string | no | `gbfs_station_information` or `gbfs_system_regions` |
| `feed_last_updated` | long | yes | envelope `last_updated` (Unix seconds) |
| `feed_ttl` | int | yes | |
| `feed_version` | string | yes | |
| `payload` | string | no | |
| `_source_file`, `_ingest_date`, `_run_id`, `_ingest_ts` | as above | no | |

### `bronze_trips`
**Grain:** one row per CSV line. **Key:** none enforced in bronze (duplicates are a silver concern). **Partition:** `trip_month`.

| Column | Type | Null | Notes |
|---|---|---|---|
| the 13 source columns (`ride_id` … `member_casual`) | string | yes | read as text, exactly as in the CSV |
| `trip_month` | string | no | `YYYYMM`, from the folder |
| `_source_file` | string | no | |
| `_ingest_ts` | timestamp | no | |
| `_run_id` | string | no | |

Reload rule: `replaceWhere trip_month = '<month>'`.

---

## 3. Silver tables (`lh_silver` → Tables)

### `weather_hourly`
**Grain:** one row per UTC hour. **Key:** `hour_utc`. **Partition:** none (about 9,000 rows a year).

| Column | Type | Null | Notes |
|---|---|---|---|
| `hour_utc` | timestamp | no | |
| `hour_local` | timestamp | no | New York local, from `from_utc_timestamp` |
| `temperature_c` | double | yes | `temperature_2m` |
| `apparent_temperature_c` | double | yes | |
| `relative_humidity_pct` | int | yes | |
| `precipitation_mm` | double | yes | |
| `rain_mm` | double | yes | |
| `snowfall_cm` | double | yes | |
| `cloud_cover_pct` | int | yes | |
| `wind_speed_kmh` | double | yes | |
| `weather_code` | int | yes | WMO code |
| `data_kind` | string | no | `archive` or `forecast` |
| `source_priority` | int | no | 1 archive, 2 forecast (lower wins) |
| `generated_at_utc` | timestamp | no | when the source file was fetched (from `_ingest_ts` of its bronze row) |
| `_source_file` | string | no | |
| `_updated_ts` | timestamp | no | |

**Upsert rule (ADR-018):** match on `hour_utc`. Update when the incoming priority is lower, or the same priority and newer `generated_at_utc`. Archive rows whose measured values are all `null` are dropped before the merge, never merged.
**Checks:** `hour_utc` unique (error); `temperature_c` between -40 and 50 when present (error → quarantine); `precipitation_mm >= 0` (error → quarantine); no gap of more than 2 hours inside the archive range (warn).

Decided and built in T035 (Dec 4, 2026), where the rule above is silent. `nb_silver_weather_hourly` reads only the `bronze_weather` rows whose `_ingest_ts` is later than the newest `generated_at_utc` already in the table, so the table is its own watermark and no state is kept anywhere else (bronze stamps every file of one load with the same `_ingest_ts`, and the notebook reads everything past the watermark in one go). A file that adds nothing is read again next run, which writes nothing. The three row rules (`hour_present`, error, 0%; `temperature_in_range` and `precipitation_not_negative`, error, `dq_max_reject_pct`) run on every candidate hour before the best row per hour is chosen, so a bad value in one file does not hide a good value for the same hour in another. A bad row goes to `quarantine_weather` once: a row already there for the same `_source_file` and `hour_utc` is not written again. The best row per hour is the lowest `source_priority`, then the newest `generated_at_utc`, then the larger `_source_file`, so the choice is the same on every run. `hour_unique` (error, 0%) and the gap rule (`archive_gap_at_most_2h`, warn: more than 2 missing hours between two archive rows) are checked over the whole table after the MERGE. Rows written are `numTargetRowsInserted` + `numTargetRowsUpdated` from the MERGE's Delta history.

### `region`
**Grain:** one row per region. **Key:** `region_id`. Rebuilt from the newest snapshot each run.

| Column | Type | Null |
|---|---|---|
| `region_id` | string | no |
| `region_name` | string | no |
| `feed_last_updated_utc` | timestamp | no |
| `_updated_ts` | timestamp | no |

Decided and built in T037 (Dec 5, 2026), where the rule above is silent. Every region in the feed is kept, with or without stations (ADR-037). The newest snapshot is the `gbfs_system_regions` row of `bronze_gbfs` with the latest `feed_last_updated`, then the latest `_ingest_ts`, then the larger `_source_file` (two files of one bronze load share `_ingest_ts`). `data.regions[]` is read with an explicit schema (`region_id` and `name` as text; other fields ignored), and `feed_last_updated_utc` is the envelope's `last_updated`. Four error rules run on the whole snapshot before the write, all at 0%: `region_id_present`, `region_name_present` (not null, not blank), `feed_last_updated_present`, `region_id_unique`. A failure, a missing file or a file with no regions stops the run and leaves the table as it was; there is no region quarantine, because a dimension of seven rows is not published with a hole in it. The table is replaced with `INSERT OVERWRITE` in one commit, or not written at all when it already holds the same snapshot, and the notebook then refreshes `lh_silver`'s SQL analytics endpoint (ADR-036).

### `station_scd2`
**Grain:** one row per version of a station. **Key:** `station_version_key`. **Business key:** `station_id` + `valid_from_utc`.

| Column | Type | Null | Notes |
|---|---|---|---|
| `station_version_key` | long | no | `xxhash64(station_id, valid_from_utc)` (ADR-010) |
| `station_id` | string | no | GBFS id |
| `short_name` | string | yes | the id trip files use |
| `station_name` | string | no | |
| `region_id` | string | yes | |
| `capacity` | int | yes | |
| `latitude` | double | no | rounded to 6 decimals |
| `longitude` | double | no | rounded to 6 decimals |
| `attr_hash` | string | no | `sha2` over the six tracked attributes, nulls as empty strings, joined with a separator |
| `valid_from_utc` | timestamp | no | `1900-01-01 00:00:00` for a station's first version (ADR-028); snapshot `last_updated` for every later version |
| `valid_to_utc` | timestamp | no | `9999-12-31 00:00:00` while current |
| `is_current` | boolean | no | |
| `_source_file` | string | no | file that opened the version |
| `_updated_ts` | timestamp | no | |

**Rules (ADR-011, ADR-028):** new station (no earlier version of that `station_id`) → insert a version valid from `1900-01-01 00:00:00`; changed hash → close the current version at the new snapshot time and insert a version; station missing from a snapshot → close it; re-processing a snapshot already applied changes nothing; snapshots are applied oldest first.
**Checks:** one current row per `station_id` (error); no overlapping validity windows per `station_id` (error); `valid_from_utc < valid_to_utc` (error). Built in T039 (Dec 6, 2026) as `at_most_one_current_per_station`, because a station closed as missing has no current row (ADR-011); the snapshot itself is checked first (`STATION_SNAPSHOT_RULES`: id present and unique, name present, coordinates in range, capacity valid) and one failure rejects the file. The table is its own watermark: `nb_silver_station_scd2` reads the `station_information` files whose feed `last_updated` is later than the latest version boundary.

### `trips`
**Grain:** one row per ride. **Key:** `ride_id`. **Partition:** `trip_month`.

| Column | Type | Null | Notes |
|---|---|---|---|
| `ride_id` | string | no | |
| `rideable_type` | string | no | e.g. `classic_bike`, `electric_bike` |
| `member_type` | string | no | `member` or `casual` (from `member_casual`) |
| `started_at_local` | timestamp | no | as in the CSV |
| `ended_at_local` | timestamp | no | |
| `started_at_utc` | timestamp | no | `to_utc_timestamp(started_at_local, 'America/New_York')` |
| `ended_at_utc` | timestamp | no | |
| `start_hour_utc` | timestamp | no | `date_trunc('hour', started_at_utc)`, joins to weather |
| `trip_date_local` | date | no | |
| `start_hour_local` | int | no | 0–23 |
| `duration_sec` | int | no | |
| `start_station_short_name` | string | yes | |
| `end_station_short_name` | string | yes | |
| `start_station_name` | string | yes | |
| `end_station_name` | string | yes | |
| `start_lat`, `start_lng`, `end_lat`, `end_lng` | double | yes | |
| `is_round_trip` | boolean | no | start and end short names equal and not null |
| `has_end_station` | boolean | no | |
| `trip_month` | string | no | `YYYYMM` |
| `_source_file` | string | no | |
| `_updated_ts` | timestamp | no | |

**Dedup:** one row per `ride_id`; if a `ride_id` repeats within a month, keep the row from the lexically last `_source_file` and count the drop.
**Checks → quarantine (error):** `ride_id` null; `started_at` or `ended_at` not parseable; `ended_at < started_at`; `duration_sec` outside 60–86,400; `member_casual` not in (`member`, `casual`). **Warn only:** `rideable_type` not in the known list; start station empty; start and end coordinates identical while the station names differ (`same_point_same_station`, T080). Built in T041 (Dec 6, 2026) as `trip_rules` in `nb_lib_common`: `ride_id` at 0%, the other error rules each up to `dq_max_reject_pct`; times parsed as `yyyy-MM-dd HH:mm:ss[.SSS]` (whole seconds accepted); blank text is null; a repeated `ride_id` keeps the lexically last `_source_file`. April 2026: 766 of 3,860,371 quarantined, all for duration. Station conformance (T043): 97.434% of April's named start stations match a version valid at the start time; the rest are stations gone before the first snapshot and become `-1` in gold.
**Reload rule:** `replaceWhere trip_month = '<month>'`.

### `station_status_hourly`
**Grain:** one row per station per UTC hour. **Key:** `station_id` + `hour_utc`. **Partition:** `status_date_utc`.

| Column | Type | Null | Notes |
|---|---|---|---|
| `station_id` | string | no | |
| `hour_utc` | timestamp | no | |
| `status_date_utc` | date | no | partition column |
| `hour_local` | timestamp | no | |
| `samples` | int | no | distinct minutes with at least one reading |
| `avg_bikes_available` | double | no | |
| `min_bikes_available` | int | no | |
| `max_bikes_available` | int | no | |
| `avg_ebikes_available` | double | no | |
| `avg_docks_available` | double | no | |
| `minutes_empty` | int | no | distinct minutes with `num_bikes_available = 0` and the station renting |
| `minutes_full` | int | no | distinct minutes with `num_docks_available = 0` and the station returning |
| `minutes_not_renting` | int | no | distinct minutes with `is_renting = false` |
| `_updated_ts` | timestamp | no | |

**Incremental rule:** recompute every hour from (watermark − 2 hours) up to the last complete hour, then MERGE on the key. The 2-hour overlap absorbs late events.
**Checks:** key unique (error); `samples` between 1 and 60 (error); `minutes_empty <= samples` (error).

### `kql_station_status` (OneLake shortcut, read only)
The Eventhouse table `station_status` exposed through OneLake availability (ADR-019). Same columns as §4 below.

### Quarantine tables
`quarantine_trips` and `quarantine_weather`: the columns of the row as it arrived (strings), plus `dq_rule` (string), `dq_reason` (string), `_run_id` (string), `_quarantined_ts` (timestamp). Append only. Written by `write_quarantine` in `nb_lib_common` (T032): structs, arrays and maps arrive as JSON text; `_run_id` is the run that quarantined the row, so an arriving `_run_id` (the bronze lineage column on trips) is kept as `_source_run_id`; a run with no bad rows writes nothing; `mergeSchema` is on, so a new source column does not fail the run. `dq_rule` is the first error rule in the notebook's list that the row fails.

---

## 4. Eventhouse `eh_citibike` → KQL database `kqldb_citibike`

### `station_status_raw`
**Grain:** one row per event from the Eventstream (shape fixed by spike T013). Retention 3 days; caching 1 day.

| Column | Type |
|---|---|
| `payload` | dynamic |
| `ingest_time` | datetime (`ingestion_time()` at the update policy) |

The Eventstream writes each event whole into `payload` through the JSON mapping `station_status_raw_json` (`$` → `payload`); `ingest_time` stays empty here and the update policy stamps the typed row with `ingestion_time()` (T045). The Eventstream's data connection `dc_es_station_status` uses that mapping (T046); with streaming ingestion, `ingestion_time()` filled `ingest_time` on every typed row (0 empty in the first 17,633).

### `station_status`
**Grain:** one row per station per poll. Retention 30 days; caching 7 days. Filled by the update policy `fn_parse_station_status()` from `station_status_raw` (no `mv-expand`: one event is one station, as T013 found). The update policy is not transactional: Kusto refuses `ingestion_time()` in a transactional update policy on a table that takes streaming ingestion, which an Eventhouse table does by default (T045, Dec 2, 2026). Flags arrive as `0/1`; the function also accepts `true/false`.

| Column | Type |
|---|---|
| `station_id` | string |
| `num_bikes_available` | int |
| `num_ebikes_available` | int |
| `num_bikes_disabled` | int |
| `num_docks_available` | int |
| `num_docks_disabled` | int |
| `is_installed` | bool |
| `is_renting` | bool |
| `is_returning` | bool |
| `last_reported` | datetime (from Unix seconds) |
| `poll_time` | datetime (feed `last_updated` when present, else `ingest_time`) |
| `ingest_time` | datetime |

### Other KQL objects
- `mv_station_status_latest`: materialized view, `arg_max(poll_time, *) by station_id`, folder `stream`. Built in T047 (Dec 2, 2026) with `backfill = true` from `kql/002_mv_station_status_latest.kql`; it returned 2,519 rows for 2,519 distinct stations, the same count as `station_status`. Fabric writes it to `DatabaseSchema.kql` without the backfill flag, which only matters at creation.
- `kqs_citibike`: KQL queryset on `kqldb_citibike` with six saved tabs (T047): `q1_empty_now`, `q2_bikes_citywide_5m` (tumbling), `q3_station_min_15m_sliding` (sliding), `q4_stale_stations`, `q5_top10_empty_today`, `q6_polls_per_minute`. A readable copy is `kql/003_queryset_kqs_citibike.kql`. In the latest state the station feed gives uninstalled stations a `last_reported` of `1970-01-02` (Unix 86400), so they sit at the top of the stale list; T048 or the dashboard filters on `is_installed` where that matters.
- `fn_stations_empty_now()`: stations with zero bikes, renting, in the latest state, with names from the shortcut to silver.
- `fn_rush_hour_empty_15m()`: stations whose last 15 one-minute samples all had zero bikes, between 07:00–10:00 or 16:00–19:00 New York time on weekdays. This is what Activator watches.
- `station_scd2_sc`: OneLake shortcut to `lh_silver.station_scd2` with query acceleration (T048).

---

## 5. Warehouse `wh_gold`

The DDL of T054 creates every table in this section. Version 1.0 loads all of them except the three marked *version 1.1* below, which stay empty until then (ADR-029).

Types follow the Fabric Warehouse rules: `varchar` (no `nvarchar`), `datetime2(6)` (no `datetime`), `int`/`smallint`/`bigint`, `bit`, `decimal`, `float`, `date`. Primary keys are declared `NOT ENFORCED` and are checked by `dq.usp_run_checks`. T054 checks the type list against the Microsoft page before the DDL runs.

### Schema `ctl` (control)
- **`ctl.source_config`**: one row per source. `source_id varchar(50)`, `source_kind varchar(20)` (`rest_pipeline`, `rest_notebook`, `http_file`, `stream`), `base_url_variable varchar(100)` (the name of the variable in `vl_citibike`), `relative_url varchar(400)`, `landing_folder varchar(200)`, `load_pattern varchar(20)` (`incremental`, `snapshot`, `monthly`, `stream`), `is_enabled bit`, `notes varchar(400)`.
- **`ctl.watermark`**: `source_id varchar(50)`, `watermark_value varchar(50)` (ISO date or `YYYYMM`), `updated_at_utc datetime2(6)`, `updated_by_run_id varchar(64)`.
- **`ctl.run_log`**: one row per pipeline step. `run_id varchar(64)`, `parent_run_id varchar(64)`, `pipeline_name varchar(100)`, `step_name varchar(100)`, `environment varchar(10)`, `status varchar(20)` (`started`, `succeeded`, `failed`), `rows_read bigint`, `rows_written bigint`, `rows_rejected bigint`, `started_at_utc datetime2(6)`, `ended_at_utc datetime2(6)`, `error_message varchar(4000)`, `details_json varchar(8000)`.
- **`ctl.dq_result`**: one row per rule per run. Gold checks come from `dq.usp_run_checks`; since T080 the silver and bronze rule results a notebook returns in its exit JSON are written by `ctl.usp_run_end` (layer from the step name). `run_id varchar(64)`, `layer varchar(10)`, `table_name varchar(100)`, `rule_name varchar(100)`, `severity varchar(10)` (`error`, `warn`), `rows_checked bigint`, `rows_failed bigint`, `fail_pct decimal(9,4)`, `threshold_pct decimal(9,4)`, `passed bit`, `checked_at_utc datetime2(6)`.

Decided and built in T020 (Nov 3, 2026), where the list above is silent: primary keys, NOT ENFORCED, on `ctl.source_config(source_id)` and `ctl.watermark(source_id)` only (`run_log` and `dq_result` are append-only logs with no key). NOT NULL on `source_config` (`source_id`, `source_kind`, `load_pattern`, `is_enabled`), `watermark` (`source_id`, `watermark_value`, `updated_at_utc`), `run_log` (`run_id`, `pipeline_name`, `step_name`, `environment`, `status`, `started_at_utc`) and `dq_result` (`run_id`, `layer`, `table_name`, `rule_name`, `severity`, `passed`, `checked_at_utc`); every other column is nullable. Seeded rows are in `sql/ctl/002_usp_seed_config.sql`: `landing_folder` carries the `Files/` prefix as in section 1, `relative_url` is the suffix against the variable named in `base_url_variable`, and `weather_forecast` is `incremental` (not `snapshot`) so that a lookup on `load_pattern = 'snapshot'` returns only the two GBFS feeds.

Decided and built in T021 (Nov 3, 2026), where the list above is silent: each procedure is its own file in `sql/ctl/` (`003` to `007`). `usp_run_start` accepts only `dev`, `test` or `prod` as environment and stores an empty `parent_run_id` as NULL. `usp_run_end` closes the newest still-open row for the run id and step name, fails with 50023 when there is none, and on a failed step moves non-JSON details into `error_message`; counts are read from `$.rows_read`, `$.rows_written` and `$.rows_rejected`, and the JSON has to fit in 8,000 characters. `usp_watermark_set` inserts or updates in one transaction, refuses a source that is not in `ctl.source_config`, accepts an ISO date or `YYYYMM`, and overwrites even with an older value. `usp_weather_windows` returns `start_date` and `end_date` as text `YYYY-MM-DD`; `usp_month_list` returns one column, `trip_month`, as `YYYYMM` text. Both lists are built from a numbers list (no recursive CTE) and refuse ranges over 1,000 months. Error numbers 50010 to 50052 are listed in the file headers. Because a Warehouse UPDATE conflicts with any other UPDATE on the same table (error 24556), the pipeline activities that call `usp_run_end` and `usp_watermark_set` retry.

### Schema `dim`
- **`dim.date`**: grain one row per calendar date, 2026-01-01 to 2027-12-31. `date_key int` (yyyymmdd), `date date`, `year smallint`, `quarter smallint`, `month smallint`, `month_name varchar(10)`, `day_of_month smallint`, `day_of_week smallint` (1 = Monday), `day_name varchar(10)`, `iso_week smallint`, `is_weekend bit`, `month_start date`.
- **`dim.weather_code`**: grain one row per WMO code. `weather_code int`, `description varchar(100)`, `category varchar(30)` (`clear`, `cloudy`, `fog`, `drizzle`, `rain`, `snow`, `thunderstorm`). Loaded by Dataflow Gen2 `df_weather_codes`. *Version 1.1 (T056).*
- **`dim.weather_hour`**: grain one row per UTC hour. All columns of silver `weather_hourly` except lineage, plus `date_key_local int`, `hour_of_day_local smallint`, `is_wet_hour bit` (`precipitation_mm >= 0.2`). Built in T058 (Dec 4, 2026): `gold.usp_load_dim_weather_hour` loads the half-open window `@from_utc <= hour_utc < @to_utc` from `lh_silver.dbo.weather_hourly`; the two local columns come from silver's `hour_local`; an hour with no precipitation value is not wet.
- **`dim.region`**: `region_id varchar(20)`, `region_name varchar(100)`. Includes the unknown member `('-1', 'Unknown')`.
- **`dim.station`**: grain one row per station version. All columns of silver `station_scd2` except `attr_hash` and lineage. Includes the unknown member `station_version_key = -1`. Built in T057 (Dec 6, 2026) with `dim.region`: `gold.usp_load_dim_region` and `gold.usp_load_dim_station` rebuild the whole table in one transaction and refuse an empty silver source (50130, 50131); the unknown station is `('-1', 'Unknown')` in region `-1`, coordinates 0, valid 1900-01-01 to 9999-12-31.

### Schema `fact`
- **`fact.trip`**: grain one row per ride. `ride_id varchar(40)`, `trip_date_key int` (local date), `start_hour_utc datetime2(6)`, `start_hour_local smallint`, `start_station_version_key bigint`, `end_station_version_key bigint`, `start_region_id varchar(20)`, `rideable_type varchar(20)`, `member_type varchar(10)`, `duration_sec int`, `is_round_trip bit`, `has_end_station bit`, `started_at_utc datetime2(6)`, `ended_at_utc datetime2(6)`, `trip_month char(6)`, `load_run_id varchar(64)`. Station keys are looked up "as of" `started_at_utc` against the SCD2 validity window, by short name; no match gives `-1`. Built in T059 (Dec 6, 2026): `gold.usp_load_fact_trip @trip_month, @run_id`; the end station is looked up as of the start time too; when two stations share a short name in the window, the current version (then the lower key) wins, so a ride is never doubled; `start_region_id` is `-1` when the start version has no region.
- **`fact.station_hour`** (*version 1.1, T060; its silver source `station_status_hourly` and the shortcut `kql_station_status` in §3 wait with it*): grain one row per station per UTC hour. `station_id varchar(64)`, `station_version_key bigint` (as of the hour), `region_id varchar(20)`, `hour_utc datetime2(6)`, `date_key_local int`, `hour_of_day_local smallint`, `is_weekday bit`, `samples int`, `avg_bikes_available decimal(9,2)`, `min_bikes_available int`, `avg_docks_available decimal(9,2)`, `minutes_empty int`, `minutes_full int`, `minutes_not_renting int`, `load_run_id varchar(64)`.

### Schema `rpt` (views for people and the report)
- `rpt.v_trip_daily_weather` (pass C, T059): one row per local date: trips, member trips, casual trips, average duration in minutes, average temperature, total precipitation, wet hours.
- `rpt.v_station_rush_empty` (*version 1.1, T060*): one row per station: weekday rush-hour minutes empty over the last 14 days of data, rank within region.
- `rpt.v_pipeline_health` (pass B, T061): one row per run: duration, status, rows, failed checks.

Reviewed in T063 (Dec 11, 2026), no change: in dev the three views run in 0.14 to 0.34 s warm (`fact.trip` 3.86 million rows). Result set caching cannot serve them (row-level security on both facts, `RANK() OVER`, `ctl.run_log` under the 100,000-row minimum); statistics are automatic; data clustering helps only filtered queries. The change to test first if date-filtered report queries slow down in prod is `CLUSTER BY (trip_date_key)` on `fact.trip`.

### Schema `dq`
- `dq.usp_run_checks @run_id, @scope[, @from_utc, @to_utc]`: runs the gold checks (row reconciliation with silver per month, key uniqueness, orphan keys, unknown-member share), writes `ctl.dq_result`, raises an error when an error-severity check fails. The `daily` scope starts in pass B with the weather checks (T062); the `monthly` scope and the station checks are added in pass C (T065); the station-hour checks in version 1.1 (T060). The optional window (T090, ADR-036) is the one the run loaded; the weather reconciliation fails when that window holds no silver hour while silver has rows.

### Schema `sec`
- `sec.user_region`: `user_principal_name varchar(256)`, `region_id varchar(20)`.
- `sec.fn_region_predicate(@region_id)`: inline table function; anyone with `CONTROL` on the database (workspace Admin, Member, Contributor, so Bharat's account and the pipelines) sees everything, others see the regions mapped to their lower-cased user name (T072, ADR-013). Role `region_analyst`, grants, mask and policy: `sql/security/001_security.sql`; enrol and remove: `sql/security/002_sec_procedures.sql`.
- Security policy `sec.rls_region` on `fact.trip` (`start_region_id`) and `fact.station_hour` (`region_id`). Version 1.0 puts it on `fact.trip` (T072); `fact.station_hour` joins the policy when it is loaded (T060, version 1.1).

### Procedures (schema `gold` for loads, `ctl` for logging)
`ctl.usp_run_start`, `ctl.usp_run_end`, `ctl.usp_watermark_set`, `ctl.usp_seed_config`; `gold.usp_load_dim_date`, `gold.usp_load_dim_region`, `gold.usp_load_dim_station`, `gold.usp_load_dim_weather_hour @from_utc, @to_utc`, `gold.usp_load_fact_trip @trip_month`, `gold.usp_load_fact_station_hour @from_utc, @to_utc` (*version 1.1*). Each load deletes its window and inserts it inside one transaction (ADR-017).
