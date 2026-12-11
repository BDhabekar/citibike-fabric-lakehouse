# EP06 · Orchestration, monitoring and operations

**Goal.** One daily and one monthly pipeline run everything in order, safely re-runnable, with a failure path that logs and alerts; the operator can monitor, troubleshoot and tune it.
**Done when.** A forced failure produces a logged error and an alert, and the error drills are written up.

## FT20 · Master pipelines

### US023 · One run does everything, in order
As an operator, I want one daily run and one monthly run, so that nobody has to remember the order of twenty steps.
- `pl_daily` and `pl_monthly_trips` are green end to end; `pl_backfill` loads any range of months.

#### T064 · `pl_daily`
- **Story:** US023
- **ADO:** #114
- **Owner:** Claude builds
- **Estimate:** 60 min
- **Sprint:** 4
- **Depends on:** T024, T029, T035, T058, T062
- **DP-700:** 1.4
- **Status:** done
- **Read first:** docs/architecture.md §5, docs/conventions.md §1, §6, docs/decisions.md ADR-015
**Pass B (ADR-029).** `pl_daily` is built here with the weather branch only, and it keeps the five stages so a later branch drops into its stage without the pipeline being redrawn. T057 (pass C) adds `ex_gbfs_reference`, `nb_silver_region`, `nb_silver_station`, `sp_dim_region` and `sp_dim_station`. In version 1.1, T027 adds `nb_weather_forecast`, T052 adds `nb_silver_status_hourly` and T060 adds `sp_fact_station_hour`.
**Do**
1. Parameters `run_id` defaults to `@pipeline().RunId`. `sp_run_start`. *(Built Dec 4, 2026: a parameter default cannot be an expression, so `run_id` defaults to empty and `set_v_run_id` takes `@pipeline().RunId` when it is empty. The child pipeline gets the same `run_id`, so one daily run is one run_id in `ctl.run_log` and one row in `rpt.v_pipeline_health`. Invoke pipeline is the legacy activity, which needs no connection for a pipeline in the same workspace.)*
2. Stage 1: `ex_weather_archive` (Invoke pipeline).
3. Stage 2: `nb_bronze_json`.
4. Stage 3: `nb_silver_weather`.
5. Stage 4: `sp_dim_weather_hour` (last 10 days to tomorrow + 1).
6. Stage 5: `sp_dq_daily`. Then `sp_run_end`.
7. Every notebook activity: timeout 30 minutes, retry 1 after 60 seconds. Every notebook's exit JSON is passed to `ctl.usp_run_end` as one step row.
8. Run twice.
**Acceptance**
- [x] Two green runs; `ctl.run_log` shows every step for both; `ctl.dq_result` all passed.
- [x] No step is typed with a date or URL.
**Result:** pl_daily in ws-citibike-dev (workspace commit 4162592): set_v_run_id (empty run_id = RunId), sp_run_start, then stage 1 ex_weather_archive (Invoke pipeline legacy, same run_id), 2 nb_bronze_json (source_ids weather_archive), 3 nb_silver_weather, 4 sp_dim_weather_hour (00:00 UTC today-10 to today+2, half open), 5 sp_dq_daily, sp_run_end; every step opens and closes its ctl.run_log row, notebooks pass exitValue as details_json; notebook policy 30 min, retry 1 after 60 s. Run 1 (06b4cdb7) 272 s, run 2 (794d7cdf) 268 s, both green, 6 log rows each all succeeded, 3 dq checks each all passed, dim.weather_hour 5,928 = silver 5,928 (to 2026-12-03 23:00 UTC), watermark 2026-12-03; no date or URL typed (scan clean)

#### T065 · `pl_monthly_trips`
- **Story:** US023
- **ADO:** #115
- **Owner:** Claude builds
- **Estimate:** 90 min
- **Sprint:** 5
- **Depends on:** T026, T030, T041, T043, T059, T062, T067
- **DP-700:** 1.4, 2.1
- **Status:** done
- **Read first:** docs/architecture.md §5
**Do**
1. Claude adds the `monthly` scope and the station checks to `sql/gold/005_dq_usp_run_checks.sql` (moved here from T062 by ADR-029): silver vs gold row reconciliation per trip month, key uniqueness on `fact.trip` and `dim.station`, orphan keys (no key outside `dim.station`), unknown-member share (warn, threshold from T043), one current station version per id. Bharat runs it.
2. Parameter `trip_month`, default empty meaning "previous month" (expression built by Bharat from Claude's building blocks).
3. `ex_trips_month` → `nb_bronze_trips` → `nb_silver_trips` → `sp_fact_trip` → `sp_dq_monthly` → `sp_watermark_set` (`trips`) → `sp_run_end`, with the failure path built as in T067 (`sp_run_end_failed`, the alert, `fail_pipeline`).
4. Run for `202604` twice.
5. Force a failure: run with `trip_month = 209901`; check the log row, the alert and the run status.
**Acceptance**
- [x] Green twice with identical counts at every step; `ctl.dq_result` all passed for the `monthly` scope.
- [x] The forced failure shows Failed, logs its message in `ctl.run_log` and sends the alert.
**Result:** Built in dev by Claude: pl_monthly_trips (ex_trips_month, nb_bronze_trips, nb_silver_trips, sp_fact_trip, sp_dq_monthly, sp_watermark_set, sp_run_end, failure path as T067). 202604 twice, identical counts at every step: bronze 3,860,371, silver 3,859,605 with 766 quarantined; monthly checks passed. Forced failure trip_month 209901: run Failed, ctl.run_log holds the readable 404 message at both levels, Activator rule pl_monthly_trips_failed (Job events, ItemJobFailed) emailed about 10 s later.

#### T066 · `pl_backfill`
- **Story:** US023
- **ADO:** #116
- **Owner:** Claude builds
- **Estimate:** 45 min
- **Sprint:** 5
- **Depends on:** T065
- **DP-700:** 1.4
- **Status:** done
- **Read first:** docs/conventions.md §3
**Do**
1. `lkp_months`: `EXEC ctl.usp_month_list` with `backfill_first_month` and `backfill_last_month` from the library.
2. `fe_months` **sequential** → `ex_monthly_trips` with `trip_month` from the current item.
3. Run in dev (one month: 202604).
**Acceptance**
- [x] Green; one `pl_monthly_trips` child run per month in the Monitoring hub.
**Result:** Built in dev by Claude: lkp_months (ctl.usp_month_list with the library range) into a sequential fe_months over ex_monthly_trips. Dev range 202604 to 202604: green, one pl_monthly_trips child run.

#### T067 · Failure path, alert and a forced failure
- **Story:** US023
- **ADO:** #117
- **Owner:** Claude builds
- **Estimate:** 45 min
- **Sprint:** 4
- **Depends on:** T014, T064
- **DP-700:** 3.1, 3.2
- **Status:** done
- **Read first:** docs/decisions.md ADR-016
**Do**
1. In `pl_daily`: an on-failure path from each stage to `sp_run_end_failed` (status `failed`, the failed activity's error message) and the alert (route from ADR-016), ending in a `fail_pipeline` Fail activity so the run still shows as failed.
2. Force a failure: Claude gives one statement that plants a duplicate hour in `dim.weather_hour`, in a day older than the 10-day reload window so the load does not wipe it. Run `pl_daily`: `sp_dq_daily` fails. Afterwards delete the planted row and run green.
3. Check the log row, the alert and the run status. *(Built Dec 4, 2026: the alert is not an activity in the failure path. `fail_pipeline` makes the run report Failed, Fabric raises `ItemJobFailed` for `pl_daily`, and the rule `pl_daily_failed` in `act_citibike_alerts` (`ws-citibike-test`) mails on it; `docs/runbooks/alert-rule.md`. The Set alert wizard fills the recipient with the creator's sign-in name, which has no mailbox: two live firings sent nothing until the user was picked from the list. `sp_dq_daily` no longer retries.)*
**Note (T014, ADR-016).** The alert is an Activator email to the tenant admin user (route 2). Build the rule in `ws-citibike-prod` or `ws-citibike-test`, never in dev, and Claude writes `docs/runbooks/alert-rule.md` here, with the rule's settings and `<alert-recipient>`; T050 (pass C) adds its rule to the same runbook. `pl_monthly_trips` gets the same failure path when it is built in T065. A trigger from job events or the pipeline failure path has not been proven yet; prove it here before relying on it.
**Acceptance**
- [x] The alert arrived; `ctl.run_log` has the failed step with its message; the run shows Failed.
**Result:** pl_daily failure path in dev (workspace commit 0233cb9): per-stage set_v_error_<stage> + sp_end_<stage>_failed, sp_run_end_failed (sp_run_end Failed|Skipped, handlers Completed|Skipped), fail_pipeline; sp_dq_daily no retry. Alert: rule pl_daily_failed in act_citibike_alerts (ws-citibike-test) on ItemJobFailed for pl_daily, email to the tenant admin picked from the list (the wizard's prefilled sign-in name has no mailbox; runs 609da610 and 790fa34a fired without mail). Forced failure (duplicate hour 2026-06-15 12:00): run 5dde9ca3 Failed, ctl.run_log pl_daily and sp_dq_daily failed with the 50122 text, rule fired 10:28:21 UTC, email in the inbox 10:28:32 UTC; cleanup reload, green runs 4fc505fe (304 s) and f4890569 (270 s)

#### T090 · Gold step that cannot pass on an empty window
- **Story:** US023
- **ADO:** #157
- **Owner:** Claude builds
- **Estimate:** 45 min
- **Sprint:** 4
- **Depends on:** T064, T079
- **DP-700:** 1.4, 3.2
- **Status:** done
- **Read first:** docs/decisions.md ADR-036; sql/gold/005_dq_usp_run_checks.sql; docs/runbooks/release.md
**Pass B (ADR-036, added in T079).** Prod's first `pl_daily` copied 0 hours into `dim.weather_hour` while silver held 3,768, and the checks passed 0 against 0: the SQL analytics endpoint had not yet served the new silver table's rows.
**Do**
1. Check Microsoft's page for refreshing a SQL analytics endpoint's metadata from a pipeline (REST call or activity), and its cost and limits.
2. In `pl_daily`, refresh `lh_silver`'s SQL analytics endpoint after the silver stage and before `sp_dim_weather_hour`; the endpoint is found by name, no id in Git (ADR-032). *(Built Dec 5, 2026 as the last step of `nb_silver_weather_hourly`, through `nb_lib_common.refresh_sql_endpoint`, not as a separate activity: Microsoft's Refresh SQL Endpoint activity asks for a connection and the endpoint id, and a notebook activity of its own would start a second Spark session on the F4. ADR-036 "Built".)*
3. In `dq.usp_run_checks`, `weather_hour_reconciles_with_silver` fails when the silver window is empty while silver has rows.
4. Prove both: on a stage whose silver table is new (or in dev with the window moved past silver's last hour for the guard), the guard fails with a readable message; with the refresh, a first run loads the window.
**Acceptance**
- [x] A run whose silver window is empty fails the reconciliation check with a message that names the window.
- [x] A first `pl_daily` on a fresh silver table loads gold without a second run.
**Result:** pl_daily in dev: nb_silver_weather_hourly ends with nb_lib_common.refresh_sql_endpoint (lh_silver endpoint by name, REST refreshMetadata, 3 tries), dq.usp_run_checks takes the gold window and fails an empty silver window with a 50122 that names it; window past silver failed as designed; dev weather_hourly dropped and pl_daily t090-fresh-silver rebuilt 5,952 hours and loaded gold 5,952 = silver in one run (refresh Success, checks 240/0); workspace commit c1cc47a


### US024 · Health and capacity visible, errors diagnosable
As an operator, I want to see what ran, what it cost in capacity, and why something failed, so that I can fix problems without guessing.
- The operator knows where every kind of error shows up and has tuned the slowest steps.

#### T068 · Monitoring hub, Spark monitoring and capacity use of a daily run
- **Story:** US024
- **ADO:** #120
- **Owner:** Claude builds
- **Estimate:** 45 min
- **Sprint:** 6
- **Depends on:** T064
- **DP-700:** 3.1
- **Status:** done
- **Read first:** docs/cost-and-capacity.md §5
**Version 1.1 (ADR-029).** Not in version 1.0; built after T080, and only if the trial still has days left.
**Do**
1. Monitoring hub: filter to `pl_daily`, open the last run, read each activity's duration and input/output.
2. Open one notebook run's Spark monitoring: jobs, stages, the slowest stage, shuffle size.
3. Capacity Metrics app: find the CU used by that run (by item).
4. Claude writes the numbers into the explained notes as "what a daily run costs in capacity on the trial, and what that would mean on an F2".
**Acceptance**
- [x] Durations, slowest Spark stage and CU per item in the Result line.
**Result:** Fri Dec 11, 2026: prod pl_daily 11:30 IST, 8 min 55 s, 31 activities green; notebooks nb_silver_station 1 min 36 s, nb_silver_weather 1 min 20 s, nb_bronze_json 1 min 07 s, nb_silver_region 1 min 05 s; copies 54 s and 44 s in parallel; sp_run_start 23 s. Slowest Spark stage: nb_silver_station_scd2 job 49 stage 64, 4.0 s, 200 tasks for 707 B of shuffle (default shuffle partitions). CU per item kind (TimePoint Detail 13:58:30 IST): warehouse and SQL endpoint 2,024.64, pipelines 1,177.32 (20.16 per activity run), notebooks 1,008.90 (scd2 305.50, weather 284.96, bronze_json 225.98, region 192.46), lakehouses 321.59; run total 4,532.45 CU-s = 1.31% of an F4 day, 2.62% of an F2 day.

#### T069 · Error drills: break it on purpose, find it, fix it
- **Story:** US024
- **ADO:** #121
- **Owner:** Bharat builds (Claude guides)
- **Estimate:** 60 min
- **Sprint:** 6
- **Depends on:** T047, T051, T056, T064
- **DP-700:** 3.2
- **Status:** dropped
- **Read first:** docs/runbooks/eventstream.md
**Version 1.1 (ADR-029).** Not in version 1.0; built after T080, and only if the trial still has days left.
**Do**
1. Claude plants one fault at a time in dev (each with its undo written first): a pipeline parameter with a bad date; a notebook reading a misspelled column; a T-SQL procedure with a divide by zero; a KQL update policy pointing at a renamed column; a shortcut whose target table was renamed; the Eventstream paused; a Dataflow Gen2 refresh failing on a type mismatch in `df_weather_codes`.
2. Bharat finds each from the screen where it surfaces (Monitoring hub, notebook output, query editor, `.show ingestion failures`, shortcut error, Eventstream status, dataflow refresh history), names the cause, fixes it.
3. Claude records where each error type shows up into a troubleshooting table in the explained notes.
**Acceptance**
- [ ] Seven faults found and fixed; every planted change undone (Source control shows nothing pending afterwards).
**Result:** Dropped, not built (Bharat, Fri Dec 11, 2026: finish and publish first). The error drills stay a DP-700 study topic; the README lists them under known gaps.

#### T070 · Optimisation pass with before and after numbers
- **Story:** US024
- **ADO:** #122
- **Owner:** Claude builds
- **Estimate:** 60 min
- **Sprint:** 6
- **Depends on:** T068
- **DP-700:** 3.3
- **Status:** done
- **Read first:** docs/data-contracts.md §3
**Version 1.1 (ADR-029).** Not in version 1.0; built after T080, and only if the trial still has days left.
**Do**
1. From T068, pick the slowest notebook and the slowest pipeline step.
2. Claude lays out options (broadcast join for small dimensions, partition count, caching a reused DataFrame; for the pipeline, parallelism and batch counts) and recommends one each.
3. Apply, re-run, compare.
**Acceptance**
- [x] Before/after durations in the Result line; reasons in the explained notes.
**Result:** Fri Dec 11, 2026: dev pl_daily before 12 min 56 s (15:15 IST; nb_silver_status_hourly refused once with HTTP 430 and retried after 60 s), after 10 min 27 s (16:14 IST, no 430 this time). Pipeline step: high concurrency for pipelines with session tag citibike_silver made the run fail in 5 min 31 s (the bronze notebooks' shared session held the F4's only Spark slot, nb_silver_weather refused twice), reverted the same afternoon. Notebook step: shuffle partitions 8 in nb_silver_station_scd2; activity 1 min 36 s to 1 min 05 s (most of that is session-start variance), Spark: the 4.0 s stage of 200 tasks is gone, longest job 1.47 s.
