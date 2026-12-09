# Runbook · `act_citibike_alerts`, the failure email

*Written in T067 (Fri Dec 4, 2026) and followed for the first build the same afternoon. Microsoft pages read that day: "Explore Fabric job events in Fabric Real-Time hub" (last updated Apr 3, 2026) and "Set alerts on Job events in Real-Time hub" (last updated Jun 2, 2026). Where the screen differed from those pages, the step says so. T050 (pass C) adds the rush-hour rule to the same Activator and to this page.*

## Why this is a runbook and not a Git item

An Activator rule stores its email recipient as plain text in the item definition (`ReflexEntities.json`), and the recipient here is the tenant admin user, whose sign-in name would put a personal handle into the public repo. ADR-016 (option C) settles it: the rule is built by hand in a workspace with no Git link (`ws-citibike-test` now, `ws-citibike-prod` at release) and never in `ws-citibike-dev`. This page holds the settings, with `<alert-recipient>` in place of the user. Everything the rule watches (`pl_daily` and its failure path) is in Git.

## How the alert is wired

`pl_daily` does not call the alert. Its failure path ends in the Fail activity `fail_pipeline`, so a failed run always reports **Failed**. Fabric then raises the job event `Microsoft.Fabric.ItemJobFailed` for the pipeline item (Microsoft lists it as raised when a job fails, gets stuck or is cancelled), and the rule mails on every such event. A run that only logged its failure and then succeeded would raise no event, which is why the Fail activity is not optional.

The job event carries no error text (Microsoft's schema has no such field). The email says which run failed; `ctl.run_log` and `rpt.v_pipeline_health` say why.

## Before you start

- Signed in to Fabric as the tenant admin (`<tenant-admin-upn>`), Admin or Contributor on the source and target workspaces.
- The tenant admin user's Entra contact email is still the plus form of `<alert-email>` (`docs/environments.md` §1, ADR-016 route 2). Activator can only mail users of the tenant.
- The source workspace and the Activator are on the same capacity: Microsoft does not support job events across regions.
- Cost: trial capacity, ₹0. The rule fires only on a failure, well under Microsoft's cap of 30 emails per rule per recipient per hour.

## Values

| Setting | Value |
|---|---|
| Where | Real-Time hub → Fabric events → Job events → **Set alert** |
| Rule name | `pl_daily_failed` |
| Source: Event type(s) | `Microsoft.Fabric.JobEvents.ItemJobFailed` only (the list starts with all four ticked; untick Created, StatusChanged and Succeeded) |
| Source: Event scope | By item |
| Source: Item | `pl_daily` in `ws-citibike-dev` (in prod: `pl_daily` in `ws-citibike-prod`) |
| Source: Filters | none |
| Condition: Check | On each event (the form starts at "On each event when") |
| Action | Email (the form starts at Teams "Message to individuals") |
| To | `<alert-recipient>`: the tenant admin user, **picked from the list**. Remove the chip the form fills in, type the user's name and pick the entry whose address is the plus form of `<alert-email>`; hover the chip to check. The prefilled chip is the same user by sign-in name (`<tenant-admin-upn>`), and mail sent there goes nowhere: the tenant has no mailbox for it (T067, below) |
| Subject | `Citi Bike: pl_daily failed` |
| Headline | `The daily Citi Bike run failed. See ctl.run_log for the failed step and its error.` |
| Notes | empty |
| Context | `itemName`, `jobInstanceId`, `jobEndTime` (type a name in the box to filter, tick it; the box reads "Select columns" until the list closes) |
| Save location: Workspace | `ws-citibike-test` (at release: `ws-citibike-prod`) |
| Save location: Item | Create a new item, name `act_citibike_alerts` (later rules: pick the existing item) |

## Steps

1. Real-Time hub (left rail, **Real-Time**) → **Fabric events** → select **Job events** → **Set alert**. The first time, the browser pane also asked to allow `pbirtp.powerbi.com`, which hosts the form.
2. Rule name, then **Source** → **Select source events**: set the event type and item from the table → **Next** → review (Event types, Event source Artifact, Workspace, Item) → **Finish**.
3. Condition, Action and Save location from the table → **Create**. Creating took about a minute. The confirmation lists the save location, the source, the event type, "On each event" and "Send me an email".
4. Open the Activator (Job events page → "See what's using this category" → `act_citibike_alerts`), select the rule, **Edit details**, and check the recipient by hovering the chip. Fix it if it shows the sign-in name, then **Save and update**.
5. Prove it: make `pl_daily` fail on purpose (T067 planted a duplicate hour in `dim.weather_hour`, so `dq.usp_run_checks` throws 50122), run it, and check that the email arrives and that the run shows Failed. Remove the planted row and run green afterwards.

## What T067 found

- The wizard ignored the Subject typed into it the first time; the rule kept "Activator alert pl_daily_failed" until the subject was set again under **Edit details**. Check it there.
- The wizard fills **To** with the creator by sign-in name. Two live firings with that recipient (runs `609da610` and `790fa34a`) activated the rule and sent nothing. **Send me a test action** did arrive, because a test always goes to the creator's contact email. Picking the user from the list, as T014 did, makes the chip resolve to the contact email, and the live firing after that change arrived (see `fabric-project-explained.md`, T067).
- The browser pane needed `pbirtp.powerbi.com` (the Set alert form) and `pbirfx.powerbi.com` (the Activator editor) allowed.

## At release (T078, T079)

Built in prod in T079 (Sat Dec 5, 2026): `pl_daily_failed` in a new `act_citibike_alerts` in `ws-citibike-prod`, source `pl_daily` in `ws-citibike-prod`, the recipient picked from the list (hover shows the plus address), Context `itemName`, `jobInstanceId`, `jobEndTime`. As in T067 the wizard kept its own subject ("Activator alert pl_daily_failed"); it was set again under **Edit details**, then **Save and update**. The Open button on the confirmation opens a pop-up, which the browser pane blocks; open the Activator from the workspace list. Not fired in prod on purpose: T067 proved the route, and a forced failure would leave a failed run in prod's log. The test rule was left watching dev's `pl_daily`.

Build the rule again in `ws-citibike-prod` against prod's `pl_daily`, then delete the test rule or point it at the test workspace's `pl_daily` once T077 has deployed it there. A rule watches one item: a new pipeline that must alert (`pl_monthly_trips`, T065) needs its own rule, or a second source in the same Activator.

## Rule `pl_monthly_trips_failed` (T065, Sun Dec 6, 2026)

Same route and values as `pl_daily_failed`, with these differences:

| Setting | Value |
|---|---|
| Rule name | `pl_monthly_trips_failed` |
| Source: Item | `pl_monthly_trips` in `ws-citibike-dev` (in prod: `pl_monthly_trips` in `ws-citibike-prod`) |
| Subject | `Citi Bike: pl_monthly_trips failed` |
| Headline | `The monthly Citi Bike trips run failed. See ctl.run_log for the failed step and its error.` |
| Save location | `ws-citibike-test`, existing item `act_citibike_alerts` (the form starts at "My workspace", which cannot hold Fabric items: pick the workspace first) |

Proved with `trip_month = 209901`: run `304b1c01` Failed, both levels of `ctl.run_log` hold the 404 message, the email arrived about 10 s after the failure with `itemName` and `jobInstanceId`. `jobEndTime` came through empty: the ItemJobFailed payload does not fill it. The wizard again kept its own subject ("Activator alert pl_monthly_trips_failed"); set it under **Edit details**.

## Rule `rush_hour_empty` (T050, Sun Dec 6, 2026)

A query rule, not a job-event rule. It runs a KQL query on a schedule and fires on each row the query returns.

| Setting | Value |
|---|---|
| Where | `kqs_citibike` (KQL queryset in `ws-citibike-dev`) → new tab with the query below → Run → **More…** → **Add alert** |
| Query | `fn_rush_hour_empty_15m() \| summarize stations = count(), station_names = strcat_array(make_list(station_name, 25), ", ") \| where stations > 0` |
| Run query every | 5 minutes |
| Rule name | `rush_hour_empty` |
| Condition: Check | On each event (the query returns one row only while some station has been empty for 15 minutes at rush hour) |
| Action | Email; To: `<alert-recipient>` picked from the list as above (the form prefills the sign-in name again) |
| Subject | `Citi Bike: stations empty at rush hour` |
| Headline | `Stations have had no bikes for the last 15 minutes at weekday rush hour. Names are in station_names below.` |
| Context | `stations`, `station_names` |
| Save location | `ws-citibike-test`, existing item `act_citibike_alerts` |

The source query lives in dev's KQL database and the rule in the test workspace: the form lists every workspace the user can write to, and the rule runs across workspaces. Settled in T050.

Testing outside rush hour: `fn_rush_hour_empty_15m` was replaced for the test by a copy with `in_rush = true`, the email was checked, and the function was restored from `kql/004_station_names_functions.kql`. In prod, point the rule at prod's KQL database (build it from prod's queryset) and delete the test rule.

## What I would do at scale

Keep the rule in Git with a shared mailbox or a Teams channel as the recipient, so nothing personal sits in the definition, and alert on all pipelines of a workspace from one stream of job events (Eventstream → Eventhouse → one rule grouped by `itemName`).

**Built in prod (T080, Tue Dec 8, 2026, 22:12 IST).** From prod's `kqs_citibike` (tab `q7_rush_hour_alert`, which arrived with the deploy) → Run → **Add alert**, the values above with Workspace `ws-citibike-prod` and Item `act_citibike_alerts`; the rule shows Running in prod, with the subject kept as typed this time. Before it, a check query in the same queryset (`station_status | summarize max(ingestion_time())`) returned rows from the last minute, which proves the queryset reads prod's database: unlike the dashboard (ADR-039), the deployed queryset needed no repointing. Bharat pressed **Create** (Claude's permission check refuses Create in prod). The test rule and its source folder `kqs_citibike` were deleted on Dec 8: a rule in test querying dev kept dev's Eventhouse awake and helped throttle the F4 for two days (`docs/cost-and-capacity.md` §5). Not fired on purpose; the first real check is the next weekday rush hour in New York.

**Gap found the same evening.** Prod's `act_citibike_alerts` holds `pl_daily_failed` and `rush_hour_empty` only. `pl_monthly_trips_failed` (above) exists only in test, watching dev's `pl_monthly_trips`, so prod's monthly run has no failure email yet. Build it in prod with the values in that section (Item `pl_monthly_trips` in `ws-citibike-prod`).

**Removed from prod for the trial (Wed Dec 9, 2026, 23:13 IST; ADR-041).** The query source folder `kqs_citibike` in prod's `act_citibike_alerts`, with `rush_hour_empty` in it, was deleted so nothing queries prod's KQL database every 5 minutes; stopping the rule alone left the source ingesting (Activator's "Ingestion Still Active" note). Query acceleration on prod's `station_scd2_sc` was turned off at 23:17 IST for the same reason. To run a demo window: turn acceleration on again (prod `kqldb_citibike` → Shortcuts → `station_scd2_sc` → Shortcut details → Acceleration state On, wait for Completion 100%), resume prod `es_station_status`, then rebuild the rule from prod's `kqs_citibike` tab `q7_rush_hour_alert` with the values in the table above (Workspace `ws-citibike-prod`, Item `act_citibike_alerts`). End the window in reverse: delete the rule's folder, acceleration off, pause the stream.
