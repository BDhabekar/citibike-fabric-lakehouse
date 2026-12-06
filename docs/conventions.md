# Conventions

## 1. Item names

Lower snake case, with a type prefix. One name per item in every environment: the workspace tells you which environment you are in, so the item name never carries it.

| Prefix | Item type | Names in this project |
|---|---|---|
| `ws-` | workspace (the one exception: kebab case, as Fabric shows workspaces in lists) | `ws-citibike-dev`, `ws-citibike-test`, `ws-citibike-prod` |
| `lh_` | lakehouse | `lh_bronze`, `lh_silver` |
| `wh_` | warehouse | `wh_gold` |
| `nb_` | notebook | `nb_lib_common`, `nb_ingest_weather_forecast`, `nb_bronze_load_json`, `nb_bronze_load_trips`, `nb_silver_weather_hourly`, `nb_silver_region`, `nb_silver_station_scd2`, `nb_silver_trips`, `nb_silver_station_status_hourly`, `nb_ops_table_maintenance`, `nb_post_deploy` |
| `pl_` | pipeline | `pl_ingest_weather_archive`, `pl_ingest_gbfs_reference`, `pl_ingest_trips_month`, `pl_daily`, `pl_monthly_trips`, `pl_backfill`, `pl_post_deploy` |
| `df_` | Dataflow Gen2 | `df_weather_codes` |
| `env_` | environment | `env_citibike` |
| `vl_` | variable library | `vl_citibike` |
| `eh_` | eventhouse | `eh_citibike` (database `kqldb_citibike`) |
| `es_` | eventstream | `es_station_status` |
| `kqs_` | KQL queryset | `kqs_citibike` |
| `rtd_` | Real-Time Dashboard | `rtd_citibike_live` |
| `act_` | Activator | `act_citibike_alerts` |
| `sm_` | semantic model | `sm_citibike` |
| `rpt_` | report | `rpt_citibike_ops` |
| `dp-` | deployment pipeline | `dp-citibike` |

Pipeline activities: `<verb>_<object>` in lower snake case, e.g. `lkp_watermark`, `cp_weather_archive`, `fe_months`, `nb_bronze_weather`, `sp_run_start`, `if_has_rows`. Verb prefixes: `lkp` Lookup, `cp` Copy, `fe` ForEach, `nb` Notebook, `sp` Stored procedure, `scr` Script, `if` If condition, `sw` Switch, `wb` Web, `set` Set variable, `ex` Invoke pipeline, `fail` Fail.

Pipeline parameters: `run_id`, `parent_run_id`, `start_date`, `end_date` (ISO `YYYY-MM-DD`), `trip_month` (`YYYYMM`), `source_id`. Pipeline variables: `v_<name>`.

## 2. OneLake folders

Exactly as in `docs/data-contracts.md` §1. Never write outside `Files/bronze/`, `Files/seed/` and `Files/_checkpoints/` in `lh_bronze`. `lh_silver` has no Files content apart from the shortcut.

## 3. Variable library `vl_citibike`

| Variable | dev | test | prod |
|---|---|---|---|
| `env_name` | `dev` | `test` | `prod` |
| `gbfs_base_url` | `https://gbfs.lyft.com/gbfs/2.3/bkn/en` | same | same |
| `weather_archive_url` | `https://archive-api.open-meteo.com/v1/archive` | same | same |
| `weather_forecast_url` | `https://api.open-meteo.com/v1/forecast` | same | same |
| `weather_latitude` | `40.7829` | same | same |
| `weather_longitude` | `-73.9654` | same | same |
| `weather_hourly_vars` | `temperature_2m,apparent_temperature,relative_humidity_2m,precipitation,rain,snowfall,cloud_cover,wind_speed_10m,weather_code` | same | same |
| `trips_base_url` | `https://s3.amazonaws.com/tripdata` | same | same |
| `backfill_first_month` | `202604` | `202604` | `202607` |
| `backfill_last_month` | `202604` | `202604` | `202609` |
| `weather_backfill_start` | `2026-04-01` | `2026-04-01` | `2026-07-01` |
| `dq_max_reject_pct` | `1.0` | `1.0` | `1.0` |

Nothing environment-specific is typed into a pipeline, notebook or procedure. The CI job `no-hardcoding` (`tools/scan_hardcoded.py`, T075) reads every `*_url` variable and the two coordinates from the library itself, value sets included, and fails a pull request that has any of them in a tracked file outside the library folder, `docs/`, `tests/`, `backlog/` or a Markdown file. The last two were added in T075 because the cards and the README quote the URLs as planning text, which deploys nothing. A coordinate counts only as a whole number.

### How the variables are read (proven in T018, Nov 3, 2026, dev, Runtime 2.0)

| Where | Syntax that worked | Notes |
|---|---|---|
| Notebook, property form | `notebookutils.variableLibrary.getLibrary("vl_citibike").env_name` | printed `dev` |
| Notebook, reference form | `notebookutils.variableLibrary.get("$(/**/vl_citibike/env_name)")` | printed `dev`; the `/**/` prefix is part of the pattern |
| Pipeline | add the variable on the pipeline's **Library variables** tab, then `@pipeline().libraryVariables.vl_citibike_env_name` | Fabric names the pipeline-side variable `<library>_<variable>`; the plain `env_name` was refused ("Parameter env_name was not found") |

Both notebook forms and the pipeline form returned the dev value: a Stored procedure activity on `wh_gold` took `@length(pipeline().libraryVariables.vl_citibike_env_name)` as an Int32 parameter and logged 3. Names are case-sensitive. Not tried: the `test` and `prod` value sets, a notebook run by a service principal (Microsoft's page says that is not supported yet), a notebook run from a pipeline Notebook activity.

### Pipeline system variables and URLs (T024, Dec 3, 2026, dev)

- `@pipeline().PipelineName` is the pipeline's name; `@pipeline().Pipeline` is its item id in Fabric (a GUID), although the Data Factory page lists it as the name. Use `PipelineName` wherever a name is logged (`ctl.usp_run_start`, the `details_json` of `ctl.usp_run_end`).
- Dates of one run come from `@pipeline().TriggerTime`, never `utcNow()`, so a run that crosses midnight UTC still writes one `ingest_date` and asks for one "yesterday".
- A connection holds only the host of an API (ADR-031). The relative URL takes the path from the library variable that holds the full URL: `join(skip(split(pipeline().libraryVariables.vl_citibike_weather_archive_url, '/'), 3), '/')` gives `v1/archive`. No URL is typed in the pipeline.

## 4. Notebook layout

Every notebook has these cells, in this order:

1. **Header** (markdown): purpose, inputs, outputs, the contract tables it writes, the task id that built it.
2. **Parameters** (a parameter cell): `run_id = "manual"` plus the notebook's own parameters, all with defaults that work in dev.
3. **Imports and `%run nb_lib_common`.**
4. **Config**: read `vl_citibike` through `nb_lib_common.get_config()`.
5. **Logic**: small functions first, then one `main()` call.
6. **Exit**: `notebookutils.notebook.exit(exit_payload(...))`.

Rules:

- Explicit schemas for every `from_json` and CSV read. No `inferSchema` outside a one-off investigation.
- No `display()`, `print()` of data or `.collect()` on large frames in committed code. Row counts come from Delta history or the write metrics.
- No `.toPandas()` on anything but tiny frames.
- Reusable functions go in `nb_lib_common` and get a unit test. A function in `nb_lib_common` takes and returns DataFrames or plain values, and never reads config or touches storage, so CI can test it without Fabric. The two exceptions are `get_config()` and `table_path()` (T022): they import `notebookutils` inside the function, check their arguments first, and are tested in CI against a stand-in module.
- Default lakehouse (ADR-032): set by name in the notebook's first code cell, `%%configure` with `{"defaultLakehouse": {"name": "lh_bronze"}}` for bronze notebooks and `lh_silver` for silver notebooks, which read bronze through its OneLake path built by `nb_lib_common.table_path()`. Nothing is attached in the notebook's Explorer: Fabric would write the lakehouse id and the workspace id into the public Git file. The cell goes first because a pipeline run fails when `%%configure` is anywhere else. In the Git file Fabric writes the cell as `# MAGIC` lines; a line magic such as `%run` stays a bare line (T029).

## 5. T-SQL in `wh_gold`

- Every object is schema-qualified. Procedure names start `usp_`, views `v_`, functions `fn_`.
- Every load procedure: parameters for its window, `SET NOCOUNT ON`, `BEGIN TRAN`, delete the window, insert the window, `COMMIT`, then `SELECT @@ROWCOUNT AS rows_written`-style output for the pipeline. On error: `ROLLBACK` and `THROW`.
- Scripts that create objects use `CREATE OR ALTER` where Fabric supports it (proved for procedures in T020, Nov 3, 2026, in the query editor). A table that holds data (every `ctl` table, and every gold table once loaded) is the exception: it is created only if missing, with `IF NOT EXISTS (SELECT 1 FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_SCHEMA = ... AND TABLE_NAME = ...) BEGIN CREATE TABLE ...; ALTER TABLE ... ADD CONSTRAINT ...; END`, and is never dropped by a script, because a drop-and-create re-run would erase its rows. Re-running a script is always safe.
- Keys and columns are fixed when a table is created. Warehouse takes PRIMARY KEY, UNIQUE and FOREIGN KEY only as `ALTER TABLE ... ADD CONSTRAINT ... NONCLUSTERED ... NOT ENFORCED` (no DEFAULT constraints either), and Microsoft's source-control page says that adding a constraint or column with ALTER TABLE to a table already in the database project makes a deployment drop and recreate it, losing its data (Microsoft Learn "Source control" for Fabric Warehouse, search extract of Nov 3, 2026, page date not shown). A later change to a loaded table goes by copy, alter, drop, rename, the way that page describes.
- The query editor needs no `GO`: each script is one batch (T020, Nov 3, 2026). `CREATE OR ALTER PROCEDURE` has to be the first statement of its batch, so a procedure gets its own file and no wrong-warehouse guard; table scripts start with `IF DB_NAME() <> N'wh_gold' THROW 50001, ...`, which was accepted but whose error path was not triggered.
- Seed data is inserted by procedures (`ctl.usp_seed_config`), never by hand, because deployment moves objects but not data.
- A procedure that reads a lakehouse table (`lh_silver.dbo....`, `lh_bronze.dbo....`) runs that statement through `sp_executesql` with typed parameters, and passes counts back with `OUTPUT` parameters (ADR-033, T077). The deployment pipeline builds `wh_gold` as a SQL project, and the build stops with SQL71501/SQL71561 on any static reference to a SQL analytics endpoint table. References to `wh_gold`'s own objects stay static, so the build still checks them.
- How Claude runs a script in `wh_gold` (T055, Dec 4, 2026): from a scratch notebook, over ODBC (`ODBC Driver 18 for SQL Server` is in the Spark runtime), server from the warehouse's `connectionString` in the Fabric REST API, token from `notebookutils.credentials.getToken("https://database.windows.net/")`, autocommit on. The script text travels as gzip + base64 of the repo file, so nothing is retyped in the query editor, where IntelliSense can take an Enter and indentation is added. The warehouse stores `CREATE OR ALTER PROCEDURE` as `CREATE   PROCEDURE`, and the database-project file Fabric commits ends with `GO`; everything else matches the repo file.
- Security scripts (`sql/security/`, T072) are the exception to one object per file: role, grants, mask and policy belong together and are run in every stage after a deployment, so the file has `GO` lines between batches (a function bound to a policy cannot be altered, so the policy is dropped, the function replaced and the policy created again). The ODBC route splits on `GO`; in the query editor run one batch at a time.
- Fabric notices a change made to `wh_gold` over ODBC only after the warehouse has been opened in the portal: in T072 Source control listed nothing for several minutes and showed `wh_gold` as changed right after it was opened. Read the warehouse files of a workspace commit before pushing anything on top: the export includes database users and role members (ADR-038).
- Collation: `lh_bronze`, `lh_silver` and `wh_gold` all report `Latin1_General_100_BIN2_UTF8` (case-sensitive), the workspace default, read from `sys.databases` in dev on Oct 27, 2026 (T008). String comparisons, join keys and object names are therefore case-sensitive, so names are written exactly as created. Because the lakehouse endpoints and the warehouse match, the cross-database reads in ADR-004 (spike T018) compare strings the same way. A warehouse made later with a different collation would break that match, and collation cannot be changed after creation (Microsoft Learn, "Collation in Fabric Data Warehouse", read Oct 27, 2026; page date not shown).

## 6. Notebook exit contract

Every notebook returns this JSON as its exit value. The pipeline passes it to `ctl.usp_run_end` as `details_json` and reads the counts from it.

```json
{
  "status": "succeeded",
  "notebook": "nb_silver_trips",
  "run_id": "<run_id>",
  "rows_read": 4512345,
  "rows_written": 4509876,
  "rows_rejected": 2469,
  "watermark": "202609",
  "dq": [
    {"table": "trips", "rule": "duration_in_range", "severity": "error",
     "rows_checked": 4512345, "rows_failed": 2401, "threshold_pct": 1.0, "passed": true}
  ],
  "message": ""
}
```

The `dq` list comes from `apply_rules(df, rules, table)` in `nb_lib_common` (T032). A rule is a dict: `name` (lowercase), `severity` (`error` or `warn`), `condition` (a Spark SQL expression that is true for a good row; false or null counts as a failure), `threshold_pct` (0 to 100), and an optional `reason` for `dq_reason`. `passed` means failed rows ÷ rows checked × 100 ≤ `threshold_pct`. Error rules move a failing row to quarantine; warn rules are only counted. The order in a notebook is `apply_rules`, `write_quarantine`, `raise_if_failed`, then the write of the good rows.

A notebook that finds an error-severity check above its threshold raises an exception after writing quarantine rows, so the pipeline's failure path runs. `raise_if_failed` raises `DataQualityError` (a `RuntimeError`) naming each failed rule, for example `weather.precipitation_not_negative: 3 of 10 rows (30.00%) over the 25% threshold`. `status` is then never returned; the pipeline logs the error text instead.

How a pipeline logs a step (T064, `pl_daily`): `sp_start_<step>` calls `ctl.usp_run_start`, the step runs, `sp_end_<step>` calls `ctl.usp_run_end` with `details_json` = `@activity('<notebook activity>').output.result.exitValue` for a notebook, or a short JSON built with `concat` for a procedure. A child pipeline is called with the parent's `run_id`, so one daily run is one `run_id` across every row it writes and one row in `rpt.v_pipeline_health`; `parent_run_id` stays empty for it. Notebook activities: timeout 30 minutes, retry 1 after 60 seconds.

How a pipeline fails (T067, `pl_daily`): each stage's work activity has an on-failure branch, `set_v_error_<stage>` (the variable `v_error` takes `<activity>: <error.message>`) then `sp_end_<step>_failed`, which closes that step's `ctl.run_log` row as `failed` with the error. One `sp_run_end_failed` closes the pipeline's own row; it depends on `sp_run_end` with Failed or Skipped and on every stage handler with Completed or Skipped, so it runs once, after the handler (Microsoft's generic error handling pattern: an untaken branch counts as Skipped). `fail_pipeline`, a Fail activity on Completed, ends the run so it reports Failed; without it the run would show Succeeded once the handlers succeed, and no `ItemJobFailed` event would reach the alert (`docs/runbooks/alert-rule.md`). A check procedure gets no retry: a failed check is not transient, and a retry only writes its `ctl.dq_result` rows again.

## 7. Git

- Branches: `dev` (connected to `ws-citibike-dev`), `main` (what is in prod). `main` takes changes only through a pull request from `dev` with green checks.
- Commit messages: `T0xx: <what changed>` for task work; Fabric commits from the workspace use the same pattern, typed in the Source control pane. Task commits end with `AB#<ADO>` (the card's ADO id) so the Azure Boards app links them to the work item. The task chat closes the work item itself in Azure Boards (the last step of every task): `Closed AB#` only changes state when a pull request is merged into the default branch, and task commits go straight to `dev`.
- Azure Boards: the Azure Boards GitHub app connects this repo to `dev.azure.com/bdhabekar-citibike` (project `citibike-fabric-lakehouse`). Repo cards stay the source of truth; Azure Boards is the tracking view.
- Tags: `vMAJOR.MINOR.PATCH` on `main` after each release to prod.
- Fabric's default commit message ("Committing N items from workspace <id>") carries the workspace id, and the first sync of a new connection commits with it by itself (T011, ADR-026). Every commit from the Source control pane is typed as `T0xx: ...`; the default is never accepted.
- `es_station_status` stays an uncommitted new item in the Source control pane of `ws-citibike-dev` for good (ADR-007, T046). Every workspace commit ticks its own items one by one and leaves it unticked; the select-all box is never used.
- Identity in this repo: `user.email = 166133418+BDhabekar@users.noreply.github.com`, `user.name = BDhabekar`.
- CI (`.github/workflows/ci.yml`, T075) runs on every pull request into `dev` or `main` and on every push to `dev`: `tests` (pytest on `tests/` with pyspark 4.1.1, Python 3.13 and Java 21, matching Fabric Runtime 2.0; the test Spark session turns `spark.sql.ansi.enabled` off as Fabric does), `lint` (`ruff check tests tools`, rules in `ruff.toml`, then `tools/lint_notebooks.py` for the notebook files: Fabric writes a line magic such as `%run nb_lib_common` into Git as a bare line, so the wrapper turns magic lines into comments and declares the session globals and the names each `%run` brings in before ruff reads the file), `json` (`tools/check_fabric_json.py`), `no-hardcoding` (§3) and `backlog` (`tools/backlog.py check`). The ruleset `protect-main` requires all five as status checks (T076, Dec 4, 2026); "require branches to be up to date" stays off, because `main` only takes `dev` and Fabric commits to `dev` on its own. Pins live in `requirements-ci.txt` and change only in a commit of their own. Actions are pinned to a commit with the version in a comment. Run the same checks locally before a commit: `python -m pytest tests -q`, `ruff check tests tools`, `python tools/lint_notebooks.py`, `python tools/check_fabric_json.py`, `python tools/scan_hardcoded.py`, `python tools/backlog.py check`.
- Never committed: secrets, tokens, `.pbix` files, data files other than `seed/`, anything under `evidence/` (screenshots live in a private repo).

## 8. Units, rounding, names in reports

Celsius, millimetres, centimetres for snow, km/h. Durations stored in seconds, shown in minutes with one decimal. Times shown in New York local time with the label "NY time".

## 9. Editing files under `/fabric` from outside Fabric (ADR-020)

Only for `nb_lib_common`, semantic model TMDL and report PBIR files, and only in this order:

1. Bharat opens Source control in `ws-citibike-dev` and commits anything pending.
2. Bharat runs `git -C D:\GitRepositories\citibike-fabric-lakehouse pull`.
3. Claude edits the file and commits on `dev` (`T0xx: ...`).
4. Bharat runs `git -C D:\GitRepositories\citibike-fabric-lakehouse push`. Nothing can have reached `dev` between steps 2 and 4 because the workspace had nothing pending.
5. Bharat opens Source control in the workspace and presses **Update all**.

Second route, used while Claude builds and the pushes wait for the end of a run (T032 and T036 for notebooks, T081 for the semantic model, Dec 2026): the workspace commits the item first, Claude pulls and edits the committed files, then sends them from a scratch notebook with the item's Update Definition API (notebook: `fabricGitSource` format; semantic model: every TMDL part plus `definition.pbism`, token `notebookutils.credentials.getToken("pbi")`). The workspace then lists the item as changed; it is committed from Source control with a `T0xx: ...` message, and the repo is fast-forwarded and compared with the edit. Nothing waits for a push, and Update all is not needed. Fabric re-serialises a semantic model on commit: property order inside an object and the quoting of format strings can differ from the edited file. A new report (T082) goes in the same way with Items - Create Report: every PBIR part under `definition/` plus `definition.pbir`, which the API accepts only with `byConnection` (`semanticmodelid=<model id>`, looked up by name in the notebook, never written to the repo); Fabric commits it `byPath` and adds the base theme file. Later report edits use Update Report Definition. A short DAX expression may come back on one line.

## 10. Task chats and commits

Each task chat commits its own repo changes at the end of the task, on `dev`, with the message `T0xx: <summary> AB#<ADO>`, and ends with the two lines Bharat runs on Windows:

```
git -C D:\GitRepositories\citibike-fabric-lakehouse pull --rebase origin dev
git -C D:\GitRepositories\citibike-fabric-lakehouse push origin dev
```

The rebase is needed because Fabric commits to `dev` on GitHub directly. Claude never touches `/fabric` outside §9, so the rebase cannot conflict. Git in the device folder leaves lock files unless deletion is allowed, so the chat asks once for delete permission on `D:\GitRepositories` (git housekeeping only).
