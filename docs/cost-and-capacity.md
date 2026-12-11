# Cost and capacity

## 1. The build costs ₹0, and nothing can bill by accident

- The project runs on the **Fabric trial capacity**: 60 days, no credit card. The capacity Fabric actually gave is **4 capacity units (an F4)**, not 64 (see ADR-023). [Microsoft Learn: Fabric trial capacity](https://learn.microsoft.com/en-us/fabric/fundamentals/fabric-trial) and [Get started with Microsoft Fabric](https://microsoft.com/microsoft-fabric/getting-started), read Oct 23, 2026.
- The trial lives in Bharat's own tenant (`bharat-ade`). **No Azure subscription is attached to Fabric during the build.** The tenant's own Azure subscription is expired, so there is no payment method anywhere in the path. A bill is impossible, not just unlikely.
- GitHub Actions is free for public repositories, and private repositories on GitHub Free get 2,000 minutes a month. CI here uses a few minutes a day.
- The only money in the plan is the DP-700 exam fee (₹4,865 in the ADE plan; check the price, and any free-voucher offer, at booking).

## 2. Trial facts that shape the plan

| Fact | What it means here |
|---|---|
| 60 days from the day it starts | Started in T004. The start and end dates are written in §6 below the same day. |
| 4 CU, the size of an F4 (read in the Admin portal on Oct 26, 2026; the size cannot be changed) | An F4 is twice an F2 and 1/16 of the F64 first assumed. Whether it is enough is ADR-023 (Proposed). Timings seen on the trial are **not** what a larger capacity would give. Say so in interviews. |
| Needs a per-user Power BI licence | The free Fabric licence, taken in T003. The trial includes a Power BI individual trial. |
| When it ends | Workspaces drop off the capacity. Content is kept for 7 days and can be reattached to a paid capacity in that window, then it is gone. |
| Cannot be restarted once cancelled | Never press Cancel trial. |

**Durable record.** Everything that matters is in Git from T011 onwards (items as code, docs, tests, screenshots in ADE HQ). When the trial ends, the repo still shows the whole project. A live demo after that is the only thing that would need money (§3).

## 3. If a live workspace is ever needed after the trial (pay-as-you-go F2)

Do not do this without a written decision. These are the numbers to decide with.

**Rates.**

| Item | Rate | Source and confidence |
|---|---|---|
| F2 capacity, US regions (East US, West US 2) | $0.18 per CU-hour → **$0.36 an hour** for F2 | several pricing guides dated Oct 2026; consistent with each other |
| F2 capacity, Central India | $0.20 per CU-hour → **$0.40 an hour** | one pricing guide, Oct 2026: **unverified**. The Azure portal shows the exact INR price when the capacity is created; read it there first |
| Billing granularity | per second, 1-minute minimum | Microsoft pricing page |
| Paused capacity | no compute charge; storage still billed | Microsoft Learn, OneLake consumption |
| Pausing after a burst | any smoothed usage above the F2 size is billed at once when you pause | Fabric community, accepted answer |
| OneLake storage | about $0.023 per GB a month; soft-deleted data billed the same | community answer: **unverified**; check the pricing page for the region |
| Power BI Pro (needed to share reports on a capacity smaller than F64) | about $14 per user a month list | **check the India price at purchase** |
| Exchange rate used below | 1 USD = ₹94.81 | mid-market, Oct 23, 2026 |
| GST | 18% added on Indian invoices | **assumption**; confirm on the first invoice |

**What an F2 in Central India would cost** (at the unverified $0.40 an hour):

| Use | Hours a month | Before GST | With 18% GST |
|---|---|---|---|
| One hour | 1 | ₹38 | ₹45 |
| A few demos and interview screen-shares | 10 | ₹379 | ₹447 |
| Two hours every day | 60 | ₹2,275 | ₹2,685 |
| **Left running by mistake for a month** | 730 | **₹27,684** | **₹32,667** |
| Storage for about 20 GB, every month, even paused | | ₹44 | ₹51 |

The last capacity row is the trap. Every guardrail below exists to stop it.

## 4. Guardrails, if a paid capacity is ever created

1. **F2 only.** Never a larger SKU, never a reservation (a reservation bills every hour for a year whether used or not).
2. **Budget first.** Before the capacity exists, a ₹500 monthly budget on the subscription, alerts at 50%, 90% and 100% to Gmail, and the same mail checks ADE HQ already runs.
3. **Paused by default.** Resume for a session, pause at the end of it. Write the resume and pause times in the ADE HQ log.
4. **A nightly automatic pause.** An Azure Automation runbook (or a Logic App) suspends the capacity at 23:00 IST every night, so a forgotten resume costs one evening, not a month. Built and tested before the first resume.
5. **No always-on streaming.** The Eventstream is stopped and the Eventhouse has no minimum consumption set (the switch is now called Capacity Planner on the Eventhouse ribbon, "previously known as Always-on" per Microsoft Learn, "Schedule smart Eventhouse capacity control"; read Off on `eh_citibike` in T045, Dec 2, 2026). The live path is a trial-only feature unless a decision says otherwise.
6. **No extra billing switches.** Autoscale Billing for Spark off. Capacity overage (preview, billed at three times the pay-as-you-go rate) off. OneLake disaster-recovery storage off.
7. **Read the cost by meter** the day after every use (the habit from the Olist project).

## 5. Capacity use during the trial

The trial has no price, but it has a size. Watch it in the Capacity Metrics app (installed in T005):

- Run notebooks on the starter pool, and never leave a session running: stop it from the notebook toolbar when a sitting ends.
- The live Eventstream polls every 60 seconds, all day. In dev it was stopped on Thu Dec 3, 2026, right after the T047 reading below (Bharat's choice); it runs in dev again only for T048 to T050, and T050 stops it. It runs continuously only in prod.
- If the metrics app shows throttling, the fix is fewer concurrent jobs, not a bigger capacity.

**Baseline read in T005 (Tue Oct 27, 2026; Compute page, 14-day view, data from Oct 26).** SKU F4 (the app labels it FTL4), average utilization 7.62%, peak 10.04%, no throttling, nothing rejected. Almost all of it came from one practice notebook session of about 2 h 21 min: 33,937 of the 34,705 CU-seconds in total. The lakehouse and its SQL endpoint spent the rest. With no work running, usage is near zero, so read 7.62% as the cost of one sitting, not an idle level. An F4 holds 4 x 86,400 = 345,600 CU-seconds a day, and 34,705 / 345,600 = 10.04%, which is exactly the peak: background work is spread over about 24 hours (from memory, unverified), so the peak is the sitting's total divided by a day's capacity. Rough budget: about ten sittings of that size a day before 100%, fewer when sittings overlap. This is the measured input for ADR-023 option (a). The app's own workspace is of type Power BI Pro (Workspace settings → Workspace type, Oct 27, 2026), so it is not assigned to the trial capacity and its refreshes do not spend F4 CU (my reading of the workspace type; Microsoft advises a Pro workspace for this reason). Source: Microsoft Fabric Capacity Metrics app, Compute page, read Oct 27, 2026.

**Live stream, 24-hour reading (T047, read Thu Dec 3, 2026).** `es_station_status` has landed a poll a minute in `kqldb_citibike` since about 10:06 UTC on Wed Dec 2 (15:36 IST). Read on the Capacity Metrics app's TimePoint Detail page for the timepoint 21:24:00 IST on Thu Dec 3 (15:54 UTC; the app shows local time), whose background list holds every background operation smoothed into that timepoint, which is the 24 hours before it. The whole window falls after the stream started.

| Item | CU-seconds in 24 h | Share of 345,600 | Average CU |
|---|---|---|---|
| Eventstream `es_station_status` | 79,608 | 23.0% | 0.92 |
| Eventhouse `eh_citibike` (EventHouse UpTime) | 200,460 | 58.0% | 2.32 |
| Stream path together | 280,069 | 81.0% | 3.24 |
| Everything on the capacity in that window | 280,110 | 81.1% | 3.24 |

- Eventstream by operation: Connector per vCore-hour 52,790 (15.3%), Eventstream per hour 19,181 (5.6%), Data traffic per GB 7,637 (2.2%), Processor per hour 0 (my reading: direct ingestion runs no processor), OneLake reads about 0. All three billed operations run for the full 86,400 seconds, so this part is flat whatever the stream carries.
- Eventhouse: 1,431 UpTime operations, 85,680 seconds of uptime in the window. The minutes on screen were 255 CU-seconds each, which is 4.25 CU, the smallest minimum-consumption size Microsoft lists for an Eventhouse (Learn, "Manage and monitor an eventhouse"); the window's average is 2.32 CU, so many minutes billed less. Why, I did not check. Microsoft's page: UpTime counts the seconds an Eventhouse is active against the virtual cores autoscale gives it (Learn, "Eventhouse and KQL Database consumption", read Dec 3, 2026).
- KQL database, queryset and lakehouses together: 41 CU-seconds.
- Throttling 0 seconds, nothing rejected, no overage carried forward. The 14-day peak on the Compute page is 82.23%, which I read as this steady level plus the T047 build sitting.

**What it means.** While the dev stream runs, 81% of the F4 is spoken for before any other work: about 65,500 CU-seconds a day are left, near two notebook sittings the size of T005's (34,705). A second copy of the stream path (prod, from T079) would need another 81%, so the two cannot run together on this capacity. Stopping only the Eventstream saves at most 23%; the Eventhouse is the larger part. Whether the Eventhouse stops billing when nothing is ingested or queried was not tested. Source: Microsoft Fabric Capacity Metrics app, Compute and TimePoint Detail pages, read Dec 3, 2026 (evidence in the private notes, T047-11 to T047-16).

**Throttled on release day (T080, Sun Dec 6, 2026).** The first deploy of version 1.0 to test was refused at 10:58 IST with `PFE_FABRIC_THROTTLED` ("your organization's Fabric compute capacity has exceeded its limits"). The Capacity Metrics app's Health page read: state Interactive Rejection, average utilization 49.71% over 24 hours, P95 interactive delay 94.94%, P95 interactive rejection 94.92%, P95 background rejection 57.69%; the CU chart had climbed to 100% from about noon on Dec 5. Over 14 days the largest items were the two Eventhouses and the two Eventstreams (dev and prod); the dev Eventstream had run again for T048 to T050 on top of prod's, and the morning's pass C work added to the 24-hour window. While the capacity was in interactive rejection the Eventstream editor's buttons (Deactivate all, Edit) were greyed out in both workspaces, so the stream could not even be paused. A deploy at 11:53 IST without the semantic model and the report went through (24 items, 12:03 IST); the model's export stayed refused (`Dataset Workload failed to export the dataset`) at 12:53 and again at 14:07 IST, after the prod backfill (about 24 minutes of Spark) had added its own background load to the 24-hour window. Pipelines ran throughout, because they are background work. Lesson: on an F4, one always-on stream path leaves room for little else, and two leave none; plan releases with the dev stream off and give the capacity a quiet day before a release. Source: Capacity Metrics app, Health and Compute pages, read Dec 6, 2026 (evidence T080-6 to T080-8 in the private notes).

**Still throttled that evening, and the prod stream paused (T080, Sun Dec 6, 2026).** At 20:31 IST the model's export was refused again. The Health page read Interactive Rejection with a 24-hour average of 88.74%, P95 interactive rejection 347.49% and P95 background rejection 87.36% (100% of that last one would start refusing pipelines too). The TimePoint Detail page for 17:55 IST put background work alone at 122.99% of the F4, so nothing was being paid back: 100.47 minutes of carryforward, growing, with Kusto (the Eventhouses) and the prod Eventstream the largest shares. The day's Spark and warehouse work stays in the 24-hour window until it rolls off, but the stream path keeps adding to it every minute, so waiting alone would have taken days. Deactivate all was greyed out again, so the prod Eventstream was paused through the REST call Topology - Pause Eventstream from a dev scratch notebook (answer 200, source Paused), which is a control-plane call and was not refused. It is resumed with Topology - Resume Eventstream after the model and report are deployed. Lesson for a 4 CU capacity: pause the stream before a release day, not during one; the portal button is gone once the capacity is in interactive rejection, the REST call is not. Source: Capacity Metrics app, Health and TimePoint Detail pages, read Dec 6, 2026; Microsoft Learn, "Topology - Pause Eventstream" (Fabric REST API reference, read Dec 6, 2026).

**What it took to get out (T080, Dec 7 to 8, 2026).** The pause alone was not enough: dev's Eventhouse kept billing uptime every minute with its stream already paused, because two dev-only readers kept it awake. Test's Activator rule `rush_hour_empty` queried dev's KQL database every 5 minutes (T050), and the OneLake shortcut `station_scd2_sc` in dev had query acceleration on (T048). Prod's `pl_daily` schedule was turned off as well. With those stopped on Dec 7 (rule at 09:05, acceleration at 09:07, schedule at 08:53 IST), the last hour fell to 82.81% by 15:08 and 61.37% by 22:00, while the overage burned down slowly: 406 minutes at the 19:48 timepoint. By the 07:36 IST timepoint on Dec 8 the 60-minute interactive figure was 136.90% (249.99% at 04:43), falling about 38 points an hour, and the model and report deploy started at about 09:04 IST went through: test at 09:23, prod at 09:27. Then the schedule and prod's stream were turned on again; the test rule was deleted (it is rebuilt against prod's own database), and acceleration stays off in dev. Lesson: on a small capacity, find every reader of an Eventhouse before you pause it, because the stream is not the only thing that keeps it awake; and anything in test or prod that queries dev ties the stages' costs together. Source: Capacity Metrics app, Health page (last hour) and the Throttling chart's interactive rejection line, read Dec 7 and 8, 2026 (evidence T080-40 to T080-57).

**Throttled again in version 1.1 (Wed Dec 9, 2026).** The model's workspace commit was refused at 17:49 IST (`PFE_FABRIC_THROTTLED`, the Dataset workload's export), and even the Fabric REST call that lists a pipeline's activity runs answered 429 `CapacityLimitExceeded` at about 19:10 IST. Health at 17:45 IST, last hour: Interactive Rejection, 108.59% average, P95 interactive rejection 136.14%, background rejection 64.33% (24 hours: 86.04%). TimePoint Detail for 15:13 IST put background at 107.37% of the F4: prod `eh_citibike` UpTime 20.80%, prod `es_station_status` about 22.9% (connector 15.17%), dev `eh_citibike` 8.40% with dev's stream paused since 13:55 IST (my reading, not checked: the day's Spark reads through the new `kql_station_status` shortcut kept it awake), the day's scratch-notebook sittings 6.09%, dev's stream about 3.4% still being smoothed out. The 14-day item list has dev `eh_citibike` first at 716,974 CU-s, prod `eh_citibike` 460,368 and prod `es_station_status` 212,500. Prod's Eventstream source was paused at about 17:55 IST with Topology - Pause Eventstream from `nb_t082_scratch` (200; source Paused, KQL destination Running), Bharat's choice of cut; it is resumed before the version 1.1 release and the T084 screenshots. Background work was not refused: `pl_post_deploy` in dev ran green at 18:57 IST. Lesson, again: on an F4 the prod stream path alone is about 44% of the capacity, so one day of building in dev on top of it is enough to tip interactive work into rejection. Source: Capacity Metrics app, Health and TimePoint Detail, read 17:45 to 17:50 IST (evidence V11-1 to V11-3 in portfolio-hq).

**What a daily run costs (T068, Fri Dec 11, 2026).** Prod `pl_daily` at 11:30 IST ran 8 min 55 s (31 activities, the four notebooks 5 min 08 s of it). TimePoint Detail for 13:58:30 IST, whose background list holds the 24 hours before it, gives the run 4,532.45 CU-seconds: warehouse and SQL endpoint 2,024.64 (44.7%), pipelines 1,177.32 (26.0%, 20.16 CU-seconds per activity run plus data movement), notebooks 1,008.90 (22.3%, about 4.0 CU for every second each runs), lakehouse OneLake operations 321.59 (7.1%); throttling 0. That is 1.31% of an F4's day (345,600) and would be 2.62% of an F2's (172,800). So the batch is not what sized this capacity: the stream path is. With prod's Activator query source deleted and acceleration off (ADR-041), the 24-hour average had fallen to 10.14% by the morning, with nothing throttled or rejected. Source: Capacity Metrics app, Health, Compute and TimePoint Detail pages; Monitoring hub; Spark application monitoring; read Dec 11, 2026 (evidence T068-1 to T068-6 in the private notes).

**High concurrency for pipelines does not fit this F4 (T070, Fri Dec 11, 2026).** The baseline dev `pl_daily` (15:15 to 15:28 IST, 12 min 56 s) lost about 80 seconds when `nb_silver_status_hourly` could not get a Spark session ("TooManyRequestsForCapacity", HTTP 430) because the previous notebook's session had not been released, and waited out its 60-second retry. Sharing one session across the silver notebooks looked like the cure: the workspace setting "High concurrency for pipeline running multiple notebooks" was turned on and the four silver notebook activities got the session tag `citibike_silver`. The run that followed (15:36 IST) failed after 5 min 31 s: with the setting on, the two bronze notebooks (default lakehouse `lh_bronze`) were packed into their own high-concurrency session, which stayed alive after they finished and held the capacity's only Spark slot, so `nb_silver_weather` (default lakehouse `lh_silver`, which cannot join that session) was refused twice with the same 430. The setting was turned off again at about 15:45 IST and the tags were taken out of the definition in Git. Lesson: on a capacity that runs one Spark session at a time, high concurrency only helps if every notebook in the pipeline can share one session (same default lakehouse, same environment and Spark settings); otherwise an idle shared session blocks the next one. Source: Microsoft Learn, "Configure high concurrency mode for notebooks in pipelines" and "Notebook activity" (session tag), read Dec 11, 2026; Monitoring hub error details (evidence T070-2 and T070-5 in the private notes).

## 6. Trial dates (filled in by T004)

| | |
|---|---|
| Trial started | Mon Oct 26, 2026, about 02:21 IST (the capacity's own name carries 2026-10-25 20:51 UTC) |
| Trial ends | about Fri Dec 25, 2026 (60 days from the start; the Admin portal showed 59 days left at 09:15 IST on Oct 26) |
| Region chosen | Central India (the default offered; no choice was needed) |
| Capacity size | 4 CU (F4), cannot be resized |
| Last day to finish screenshots, publish and DP-700 practice on live items | Fri Dec 18, 2026 (trial end minus 7 days) |
