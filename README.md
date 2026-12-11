# Citi Bike operations lakehouse on Microsoft Fabric

A data platform for New York's Citi Bike system, built end to end in Microsoft Fabric. It answers two questions:

1. **How does weather drive ride demand?** Trips per day and per hour against temperature and rain, for members and casual riders.
2. **Which stations run empty at rush hour?** Live: which stations have no bikes right now, and an email listing every station that has been empty for 15 minutes on a weekday morning (7 to 10) or evening (4 to 7), New York time.

Version 1.1 is in production (tag `v1.1.0`, December 11, 2026). Prod holds 24,033,921 trips for July to November 2026, the weather archive from July onwards plus a five-day forecast, the station history, and a live feed of about 2,500 stations a minute when the stream runs. Version 1.1 added hourly station history in the warehouse (`fact.station_hour` and the report page Empty at rush hour), the forecast source, a Dataflow Gen2 for the weather codes, table maintenance, a tuning pass and governance.

![Architecture](docs/img/architecture.png)

## What it looks like in prod

The report page Demand and weather, on the Direct Lake model over `wh_gold` (Dec 8, 2026):

![Demand and weather in prod](docs/img/report-demand-weather.png)

The Real-Time Dashboard `rtd_citibike_live` on the Eventhouse, refreshed every minute (Dec 8, 2026):

![Real-Time Dashboard in prod](docs/img/realtime-dashboard.png)

How the items connect in the prod workspace, from Fabric's own lineage view (`wh_gold` and `sm_citibike` carry the Promoted badge): [lineage-prod.png](docs/img/lineage-prod.png).

## What it is made of

| Part | In Fabric | What happens there |
|---|---|---|
| Sources | three public feeds | Open-Meteo weather (REST, JSON), Citi Bike's GBFS station feeds (REST, JSON, one polled every 60 seconds) and the monthly trip files (zipped CSV, about 1 GB a month) |
| Bronze | lakehouse `lh_bronze` | every response kept as a file, then loaded as Delta rows with lineage columns |
| Silver | lakehouse `lh_silver` | PySpark: typed, flattened and de-duplicated; station history as SCD Type 2; failing rows go to quarantine tables |
| Gold | warehouse `wh_gold` | a T-SQL star schema (`dim.date`, `dim.weather_hour`, `dim.station`, `dim.region`, `fact.trip`), reporting views, control tables, data-quality results, row-level and column-level security |
| Live path | Eventstream, Eventhouse (KQL), Activator | station status every minute, the latest state per station, the rush-hour alert |
| Serving | Direct Lake semantic model, Power BI report, Real-Time Dashboard | the two questions and the live view |
| Delivery | GitHub, pull requests, a three-stage deployment pipeline | `dev`, `test` and `prod` workspaces; `main` matches prod |

## One day's run

`pl_daily` runs at 11:30 IST in prod. It makes one `run_id` and passes it to every step, so one run is one row in the health view.

1. **Weather.** The archive API is asked for every day since the watermark, minus seven days, because Open-Meteo revises recent hours. The JSON lands in `lh_bronze`, is loaded as rows, then exploded to one row per hour in silver with a MERGE that only takes a better or newer row. A second run with nothing new writes 0 rows.
2. **Stations.** The GBFS `station_information` and `system_regions` files land in bronze. Silver keeps the station history as SCD Type 2: a changed station is closed and a new version opened, a missing one is closed.
3. **Gold.** Stored procedures load each dimension by deleting and inserting its window in one transaction. The warehouse reads silver by three-part name.
4. **Checks.** `dq.usp_run_checks` compares gold with silver, checks keys and unknown-member shares, and writes every result to `ctl.dq_result`. A failed error check fails the run.
5. **Logging.** Every step opens and closes a row in `ctl.run_log`. A failure closes the step as failed with its error, ends the pipeline as failed, and Activator mails within seconds.

Trips run monthly in `pl_monthly_trips` (07:00 IST on the 8th): stage the zip, unzip, load the month's CSVs as text into bronze with `replaceWhere trip_month`, clean them in silver, then `fact.trip` with each ride's station looked up as of its start time.

## Numbers

| What | Number | Where it comes from |
|---|---|---|
| April 2026 trips, bronze | 3,860,371 rows = CSV lines minus headers, twice | T030, T031 |
| April 2026 trips, silver | 3,859,605 kept, 766 quarantined (durations under a minute or over a day, mostly) | T041 |
| Trips whose start station matches a station version | 97.4% | T043 |
| April 2026 trips a region-71 analyst can see (row-level security) | 3,740,016 | T072 |
| Weather hours in dev, run 1 / run 2 | 5,904 / 0 | T035 |
| `pl_daily` in dev, two green runs | 272 s and 268 s | T064 |
| `pl_backfill`, one month in test / three months in prod | 8 min 16 s / 24 min 10 s | T080 |
| Stations per poll | 2,519 | T046 |
| One live path (Eventstream + Eventhouse), share of an F4 over 24 hours | 81% (Eventhouse 58%, Eventstream 23%) | T047 |
| KQL join to silver stations, accelerated shortcut vs plain | median 0.372 s vs 0.492 s | T048 |
| Prod trips, July / August / September 2026 | 4,992,008 / 5,244,973 / 4,981,785, together 15,218,766 | T080 |
| Prod trips a region-71 analyst can see | 15,025,192 | T080 |
| Tests in CI | 355 | PR #4 |

## Decisions worth reading

The full list, each with what was turned down, is in [`docs/decisions.md`](docs/decisions.md). The ones I'd pick out:

- **Build in passes, not layers (ADR-029).** With a fixed end date, one source finished end to end is worth more than three half-built layers. Weather went to prod first (`v0.1.0`), trips and the live view second (`v1.0.0`).
- **Stage the zip, then unzip (ADR-027).** A single Copy with ZipDeflate fails on an HTTP source because it can't seek. A spike found this before any pipeline existed.
- **A station's first version opens in 1900 (ADR-028).** The station history starts after the trips we loaded, so without this every older ride would point at the unknown station.
- **Lakehouse reads through `sp_executesql` (ADR-033).** The deployment builds the warehouse as a SQL project, and the build rejects a static reference to a lakehouse table.
- **Rebind by name after each deploy (ADR-034, ADR-035).** Deployed pipelines and the semantic model kept dev's warehouse. A post-deploy notebook rebinds the pipelines, and a deployment rule rewrites the model, so no stage id is in the repo.
- **Security members only where there is no Git link (ADR-038).** Fabric's Git export wrote a database user named after a sign-in. Role membership now lives only in test and prod.

## Security

The analyst gets item permission Read on `wh_gold` and nothing else: no workspace role, because Viewer would also open the lakehouses' SQL endpoints. Inside the warehouse, the role `region_analyst` can read `dim`, `rpt` and 13 columns of `fact.trip`. Exact start and end times are denied, `ride_id` is masked, and row-level security limits the analyst to their region. The predicate lets anyone with CONTROL through, because Fabric filters `db_owner` too and the pipelines would otherwise see nothing. One side effect: because the warehouse applies row-level security, the Direct Lake model falls back to DirectQuery for the analyst's queries (ADR-012). Scripts: [`sql/security/`](sql/security/).

## CI/CD

`dev` is connected to the dev workspace. A pull request from `dev` to `main` has to pass five checks (tests, lint, JSON, a hard-coded value scan, the backlog check), then `dp-citibike` promotes dev to test to prod. Only item definitions move. Each stage loads its own data, and [`docs/runbooks/release.md`](docs/runbooks/release.md) lists the hand steps after a deploy. Notebook code is tested in CI by importing the `.py` file Fabric writes to Git, on PySpark 4.1.1 to match Fabric Runtime 2.0.

## Cost

₹0. Everything ran on the Fabric trial in my own tenant with no Azure subscription attached, so nothing could bill. The trial capacity is an F4. One live path alone used 81% of it over a day. On release day (Dec 6) the stream, the three-month backfill and the deploys together pushed it past 100%, and Fabric refused interactive work, the semantic model's deploy included, for more than a day while the overage burned down. Since then both streams are paused before a release, and the dev stream stays off. A pay-as-you-go F2 for demos would cost about ₹45 an hour with GST; the guardrails are in [`docs/cost-and-capacity.md`](docs/cost-and-capacity.md).

## Fabric and Databricks, from building both

My first project, [olist-azure-lakehouse](https://github.com/BDhabekar/olist-azure-lakehouse), is on Azure Data Factory and Databricks.

| | Olist on Databricks | Citi Bike on Fabric |
|---|---|---|
| Compute | clusters I size, start and stop | one shared capacity, nothing to start |
| Orchestration | Azure Data Factory | Fabric pipelines |
| Gold | Delta tables in Unity Catalog | a T-SQL warehouse with its own security |
| Reporting | separate | Direct Lake, same workspace |
| Streaming | not built | Eventstream, Eventhouse, Activator |
| Release | Azure DevOps pipelines | Git integration and deployment pipelines |
| Sharp edges I hit | cluster cost and start time | endpoints that don't rebind, a model that kept reading dev, a Git export that included a user, capacity throttling |

## Known gaps

- Hourly station history in prod is empty for now. The prod stream was paused on Dec 9, 2026 to save trial capacity, and turning on OneLake availability did not copy the polls already in the Eventhouse, so `fact.station_hour` fills from the next time the stream runs. Dev holds the worked example.
- Two version 1.1 tasks were dropped to publish sooner: planted-fault error drills (T069) and an on-screen demo of the Direct Lake fallback (T083).
- Alert rules are built by hand per stage, because a rule stores its recipient in plain text.
- The trial ends late December 2026. The repo keeps the whole project; a live demo after that would need a paid capacity.

## At 100 times the scale

Groups instead of single users for access, with the region mapping fed from the identity provider. Streaming on its own capacity. The monthly trip load partitioned by day and loaded in parallel, with table maintenance scheduled. Alert rules in Git with a shared mailbox. Releases through `fabric-cicd` with a service principal instead of the portal.

## Where to read

| If you want | Open |
|---|---|
| The design on one page | [`docs/architecture.md`](docs/architecture.md) |
| Why each choice was made | [`docs/decisions.md`](docs/decisions.md) |
| Every table, column and key | [`docs/data-contracts.md`](docs/data-contracts.md) |
| The sources, their limits and licences | [`docs/sources.md`](docs/sources.md) |
| Each environment and who may do what | [`docs/environments.md`](docs/environments.md) |
| The backlog: epics, features, stories, tasks | [`backlog/`](backlog/README.md) |

## How it was built

Planned as an agile backlog mirrored to Azure Boards; a task is done when its acceptance checks hold against real evidence. Built with an AI assistant (Claude), as the Olist project was.

## Data and licence

Trip data from Citi Bike under the [NYCBS Data Use Policy](https://www.citibikenyc.com/data-sharing-policy); live station data from Citi Bike's public GBFS feed; weather data by [Open-Meteo.com](https://open-meteo.com/) (CC BY 4.0). Icons in the architecture picture: [Tabler Icons](https://github.com/tabler/tabler-icons) (MIT). Code: [MIT licence](LICENSE).
