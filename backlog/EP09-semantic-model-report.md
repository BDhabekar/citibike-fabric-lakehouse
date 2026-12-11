# EP09 · Semantic model and report

**Goal.** A Direct Lake semantic model on `wh_gold` and a three-page report that answer the two business questions. Claude does the modelling and report work (ADE HQ ruling of Oct 17: Power BI formatting is not his focus); Bharat does the clicks only Fabric can take.
**Done when.** The report is in prod through the deployment pipeline: Pipeline health and the weather visuals with `v0.1.0`, the trip visuals with `v1.0.0`, and the page Empty at rush hour with `v1.1.0`.

## FT25 · Semantic model and report

### US028 · Answers on one page each
As an operations lead, I want one page for demand against weather, one for empty stations and one for pipeline health, so that each question is answered at a glance.
- The model is Direct Lake; the report shows NY time and the Open-Meteo attribution.

#### T081 · `sm_citibike`: Direct Lake model, relationships and measures
- **Story:** US028
- **ADO:** #144
- **Owner:** Claude builds
- **Estimate:** 60 min
- **Sprint:** 4
- **Depends on:** T061
- **DP-700:** 3.1
- **Status:** done
- **Read first:** docs/data-contracts.md §5, docs/decisions.md ADR-012, docs/conventions.md §8–9
**Do**
1. Bharat: `wh_gold` → New semantic model → `sm_citibike`, tables `dim.date`, `dim.weather_hour`, `ctl.run_log`, `ctl.dq_result`; commit the workspace. These are the tables pass B loads. `dim.station`, `dim.region` and `fact.trip` join in T080 (pass C); `fact.station_hour` in T060 and `dim.weather_code` in T056 (version 1.1). *Done by Claude on Dec 4, 2026: the warehouse's Home ribbon has the button without a label (third of the right-hand group); the dialog offers Direct Lake on OneLake or on SQL and defaults to SQL for a warehouse, which ADR-012 wants. Workspace commit `d560bbe`.*
2. Claude (protocol §9) edits the TMDL: the relationship date to weather hour by local date key, `dim.date` marked as date table, measures (Run success rate, Failed checks, Avg temperature, Wet hours; names and units by `docs/conventions.md` §8), formats, hidden technical columns. Added with their tables later: date and station to `fact.trip`, weather hour to trips by `start_hour_utc`, region to station, and the measures Trips, Member share, Avg duration min and Wet-hour trips share (T080); the station-hour relationships and Minutes empty at rush, Stations empty at rush (T060); weather code to weather hour (T056). *Done: edited in the files Fabric committed, sent to dev with Update Semantic Model Definition from `nb_t036_scratch` (`docs/conventions.md` §9, second route), workspace commit `536ee3b`. Fabric's files equal the edit except the order of two properties and the quoting of one format string.*
3. Bharat pushes and presses Update all; refresh (framing) the model; mark it Promoted. *Done without a push: the definition went in through the API, the refresh (framing) through the Power BI REST API (Completed), Promoted in the model's settings with Make discoverable cleared (Fabric ticks it with Promoted).*
**Acceptance**
- [x] The model opens in Direct Lake mode; every measure returns a value on a card. *`INFO.VIEW.TABLES()`: all four tables Direct Lake; a DAX query returned Run success rate 76.9% (10 of 13 runs), Failed checks 4 (of 33), Avg temperature 18.3 °C, Wet hours 717 (5,928 hours, 730 days). The values were read from a query, not from card visuals: the cards come with T082's Pipeline health page.*
- [x] The relationship and the four measures match step 2. *`INFO.VIEW.RELATIONSHIPS()`: weather_hour[date_key_local] many to one date[date_key], one direction, active; per month the measures differ (April 67 wet hours, July 141), so the filter flows. `date` has DataCategory Time and `date` as key.*
**Result:** sm_citibike in dev: Direct Lake on SQL over wh_gold (date, weather_hour, run_log, dq_result), relationship weather_hour.date_key_local to date.date_key, date table marked, measures Run success rate 76.9%, Failed checks 4, Avg temperature 18.3 °C, Wet hours 717 read by DAX query (cards come with T082), Promoted; workspace commits d560bbe, 536ee3b

#### T082 · `rpt_citibike_ops`: the report, built page by page
- **Story:** US028
- **ADO:** #145
- **Owner:** Claude builds
- **Estimate:** 90 min
- **Sprint:** 4
- **Depends on:** T081
- **DP-700:** 1.2
- **Status:** done
- **Read first:** docs/architecture.md §1, docs/conventions.md §8–9
**Do**
1. Bharat creates an empty report on `sm_citibike` named `rpt_citibike_ops` and commits. *Done by Claude on Dec 4, 2026, differently: the model's New report button opens a pop-up, which the built-in browser blocks, so the report was created whole with Items - Create Report from the scratch notebook `nb_t082_scratch` (`definition.pbir` by connection to the model id looked up at run time). Fabric commits it with `byPath` `../sm_citibike.SemanticModel` and adds the base theme file itself.*
2. Claude writes the PBIR pages that pass B has data for: **Pipeline health** in full (runs per day by status, failed checks table, last successful run) and **Demand and weather** with its weather visuals (daily temperature line, wet hours per day). Footer: "Weather data by Open-Meteo.com" and "Trip data: Citi Bike (NYCBS Data Use Policy)". *Done: 20 PBIR files written by a script and checked against Microsoft's JSON schemas before sending. The page needed measures the model did not have: Runs succeeded, Runs failed, Runs open (by NY start date, no relationship needed), Last successful run and Checked at (NY time) (UTC to NY time with the US daylight-saving rule) and Weather hours (filters days without weather off the wet-hours axis). They were added to `sm_citibike` in the same run (conventions §9, second route). Workspace commit `d22e9b4`.*
3. Bharat pushes, Update all, checks both pages in dev. They reach prod with the first release (T079). *Done without a push: both pages checked in dev in the browser; Fabric's committed files equal the generated ones.*
4. Later, with their data: the trip visuals of **Demand and weather** (daily trips line with temperature, trips by wet/dry hour, member vs casual) in T080; the page **Empty at rush hour** (top 20 stations by rush-hour minutes empty, region slicer, hour-of-day heat map) in T060, version 1.1.
**Acceptance**
- [x] Both pages render in dev with data; screenshots filed for the README. *Pipeline health: Run success rate 76.9%, Failed checks 4, Last successful run "2026-12-04 10:56 NY time, pl_post_deploy", runs per day Dec 3 three succeeded, Dec 4 seven succeeded and three failed, four failed checks listed. Demand and weather: 18.4 °C, 717 wet hours, daily temperature line and wet-hours columns from April 1 to Dec 3. Screenshots in portfolio-hq `evidence/2026-12-04/T082-3`, `T082-4`.*
**Result:** rpt_citibike_ops in dev on sm_citibike: Pipeline health (76.9%, 4 failed checks, last successful run in NY time, runs per day by status, failed checks table) and Demand and weather (date slicer, 18.4 °C, 717 wet hours, daily temperature line, wet hours per day), Open-Meteo and Citi Bike attribution; created through Items - Create Report (New report pop-up blocked); model measures added for the page; workspace commit d22e9b4

#### T083 · Direct Lake framing and fallback, shown
- **Story:** US028
- **ADO:** #146
- **Owner:** Bharat builds (Claude guides)
- **Estimate:** 30 min
- **Sprint:** 6
- **Depends on:** T072, T081
- **DP-700:** 3.1, 3.3
- **Status:** dropped
- **Read first:** docs/decisions.md ADR-012, ADR-013
**Version 1.1 (ADR-029).** Not in version 1.0; built after T080, and only if the trial still has days left.
**Do**
1. Claude explains framing (what a refresh does in Direct Lake) and why warehouse RLS sends queries to DirectQuery.
2. Load a new day, see the report unchanged until the model is refreshed, refresh, see it change.
3. With Performance analyzer (or the model's query view), show one visual answered in Direct Lake for Bharat and in DirectQuery when the analyst's RLS applies.
**Acceptance**
- [ ] Both behaviours seen and screenshotted; the explanation is in the explained notes and becomes a README paragraph.
**Result:** Dropped, not built (Bharat, Fri Dec 11, 2026: finish and publish first). Direct Lake's fallback to DirectQuery under warehouse RLS is explained in ADR-012 and the README, not shown on screen.
