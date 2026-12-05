# Runbook · a release: everything after the deployment pipeline

*Written in T078 (Fri Dec 4, 2026) and followed for the first time the same evening, dev → test, from an empty test stage. T079 follows it for prod and adds the steps marked "T079"; T080 adds the access moves. Microsoft pages read that day: "Get started with deployment pipelines" (search extract, page date not shown) and the known-issue page "Data warehouse deployment using deployment pipelines fails" (issue 774, status Open). Where the screen differed, the step says so.*

## Why there is a runbook at all

`dp-citibike` promotes item definitions, never data (ADR-014). A new stage therefore arrives with empty lakehouses, an empty warehouse (tables and procedures, no rows) and pipelines whose warehouse activities still carry the source stage's SQL endpoint (ADR-034). This page is every hand step that turns a deployed stage into one where `pl_daily` runs. Everything else is in Git.

## Before you start

- Signed in to Fabric as the tenant admin (`<tenant-admin-upn>`), password sign-in.
- The pull request `dev` → `main` for this release is merged with green checks (`docs/conventions.md` §7). For a dev → test rehearsal this is not needed.
- Cost: trial capacity, ₹0. The F4 runs one Spark session at a time (T035): close any notebook session you opened in another stage before step 5, or the notebook activity waits and retries.

## Steps for one stage (test, then prod)

| # | Where you start | Do | What done looks like |
|---|---|---|---|
| 1 | Deployment pipelines → `dp-citibike` → the target stage (Test or Production) | Deploy from the stage before it. Select every item except `es_station_status` (ADR-007) and `nb_t036_scratch` (scratch). Leave "Continue deployment in case 1 or more items fail" cleared. | "Successfully deployed content". Every selected item reads "Same as source" after Compare. |
| 2 | The target workspace → `vl_citibike` | First release of a stage only (T077 did test). The stage's value set → **⋯** → **Set as active** → **Set as active**, then **Save** → **Agree**. | The stage's column reads Active; "Successfully saved changes". |
| 3 | The target workspace → `nb_post_deploy` | **Run all** (a hand run, not the pipeline). The notebook first rebinds every warehouse activity of the stage's pipelines to the stage's own `wh_gold` (ADR-034), then creates the missing `lh_bronze` folders, then checks the seed file. | The first cell output prints `warehouse endpoints rebound: pl_daily 17, pl_ingest_weather_archive 6, pl_post_deploy 5` after a deploy (the order may differ), `none` on a second run. On a stage that never had the seed file, the run stops at the last code cell with `seed file missing: Files/seed/wmo_weather_codes.csv is not in lh_bronze ...`: that is expected, go to step 4. |
| 4 | The target workspace → `lh_bronze` → Files → `seed` | First release of a stage only. **Upload** → **Upload files** → pick `seed/wmo_weather_codes.csv` from a checkout of the repo. | `wmo_weather_codes.csv`, 770 B, in `Files/seed`. |
| 5 | The target workspace → `pl_post_deploy` | **Run**, `run_id` left empty, OK. | Succeeded, 6 activities green (`set_v_run_id`, `sp_run_start`, `nb_post_deploy`, `sp_seed_config`, `sp_dim_date`, `sp_run_end`). In `wh_gold`: `ctl.source_config` 5 rows, `ctl.watermark` 1 row for `weather_archive` at the stage's `weather_backfill_start`, `dim.date` 730 rows. |
| 6 | The target workspace → `pl_daily` | **Run**, `run_id` left empty, OK. The first run on a new stage loads the whole archive from `weather_backfill_start` to yesterday. | Succeeded. `rpt.v_pipeline_health` shows the run `succeeded`; `ctl.dq_result` holds three passed checks for it. |
| 7 | Deployment pipelines → `dp-citibike` → the target stage's **Deployment rules** → `sm_citibike` → Data source rules | First release of a stage only (ADR-035). **Add rule**: From the source stage's server and database, To **Other**: Database = the stage's `wh_gold` item id, Server = the stage's SQL endpoint (`wh_gold` → Settings → SQL endpoint). **Save**, then deploy `sm_citibike` again from the stage before. | The stage's `rpt_citibike_ops` shows that stage's runs, not dev's (step 9). |
| 8 | Prod, first release (T079) | Eventstream from `docs/runbooks/eventstream.md` (the KQL tables, mapping and policies arrive with the deploy; check them, do not run `kql/001` again), alert rule from `docs/runbooks/alert-rule.md`, `pl_daily` → **Schedule** → **Add schedule**: Fixed, Daily, 11:30, time zone (UTC+05:30) Chennai, Kolkata, Mumbai, New Delhi, **Save**. Shortcut `kql_station_status` comes with T051 (pass C). | Stream: about 2,500 stations a minute in `station_status`. Schedule: Active, next update shown. Alert: `pl_daily_failed` in the stage's `act_citibike_alerts`. |
| 9 | The target workspace → `rpt_citibike_ops` | Open both pages. | Pipeline health shows the stage's own runs; Demand and weather shows the 10-day window of weather. |
| 10 | T080 | Analyst access moved from dev to prod. | Added by T080. |

## Notes

- **Why step 3 is a hand run.** A pipeline run keeps the definition it started with, so `pl_post_deploy` cannot rebind itself and then use the new endpoint in the same run: its first stored-procedure activity would still call the source stage's server. Without step 2 the first warehouse activity of any pipeline fails with SQL error 18456, "Authentication was successful, but the database was not found" (seen in test, Dec 4, 2026, run `878c42a5`). Nothing reaches the source stage. `pl_post_deploy` runs the notebook again as its first step; there the rebind finds nothing to change.
- **The compare after step 3.** The rebound pipelines read "Different from source" in `dp-citibike` until the next deploy, which brings back the source endpoint; step 2 then runs again. That is the trade ADR-034 chose over putting stage ids into the public repo.
- **Re-running is safe.** Every step can run again: the rebind skips right endpoints, folders are created only when missing, the seed procedure inserts only missing rows and never moves a watermark that loads moved, `dim.date` is reloaded by delete and insert.
- **First `pl_daily` on a new stage.** Silver's table is created by that run, and the SQL analytics endpoint can take a short while to list it. In test (T078) the gold step failed once with "Invalid object name 'lh_silver.dbo.weather_hourly'" and its retry 30 s later succeeded. If all three tries fail, run `pl_daily` again: the load is safe to repeat.
- **What step 4 replaced in T078.** The first upload to test was written from the repo file into `Files/seed` from a notebook in dev (same bytes, 770 B), because the browser pane cannot open the computer's file picker. The portal upload above is the route for a person.
- **First release to prod (T079, Dec 5, 2026).** Followed from step 1 to step 9: 17 items deployed test → prod in about 4 minutes (all but `act_citibike_alerts`, which is built per stage); `nb_post_deploy` rebound 28 activities and stopped at the missing seed, as designed. The seed went in from a dev scratch notebook again (`notebookutils.fs.put` to prod's `lh_bronze` by its OneLake path, 770 B, same MD5 as the repo file): the lakehouse's Upload files panel sits in a cross-origin frame, so the pane cannot hand it a file.
- **The first `pl_daily` on a new stage can load an empty gold window and pass (ADR-036).** In prod the gold step copied 0 hours while silver held 3,768, and the checks compared 0 with 0. Until T090 is built, check `dim.weather_hour` after a stage's first `pl_daily` and run it once more if it is empty.
- **The report reads the source stage's warehouse until the data source rule exists (ADR-035).** Check step 9 after every deploy of `sm_citibike`.
