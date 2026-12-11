# EP04 · Real-time intelligence

**Goal.** Live station status every minute in an Eventhouse, a live dashboard, a rush-hour alert, and the same data reused in silver for history.
**Done when.** The dashboard shows stations empty now, Activator has fired a real rush-hour alert, and `station_status_hourly` fills from the stream.

## FT15 · Stream ingestion

### US018 · Live station status in the Eventhouse
As an operations lead, I want every station's status landed every minute, so that empty stations are seen while they are empty.
- `station_status` fills from the Eventstream through an update policy; retention and caching are set.

#### T045 · Eventhouse, KQL database, tables, policies and the update policy
- **Story:** US018
- **ADO:** #83
- **Owner:** Claude builds
- **Estimate:** 45 min
- **Sprint:** 3
- **Depends on:** T019
- **DP-700:** 2.3, 3.3
- **Status:** done
- **Read first:** docs/data-contracts.md §4, docs/risks.md R1 (the event shape from T013)
**Do**
1. Bharat: `ws-citibike-dev` → New item → Eventhouse → `eh_citibike`; rename its database to `kqldb_citibike`. Leave minimum consumption off.
2. Claude writes `kql/001_tables_and_policies.kql`: both tables; retention (raw 3 days, typed 30 days) and caching (raw 1 day, typed 7 days); `fn_parse_station_status()` (no `mv-expand`: T013 found one event per station); the update policy on `station_status`.
3. Bharat runs the script in a KQL queryset as one batch; then `.show table station_status policy update` to confirm.
4. Claude tests the function by ingesting one sample payload inline (`.ingest inline`) and reading `station_status`.
5. Commit the workspace.
**Acceptance**
- [x] Both tables and the update policy exist; the inline sample produces typed rows.
- [x] `kql/001_tables_and_policies.kql` committed.
**Result:** eh_citibike (Capacity Planner Off; the minimum consumption switch is now this) and kqldb_citibike exist in dev, committed from Fabric in bad692f (the database is stored under fabric/eh_citibike.Eventhouse/.children/); kql/001_tables_and_policies.kql made both tables, the JSON mapping station_status_raw_json for T046, retention 3d/30d, caching 1d/7d, fn_parse_station_status() and the update policy, all 9 commands Completed on a rerun; the update policy is non-transactional because Kusto refuses ingestion_time() in a transactional policy on a streaming table; two inline sample events (flags 0/1 and true/false) gave typed rows, then both tables were cleared; ADR-030 proposed for the query URI in the public Git definition.

#### T046 · `es_station_status`: the live poller, built from the runbook
- **Story:** US018
- **ADO:** #84
- **Owner:** Claude builds
- **Estimate:** 45 min
- **Sprint:** 3
- **Depends on:** T013, T045
- **DP-700:** 2.3
- **Status:** done
- **Read first:** docs/decisions.md ADR-007, docs/risks.md R1
**Do**
1. Claude first writes `docs/runbooks/eventstream.md`: every setting of the source (from T013), the destination (Eventhouse `kqldb_citibike`, table `station_status_raw`, direct ingestion, JSON), and how to stop and start it.
2. Bharat builds `es_station_status` by following the runbook word for word, then publishes.
3. After 5 minutes: `station_status_raw | count` and `station_status | summarize dcount(station_id), max(ingest_time)`.
4. Source control will show the Eventstream as not supported or failing to commit; leave it uncommitted (ADR-007) and note what the pane says.
**Acceptance**
- [x] `station_status` grows every minute with about two thousand stations per poll.
- [x] The runbook is enough to rebuild the item with no other help (Bharat says so).
**Result:** es_station_status built by Claude from docs/runbooks/eventstream.md and running in dev: HTTP source (conn_gbfs_station_status, 60 s, /data/stations) to Eventhouse direct ingestion, data connection dc_es_station_status into station_status_raw with the existing mapping station_status_raw_json (the wizard's default would have split events into 13 new columns). 7 polls = 17,633 rows, 2,519 stations each, ingest_time always set, 0 ingestion failures. Source control offers the eventstream as a new item (no 'not supported' message); left uncommitted per ADR-007. Runbook acceptance decided by Claude on Bharat's 'decide yourself', on the strength of the dev build.

#### T047 · Latest-state view and the KQL queryset with windowing
- **Story:** US018
- **ADO:** #85
- **Owner:** Claude builds
- **Estimate:** 60 min
- **Sprint:** 3
- **Depends on:** T046
- **DP-700:** 2.3, 3.3
- **Status:** done
- **Read first:** docs/data-contracts.md §4
**Do**
1. Claude teaches `summarize ... by bin()`, `arg_max`, tumbling and sliding windows, and materialized views on the live table first.
2. Bharat writes `mv_station_status_latest` (`.create materialized-view ... arg_max(poll_time, *) by station_id`) and checks it.
3. Queryset `kqs_citibike` with six saved queries Bharat writes: stations empty now; bikes available city-wide per 5 minutes (tumbling); per-station 15-minute sliding minimum; stations whose `last_reported` is older than 30 minutes (stale); top 10 stations by emptiness today; polls per minute (ingestion health).
4. Commit the workspace.
5. One day after T046 started the stream: open the Capacity Metrics app (Compute page) and read what the Eventstream and the Eventhouse used over 24 hours, in CU-seconds and as a share of the 345,600 CU-seconds an F4 has in a day. Claude writes both numbers into `docs/cost-and-capacity.md` §5 and under ADR-023. This is the measurement ADR-023 and ADR-029 left open.
**Acceptance**
- [x] The materialized view returns one row per station.
- [x] Six saved queries run and are committed.
- [x] The 24-hour capacity reading of the stream is in `docs/cost-and-capacity.md` §5 (if the stream is less than a day old, the card stays open until it can be read).
**Result:** mv_station_status_latest (one row per station, 2,519) and kqs_citibike with six saved queries in dev, committed from Fabric (fd58b16, b8144de); 24-hour reading on the F4 from the Capacity Metrics TimePoint Detail page: Eventstream 79,608 CU-s (23.0%), Eventhouse UpTime 200,460 CU-s (58.0%), together 81.0% of 345,600, no throttling; two stream paths (dev and prod) would not fit, recorded in docs/cost-and-capacity.md section 5 and ADR-023.

## FT16 · Hot path for operations

### US019 · A live view and an alert
As an operations lead, I want a live dashboard and an alert when a station stays empty at rush hour, so that a rebalancing van can be sent.
- The dashboard shows names, not ids; the alert fires on real data.

#### T048 · Station names in KQL through a shortcut with query acceleration
- **Story:** US019
- **ADO:** #88
- **Owner:** Claude builds
- **Estimate:** 45 min
- **Sprint:** 5
- **Depends on:** T039, T047
- **DP-700:** 2.3, 2.2
- **Status:** done
- **Read first:** docs/decisions.md ADR-019, docs/data-contracts.md §4
**Before starting (Dec 3, 2026).** The dev Eventstream `es_station_status` was stopped after T047's capacity reading. Start it first (`docs/runbooks/eventstream.md`, Stop and start) and leave it on through T049; T050 stops it.
**Do**
1. Claude explains native tables, OneLake shortcuts and query acceleration in Real-Time Intelligence, and when each fits.
2. In `kqldb_citibike`: New → OneLake shortcut → `lh_silver` → table `station_scd2`, name `station_scd2_sc`, query acceleration **on**.
3. Bharat writes `fn_stations_empty_now()` joining `mv_station_status_latest` to current versions from the shortcut, and `fn_rush_hour_empty_15m()` as defined in the contract.
4. Compare one query's time with acceleration on vs a second shortcut without it (then delete the second).
**Acceptance**
- [x] Both functions return station names.
- [x] The accelerated vs plain timing is in the Result line.
**Result:** Built in dev by Claude: accelerated OneLake shortcut station_scd2_sc (made in the KQL UI; a REST-made shortcut never shows up as a KQL external table), kql/004 policy (Hot 365 days, 100% accelerated), fn_stations_empty_now and fn_rush_hour_empty_15m. Names: 213 of 213 empty-now stations named; the rush-hour copy without the hour filter returned 168 of 168 named. Timing, 5 runs each of one join: plain external table median 0.492 s, accelerated 0.372 s (about 24% faster on 2,524 rows). Second table dropped.

#### T049 · `rtd_citibike_live` Real-Time Dashboard
- **Story:** US019
- **ADO:** #89
- **Owner:** Claude builds
- **Estimate:** 45 min
- **Sprint:** 5
- **Depends on:** T048
- **DP-700:** 2.3
- **Status:** done
- **Read first:** docs/data-contracts.md §4
**Do**
1. New item → Real-Time Dashboard → `rtd_citibike_live`, data source `kqldb_citibike`, auto refresh 1 minute.
2. Tiles (Claude gives the exact query for each): stations empty now (count); map of empty stations (latitude/longitude); bikes available city-wide, last 6 hours (time chart); top 10 empty stations today (table); ingestion health (polls per minute).
3. Commit the workspace.
**Acceptance**
- [x] Five tiles render with live data; screenshot filed.
**Result:** Built in dev by Claude: rtd_citibike_live on kqldb_citibike, auto refresh 1 minute (live refresh off to save capacity). Five tiles render with live data: stations empty now (card, 215), bikes available city-wide last 6 hours (time chart, about 31,000), empty stations map, top 10 empty stations today (table, New York day), ingestion health (polls per minute, steady at 1).

#### T050 · Activator: rush-hour empty-station alert
- **Story:** US019
- **ADO:** #90
- **Owner:** Claude builds
- **Estimate:** 45 min
- **Sprint:** 5
- **Depends on:** T014, T048, T067
- **DP-700:** 3.1
- **Status:** done
- **Read first:** docs/decisions.md ADR-016 (route from T014)
**Do**
1. Activator `act_citibike_alerts`, source: the `fn_rush_hour_empty_15m()` query on a 5-minute schedule.
2. Rule `rush_hour_empty`: fire when the query returns rows; action through the route ADR-016 records; message lists station names.
3. Test outside rush hour by a temporary copy of the function with the hour filter removed; restore it after the alert arrives.
4. Stop the dev Eventstream after this task (`docs/runbooks/eventstream.md`, Stop section); the prod one has been running since T079.
**Note (T014, ADR-016).** Build `act_citibike_alerts` in a workspace with no Git link (`ws-citibike-prod`, or `ws-citibike-test` while testing), never in `ws-citibike-dev`: a rule's recipient is stored in the item definition and Git would carry it into the public repo. Pick the tenant admin user in the To box, never type an address. Add this rule's settings to `docs/runbooks/alert-rule.md` (written in T067). Settle in this task whether the source query can be read from another workspace.
**Acceptance**
- [x] A real alert, with station names, reached Bharat; screenshot filed.
- [x] The temporary function is removed; the dev Eventstream is stopped.
**Result:** Built by Claude: rule rush_hour_empty in act_citibike_alerts (ws-citibike-test) on the kqs_citibike query in dev, every 5 minutes, email with stations and station_names. Cross-workspace works: the source query stays in dev, the rule in test. Test with the hour filter removed: email at 00:52 UTC listing 161 stations by name. Function restored from kql/004; dev Eventstream paused. Subject reset under Edit details, as in T067.

## FT17 · Cold path for history

### US020 · Hourly availability history in silver
As an analyst, I want hourly availability per station kept in the lakehouse, so that gold can rank stations by rush-hour emptiness over weeks.
- `station_status_hourly` is built from the same stream, incrementally, with a late-data overlap.

#### T051 · OneLake availability for `station_status` and the shortcut in `lh_silver`
- **Story:** US020
- **ADO:** #93
- **Owner:** Bharat builds (Claude guides)
- **Estimate:** 30 min
- **Sprint:** 6
- **Depends on:** T046
- **DP-700:** 2.2, 2.3
- **Status:** done
- **Read first:** docs/decisions.md ADR-019
**Version 1.1 (ADR-029).** Not in version 1.0; built after T080, and only if the trial still has days left. When it is built, the same two steps are repeated by hand in prod (they were a line of T079).
**Do**
1. `kqldb_citibike` → table `station_status` → OneLake availability **on**. Note the latency Microsoft states.
2. `lh_silver` → Tables → New shortcut → Microsoft OneLake → `kqldb_citibike` → `station_status`, name `kql_station_status`.
3. From a notebook: count rows and max `ingest_time` through the shortcut; compare with KQL.
**Acceptance**
- [x] The shortcut is readable from Spark; the lag against KQL is written in the Result line.
**Result:** Wed Dec 9, 2026: OneLake availability on KQL station_status (TargetLatencyInMinutes 60, no backfill) and shortcut kql_station_status in lh_silver, readable from Spark. Lag at 11:15 IST: OneLake max ingest 05:43:06 UTC vs KQL 05:45:10, about 2 min and 5,040 rows behind.

#### T052 · `nb_silver_station_status_hourly`
- **Story:** US020
- **ADO:** #94
- **Owner:** Bharat builds (Claude guides)
- **Estimate:** 75 min
- **Sprint:** 6
- **Depends on:** T032, T051
- **DP-700:** 2.1, 2.2
- **Status:** done
- **Read first:** docs/data-contracts.md §3 (station_status_hourly), docs/decisions.md ADR-009
**Version 1.1 (ADR-029).** Not in version 1.0; built after T080, and only if the trial still has days left. When it is built, `nb_silver_status_hourly` joins stage 3 of `pl_daily`.
**Do**
1. Watermark = max `hour_utc` in the target (or the first data hour); window = watermark − 2 hours up to the last complete hour.
2. Minute buckets from `poll_time`; aggregate per station-hour as the contract defines (distinct minutes); `hour_local` from UTC.
3. Checks; `MERGE` on `station_id` + `hour_utc`.
4. Exit payload with `watermark`.
5. Run twice: the second run rewrites only the overlap hours with the same values.
**Acceptance**
- [x] Table matches the contract; key unique; `minutes_empty <= samples` everywhere.
- [x] `hour_local` is right on both sides of a clock change (streaming starts after Nov 1, 2026, so this is proved by the unit test in T053).
**Result:** Wed Dec 9, 2026: nb_silver_station_status_hourly writes lh_silver.station_status_hourly from the kql_station_status shortcut (complete UTC hours, 2-hour overlap, latest poll per station-minute, MERGE on station_id + hour_utc updating only changed rows, SQL endpoint refreshed). pl_daily stage 3 runs it (56 to 66 activities with T060). Dev run 1: 7,560 rows (2,520 stations x 05:00-07:00 UTC), 7,560 distinct keys, 0 rows with minutes_empty or minutes_full above samples. Run 2: 10,080 rows, the new hour 08:00 only (2,520 rows written), the three earlier hours unchanged. hour_local across the Nov 1 clock change is proved by T053's test.

#### T053 · Tests for the hourly aggregation
- **Story:** US020
- **ADO:** #95
- **Owner:** Claude builds
- **Estimate:** 30 min
- **Sprint:** 6
- **Depends on:** T052
- **DP-700:** 2.2
- **Status:** done
- **Read first:** docs/data-contracts.md §3 (station_status_hourly)
**Version 1.1 (ADR-029).** Not in version 1.0; built after T080, and only if the trial still has days left.
**Do**
1. Move the aggregation into `nb_lib_common.aggregate_station_hour(df)` if not already (protocol §9).
2. `tests/test_station_hour.py`: two polls in one minute count once; empty only while renting; full only while returning; late event inside the overlap updates the hour; on a made-up Sun Nov 1, 2026 the local day has 25 distinct UTC hours.
**Acceptance**
- [x] Five tests pass.
**Result:** Wed Dec 9, 2026: tests/test_station_hour.py, 12 tests: the five card cases plus latest poll per station-minute, hour_local through the Nov 1 fall-back day (25 UTC hours on the local day), key counts. Full suite 402 pass.
