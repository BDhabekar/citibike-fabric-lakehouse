# Environments

The map of what exists where and who may do what (ADE HQ rule 24). Update it the same turn something is created.

## 1. Identities

| Who | Account | Where | Rights |
|---|---|---|---|
| Bharat | `<tenant-admin-upn>` | tenant `bharat-ade` | Global Administrator; Fabric admin; trial capacity admin; Admin on all three workspaces |
| Test analyst (for security tests only) | `analyst.region@<tenant-domain>` (created in T007) | tenant `bharat-ade` | Fabric free licence; no workspace role; item permission Read on `wh_gold` only (dev for T071, then test and prod); member of the database role `region_analyst` and mapped to region `71` in `sec.user_region` in test and prod only (ADR-038) |
| GitHub | `BDhabekar` | github.com | owner of `BDhabekar/citibike-fabric-lakehouse` |

Placeholders: `<tenant-admin-upn>` is Bharat's admin sign-in in `bharat-ade`, `<tenant-domain>` that tenant's `onmicrosoft.com` domain, `<alert-email>` his personal email. The repo is public, so the real values are never written here; ask Bharat for them in the chat when a step needs one.

Never used for this project: the employer work account, a relative's tenant or his Azure for Students subscription, the Gmail address as a sign-in.

Seen in T003 (Oct 25, 2026): the tenant also holds his Gmail address as an external user, which is never used to sign in to Fabric. The Fabric tenant settings for creating items, trials, Git and GitHub sync and workspace creation were already enabled for the entire organization; there is no variable-library or Eventhouse switch. Service principals creating workspaces and deployment pipelines is Disabled (see EP08).

Seen in T007 (Oct 27, 2026): `analyst.region` exists in Entra as a Member of the tenant's own `onmicrosoft.com` domain (display name Test Analyst), created by the tenant admin account and signed in once at `app.fabric.microsoft.com`; its Account manager reads Free account. It holds 0 roles and 0 groups and has no workspace access; the grants in the table row above are made in T071. Never press Start trial in that account's session.

Seen in T071 (Dec 6, 2026): `wh_gold` in dev shared with the analyst, item permission Read with every additional permission cleared and no notification mail ("Successfully granted permissions"). Dev holds this test grant until T080 moves the analyst to prod and removes it. The share alone creates no database user in `wh_gold`.

Seen in T072 (Dec 6, 2026): enrolling the analyst in dev's `wh_gold` made Fabric commit a database-user file named after the sign-in name to public `dev`; the analyst was taken out of dev's role and the history rewritten (ADR-038). Role members and `sec.user_region` rows live in test and prod only.

Seen in T014 (Oct 28, 2026): the Contact information Email of the tenant admin user in Entra is set to a plus form of the Gmail address (`<alert-email>` with a `+fabric` tag, the real value kept out of this file). Activator alert emails go to that user and reach the Gmail inbox. Leave it set; the failure alert depends on it (ADR-016).

## 2. Capacity

| | |
|---|---|
| Type | Fabric trial, 4 CU (F4), started Oct 26, 2026 |
| Admin | Bharat |
| Region | Central India; dates in `docs/cost-and-capacity.md` §6 |
| Azure subscription | none during the build |

## 3. Workspaces

| | `ws-citibike-dev` | `ws-citibike-test` | `ws-citibike-prod` |
|---|---|---|---|
| Capacity | trial | trial | trial |
| Domain | Mobility | Mobility | Mobility |
| Git | GitHub `BDhabekar/citibike-fabric-lakehouse`, branch `dev`, folder `/fabric` | none | none |
| Deployment stage | Development | Test | Production |
| `vl_citibike` active value set | `dev` | `test` | `prod` |
| Roles | Bharat Admin | Bharat Admin | Bharat Admin (the analyst has item Read on `wh_gold`, no role, ADR-038) |
| Trip months loaded | 2026-04 | 2026-04 | 2026-07 onwards |
| Eventstream | built by hand (runbook); stopped Dec 3 after the T047 reading, on again only for T048–T050 | none | built by hand (runbook), running |
| Schedules | off | off | `pl_daily` 11:30 IST daily; `pl_monthly_trips` 07:00 IST on the 8th |

Seen in T006 (Oct 27, 2026): the three workspaces exist on the trial capacity (workspace type Fabric Trial, SKU FTL4, Central India) and sit in the domain `Mobility`. Workspace defaults read in dev (test and prod reported the same): Spark pool Starter Pool (memory optimized, medium nodes, 1 to 10 nodes), "Customize compute configurations for items" on, no default environment, Spark runtime 2.0 (Spark 4.1, Delta 4.2), which T006 recorded as a preview. Microsoft's lifecycle page, read on Oct 27 and last updated Jul 29, 2026, lists 2.0 as GA and 1.3 as end of support announced, so `env_citibike` (T009) uses 2.0 (ADR-024). OneLake settings: cache for shortcuts off, diagnostic events off, no lifecycle rules. Git, roles for the analyst and the other rows of the table are still to do in their own tasks.

Seen in T010 (Oct 27, 2026): `vl_citibike` in dev has twelve String variables and four value sets: Default (the dev values, cannot be renamed), `dev` (no overrides, active), `test` (overrides `env_name`) and `prod` (overrides `env_name` and the three backfill variables). Microsoft says a workspace created by a deployment starts on Default, so the stage's own set is chosen by hand in T077 (ADR-025).

Seen in T011 (Oct 28, 2026): `ws-citibike-dev` is connected to GitHub (account added with a fine-grained token limited to this one repository, Contents read and write, expiry Jan 26, 2027; the token itself is only in Fabric), branch `dev`, folder `fabric`. The first sync copied the five items into the empty folder and committed by itself; the Source control pane then read 0 changes, every item Synced, last synced 19:41 IST, commit `c6323fb`. The folders written are `env_citibike.Environment`, `lh_bronze.Lakehouse`, `lh_silver.Lakehouse`, `vl_citibike.VariableLibrary` and `wh_gold.Warehouse` (the two SQL analytics endpoints are not Git items); `fabric/README.md` was left alone. `vl_citibike` matches `docs/conventions.md` §3 exactly. The default commit message carried the workspace id: ADR-026. The Git tenant switches (synchronize with Git repositories, sync with GitHub repositories) read Enabled for the entire organization on the Admin portal on Oct 28. The token must be renewed before Jan 26, 2027; the trial ends about Dec 25, so renewal is only needed if the project is kept running after the trial. Seen in T022 (Nov 3, 2026): the Source control pane shows the connection as `dev/fabric`, which is branch `dev` and folder `fabric` written together; `git branch -r` lists only `origin/dev` and `origin/main`, and the workspace commit landed on `dev`.

## 4. Items per workspace

Created in dev, promoted to test and prod by `dp-citibike`, except where marked.

| Item | Created in | Reaches test and prod by |
|---|---|---|
| `lh_bronze`, `lh_silver` | T008 | deployment (empty; each stage loads its own data) |
| `wh_gold` | T008 | deployment (objects only); `pl_post_deploy` seeds config |
| `env_citibike` | T009 | deployment |
| `vl_citibike` | T010 | deployment; active value set chosen per stage in T077 |
| notebooks, pipelines, `df_weather_codes` | EP02 to EP06 | deployment |
| `eh_citibike`, `kqldb_citibike`, `kqs_citibike`, `rtd_citibike_live`, `act_citibike_alerts` | EP04 | deployment (prod only receives streaming data) |
| `es_station_status` | T046 | **by hand** from `docs/runbooks/eventstream.md` (ADR-007) |
| shortcut `kql_station_status` in `lh_silver` | T051 | recreated after deployment by the runbook step in T079 |
| `sm_citibike`, `rpt_citibike_ops` | EP09 | deployment |

Seen in T008 (Oct 27, 2026): `lh_bronze`, `lh_silver` and `wh_gold` exist in `ws-citibike-dev`; both lakehouses were created with "Lakehouse schemas" cleared (the box is ticked by default) and each shows a SQL analytics endpoint beside it in the item list, with no default semantic model listed. `lh_bronze` → Files holds `_checkpoints`, `bronze` and `seed`; `Files/seed/wmo_weather_codes.csv` is in `seed` (770 B, the same size as the repo file). The warehouse Create dialog has an Advanced pane (description and collation, collation set to Workspace default); nothing was changed there. Collation of all three items: see `docs/conventions.md` §5.

Seen in T009 (Oct 27, 2026): `env_citibike` exists in `ws-citibike-dev` and is published on Runtime 2.0 (Spark 4.1, Delta 4.2), the choice recorded in ADR-024. A new environment opens with 2.0 already selected; the runtime list also offers 1.3 and 1.2, and 1.2 carries a warning icon. Pool: Starter Pool (memory optimized, medium nodes, 1 to 10 nodes) with the compute values left at their defaults: driver and executor 8 cores and 56 GB, dynamic allocation on with 1 to 9 executors, live pool off. One Spark property, `spark.sql.session.timeZone` = `UTC`, set on the environment's own Spark properties page under Spark compute (the property is picked from a dropdown). No libraries, no resources, and the Acceleration page was not changed. Publish and Save are greyed with no pending-changes banner afterwards; no "Published" message was captured. Default: Workspace settings, Data Engineering/Science, Spark settings, Environment tab, Set default environment On with `env_citibike` selected; its Preview shows Runtime 2.0 and the time zone property. The default was set before the publish and read again after it, still On. Once an environment is the workspace default, only workspace admins can edit it (Microsoft, "Create, configure, and use an environment in Fabric", last updated Mar 31, 2026).

Seen in T046 (Dec 2, 2026): `es_station_status` was built in `ws-citibike-dev` from `docs/runbooks/eventstream.md` and published at 15:32 IST: HTTP source `src_gbfs_station_status` (cloud connection `conn_gbfs_station_status`, anonymous, 60 s, pointer `/data/stations`) to an Eventhouse destination `dst_kqldb_station_status_raw` in direct ingestion mode, whose data connection `dc_es_station_status` writes into `station_status_raw` with the existing mapping `station_status_raw_json`. It is running; in dev it is stopped after T050, after T047 has read a day of its cost. Source control lists it as a new item and it is never committed (`docs/conventions.md` §7). The T013 spike connection `conn_spike_gbfs` still exists and is not used.

Seen in T023 (Dec 3, 2026): `pl_ingest_weather_archive` exists in `ws-citibike-dev` and is committed to Git (`da6b252`). Its source is the cloud connection `conn_open_meteo_archive`, type HTTP, base URL `https://archive-api.open-meteo.com`, anonymous, privacy level None. Fabric added the signed-in user's first name to the end of the name typed when the connection was made from the Copy activity, as it did for the trip-file connection, and the name was then set back to `conn_open_meteo_archive` in Manage connections and gateways. A first connection of the same name with type REST was deleted the same evening (ADR-031). The landing file of the hand run is `Files/bronze/weather_archive/ingest_date=2026-12-03/run_id=manual-20261203165000/weather_archive_2026-04-01_2026-04-30.json` in `lh_bronze`.

Seen in T077 (Dec 4, 2026): deployment pipeline `dp-citibike` (description "Citi Bike: Development, Test, Production (ADR-014)") has the three default stages, Development, Test and Production, with `ws-citibike-dev`, `ws-citibike-test` and `ws-citibike-prod` assigned; the stage names are the defaults, so nothing was renamed. Assigning a workspace that already held an item (`act_citibike_alerts` in test, from T067) was allowed; that item shows "Not in source" and is left alone by deployments. The New pipeline dialog kept Next greyed until a key was typed into the name box (the name is checked with the service on each keystroke; text set by script did not count). Test now holds every dev item except `es_station_status` (ADR-007, built by hand) and the scratch notebook `nb_t036_scratch`, which is not a project item and never deployed. The first deploy (16:43 IST) brought 11 of 13 items and failed on `wh_gold` (ADR-033); the second (17:13 IST) brought `wh_gold`, `pl_daily` and `pl_ingest_weather_archive`. Compared with dev, every test item reads "Same as source" except `kqldb_citibike`, "Different from source" after both deploys; most likely the query endpoint its definition carries (ADR-030), which is per stage (inference, not opened in the compare view). `vl_citibike` arrived in test with Default active, as Microsoft's page says; `test` was set active and saved (an "Impact awareness" notice asks to agree first), and the compare still reads "Same as source", so the active value set is not part of the comparison. The notebooks bind to test's lakehouses by name (ADR-032 outcome, T077), so no deployment rule was added. Not yet seen: a run of `pl_daily` in test, which also proves its stored-procedure activities point at test's `wh_gold` (T078).

Seen in T078 (Dec 4, 2026): they did not. A deploy rebinds a warehouse activity's workspace and warehouse id but keeps dev's SQL endpoint, so test's first `pl_post_deploy` failed with "database was not found" and nothing reached dev (ADR-034). After each deploy, `nb_post_deploy` is run by hand in the stage to rebind them (`docs/runbooks/release.md`). Test then ran from empty: `pl_post_deploy` failed once on purpose with the seed file missing, the seed was written to `Files/seed` (770 B), `pl_post_deploy` and `pl_daily` went green. Test now holds `pl_post_deploy` and `nb_post_deploy`, `ctl` seeded (watermark at 2026-12-03 after the load), `dim.date` 730 rows, silver 5,928 hours from 2026-04-01 and `dim.weather_hour` 240 hours (`pl_daily`'s ten-day window; the whole history in gold comes with `pl_backfill`, T080). On a stage's first `pl_daily`, the gold step met "Invalid object name 'lh_silver.dbo.weather_hourly'" once, because the SQL analytics endpoint had not yet seen the new table; its retry 30 s later succeeded.

Seen in T081 (Dec 4, 2026): `sm_citibike` exists in `ws-citibike-dev`, Direct Lake on SQL over `wh_gold` with the tables `date`, `weather_hour` (schema `dim`), `run_log` and `dq_result` (schema `ctl`), named in the model without their schema. It opens in web modelling in Viewing mode with an Editing switch and a TMDL view, and its settings showed it in the large semantic model storage format. It is Promoted, not discoverable. It is not yet in test or prod (T079).

Seen in T082 (Dec 4, 2026): `rpt_citibike_ops` exists in `ws-citibike-dev` on `sm_citibike`, with the pages Pipeline health and Demand and weather. In the built-in browser the model's New report button opens a pop-up, which the pane blocks, so reports are created with Items - Create Report. The scratch notebook `nb_t036_scratch` became unreadable in the pane once its Spark session reconnected; `nb_t082_scratch` (empty, uncommitted like the other scratch items) replaced it. The F4 allows one Spark session at a time: stop an idle one from the Monitor hub (hover the row, Cancel, "Yes, stop") before starting another.

Seen in T079 (Dec 5, 2026): `ws-citibike-prod` holds the 17 deployed items (every test item but `act_citibike_alerts`), deployed test → prod at 13:40 IST, plus three built by hand: `es_station_status` (runbook, published about 14:10 IST, polling: about 2,513 stations a minute in `station_status`), `act_citibike_alerts` with the rule `pl_daily_failed` on prod's `pl_daily` (runbook; subject set again under Edit details, recipient the plus address), and the `pl_daily` schedule (daily 11:30, time zone (UTC+05:30) Chennai, Kolkata, Mumbai, New Delhi, Active; the schedule form also offers a Controller variable, left empty). `vl_citibike` has `prod` active. The KQL database arrived with its tables, mapping `station_status_raw_json` and the update policy, so `kql/001` was not run in prod. `sm_citibike` keeps dev's warehouse endpoint after a deploy; a data source rule on it in the Test and Production stages of `dp-citibike` points each stage at its own `wh_gold` (ADR-035; the rule holds the stage's SQL endpoint and warehouse id in Fabric, not in Git). Prod data after the first release: silver 3,768 hours (2026-07-01 00:00 to 2026-12-04 23:00 UTC), `dim.weather_hour` 240 hours (the 10-day window; full history with `pl_backfill`, T080), `dim.date` 730, watermark 2026-12-04. The test stage's alert rule still watches dev's `pl_daily` (dev has no schedule) and is left as it is. Shortcut `kql_station_status` is not in prod yet (T051, pass C). The dev Eventstream stays stopped, so only prod's stream polls on the F4 (T047 measured one stream path at 81%).

Seen in T025 (Dec 5, 2026): `pl_ingest_gbfs_reference` exists in `ws-citibike-dev` and is committed to Git (`88f60c8`). Its source is the cloud connection `conn_gbfs`, type HTTP, base URL `https://gbfs.lyft.com/`, anonymous, privacy level None, made with the Fabric REST API (Connections - Create Connection) from a scratch notebook, so Fabric added no first name to it. Like every cloud connection it belongs to the signed-in user, not the workspace, so test and prod use the same connection after a deploy. Three hand runs landed five files under `Files/bronze/gbfs_station_information/` and `Files/bronze/gbfs_system_regions/` (`ingest_date=2026-12-05`), and `bronze_gbfs` in `lh_bronze` was created by `nb_bronze_load_json` with five rows. Test and prod get the pipeline with the next release.

Seen in T026 (Dec 5, 2026): `pl_ingest_trips_month` exists in `ws-citibike-dev` and is committed to Git (`1e65c3c`). Its source is the cloud connection `conn_tripdata`, type HTTP, base URL `https://s3.amazonaws.com/` (host only; the path `tripdata` comes from `trips_base_url`), anonymous, privacy level None, made with the Fabric REST API like `conn_gbfs`. The T015 spike connection `conn_tripdata bharat` (`https://s3.amazonaws.com/tripdata/`) is no longer used by any item and still exists. `lh_bronze` holds the April 2026 CSVs in `Files/bronze/trips/month=202604/` (4 files, 753,543,600 bytes) and the zip in `Files/bronze/_staging/trips/month=202604/`, both rewritten by the T026 runs. Test and prod get the pipeline with the next release.

Seen in T080 (Dec 6, 2026): version 1.0 reached test and prod without `sm_citibike` and `rpt_citibike_ops`, whose export the throttled capacity refused (`PFE_FABRIC_THROTTLED`, `docs/cost-and-capacity.md`). Test: 24 items deployed at 12:03 IST, `nb_post_deploy` rebound 68 warehouse activities, `pl_post_deploy`, `pl_daily` and `pl_backfill` (`202604`, 8 min 16 s) green; `fact.trip` 3,859,605 trips for April 2026, 3,740,016 of them in region `71`. Prod: 24 items deployed from test at 12:58 IST (all but the model, the report and `act_citibike_alerts`, which is built per stage), `nb_post_deploy` rebound 68, `pl_post_deploy` green, then `pl_backfill` for July to September. Its first attempt failed on month `202607` because `dim.station` was still empty (the scheduled 11:30 `pl_daily` had run the version before 1.0); after a hand `pl_daily` the backfill ran green in 24 min 10 s. Prod `fact.trip`: 4,992,008 (July), 5,244,973 (August) and 4,981,785 (September), 15,218,766 in all, one row per ride, 15,025,192 of them in region `71`; `rpt.v_trip_daily_weather` sums to the same 15,218,766. The new warn rule `same_point_same_station` is in prod's `ctl.dq_result` for every month with 0 failed rows, and every gold check passed. `sql/security/001_security.sql` and `002_sec_procedures.sql` ran in both stages over ODBC, the analyst was enrolled to region `71` in each, and each stage's `wh_gold` is shared with the analyst as Read with no additional permission. `pl_monthly_trips` in prod is scheduled monthly on day 8 at 07:00, time zone (UTC+05:30) Chennai, Kolkata, Mumbai, New Delhi, Active. Still open after this: the model and report in test and prod, the analyst's own sign-in checks, and removing the dev share.

## 5. What lives outside Fabric

| What | Where |
|---|---|
| Code, docs, backlog, tests, CI | `D:\GitRepositories\citibike-fabric-lakehouse` = GitHub `BDhabekar/citibike-fabric-lakehouse` |
| Screenshots and proof | `D:\GitRepositories\portfolio-hq\citibike\evidence\YYYY-MM-DD\` (private) |
| Teaching notes (what we did, in production, in an interview) | `D:\GitRepositories\portfolio-hq\citibike\fabric-project-explained.md` (private) |
