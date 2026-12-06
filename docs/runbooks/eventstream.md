# Runbook · `es_station_status`, the live station poller

*Written in T046 (Wed Dec 2, 2026) and followed step by step for the first build in `ws-citibike-dev` the same afternoon. Source settings come from spike T013 (`docs/risks.md`, R1 spike result). Microsoft pages read on Dec 2, 2026: "Add HTTP source to an eventstream (preview)" (last updated Apr 7, 2026), "Add an Eventhouse destination to an eventstream" (last updated Oct 7, 2025) and "Get data from Eventstream" (last updated Sep 14, 2026). Where the screen differed from those pages, the step says so.*

## Why this is a runbook and not a Git item

The HTTP source is a preview connector. Microsoft says it supports no CI/CD, neither Git integration nor deployment pipelines, and that exporting or importing an Eventstream holding it through Git may fail. ADR-007 accepts that: `es_station_status` is the one item built by hand, once in dev and once in prod, from this page. Everything it feeds (tables, JSON mapping, parse function, update policy in `kql/001_tables_and_policies.kql`) is in Git, so the hand-built part is only the poller and its wiring.

## Before you start

- The workspace holds the Eventhouse `eh_citibike` with the KQL database `kqldb_citibike`, and `kql/001_tables_and_policies.kql` has been run in it (T045 in dev; T079 in prod). Check in a queryset on that database: `.show table station_status_raw ingestion mappings` lists `station_status_raw_json` with `[{"column":"payload","path":"$"}]`.
- You are signed in to Fabric as the tenant admin, Admin or Contributor on the workspace.
- Cost: trial capacity, ₹0. Polling every 60 s uses capacity units all day (T047 measures how many). In dev, run the stream only while a task needs it (T048 to T050, `docs/environments.md`); the dev stream path uses 81% of the F4 (T047, `docs/cost-and-capacity.md` §5).
- If you drive the portal from a narrow window: the connection form and the Get data wizard put their right-hand buttons (Connect, Next, Finish) off screen. Widen the window, or press Tab from the last box to reach them.

## Values

| Setting | Value |
|---|---|
| Eventstream name | `es_station_status` |
| Workspace | `ws-citibike-dev` (dev) or `ws-citibike-prod` (prod) |
| Enable schema-aware eventstream (Preview) | left unticked |
| Source | HTTP (preview) |
| Base Url | `https://gbfs.lyft.com/gbfs/2.3/bkn/en/station_status.json` |
| Connection | cloud connection `conn_gbfs_station_status`: Authentication kind Anonymous, Data gateway (none), Privacy Level None. Fabric lists it with the owner's name after it. |
| Request method | GET |
| Header, Parameters | none |
| Request interval (s) | 60 (the form starts at 15) |
| Advanced: Maximum retries | 10 (default) |
| Advanced: Retry backoff (s) | 3 (default) |
| Advanced: Retry status codes | 500, 502, 503, 504 (default) |
| Advanced: Response data JSON pointer | `/data/stations` |
| Advanced: Pagination method | No pagination (default) |
| Source name | `src_gbfs_station_status` |
| Stream | `es_station_status-stream` (Fabric names it) |
| Destination | Eventhouse, Data ingestion mode **Direct ingestion** |
| Destination name | `dst_kqldb_station_status_raw` |
| Eventhouse, KQL Database | `eh_citibike`, `kqldb_citibike` |
| Table | existing `station_status_raw` |
| Data connection name | `dc_es_station_status` |
| Format | JSON |
| Mapping | **Use existing mapping** on, `station_status_raw_json` |

One event is one station (13 fields, no `last_updated`), about 2,500 events a poll. The mapping writes the whole event into `payload`; the update policy (`fn_parse_station_status()`) types each row into `station_status` and stamps `ingest_time`.

## Build

1. Open the workspace. **+ New item** > **Eventstream**. Name `es_station_status`, leave **Enable schema-aware eventstream (Preview)** unticked, **Create**. The empty eventstream opens in Edit mode.
2. Ribbon **Add source** > **Connect data sources**. In **Choose a source** search `http` and pick **HTTP (preview)**.
3. A dialog **Example public API** opens with ready-made feeds. Choose **Exit**; this source is configured by hand.
4. **Configure connection settings**: under Connection choose **New connection**. In the form:
   - Base Url: the URL in the table.
   - If Fabric fills Connection with an existing connection to the same URL (in dev it picked the T013 spike connection `conn_spike_gbfs`), open the Connection list and choose **Create new connection**.
   - Connection name `conn_gbfs_station_status`, Data gateway (none), Authentication kind **Anonymous**, Privacy Level **None**, leave "This connection can be used with on-premises data gateways and VNet data gateways" unticked.
   - **Connect**. In prod, pick `conn_gbfs_station_status` from the Connection list instead; a connection belongs to the user, not the workspace.
5. Back on the source form: Request method **GET**; no header, no parameters; Request interval **60**.
6. Expand **Advanced settings** (the panel notes that events are serialized to JSON). Leave Maximum retries 10, Retry backoff 3, Retry status codes 500, 502, 503, 504. Response data JSON pointer `/data/stations`. Pagination method **No pagination**.
7. Under **Source details**, the pencil next to Source name: `src_gbfs_station_status`. **Next**.
8. **Review + connect**: check interval 60 s, the advanced values and the pointer. **Add**.
9. The canvas shows source and stream, and **Data preview** shows one row per station (`station_id`, `num_bikes_available`, ...). If the preview stays empty after a minute, the URL or the pointer is wrong.
10. Ribbon **Add destination** > **Eventhouse** > **Configure**. Data ingestion mode **Direct ingestion** (the panel warns this cannot be changed once ingestion starts). Destination name `dst_kqldb_station_status_raw`, Workspace as above, Eventhouse `eh_citibike`, KQL Database `kqldb_citibike`. **Save**.
11. The destination lands on the canvas unconnected (a dashed line with a + between stream and destination). Drag from the stream's right-hand dot to the destination's left-hand dot so a solid line joins them.
12. **Publish**. "Successfully published" appears and the page switches to Live view.
13. In Live view the destination shows a warning triangle: "KQL data stream was not configured or already deleted". That is expected for direct ingestion. Open the destination's **⋮** > **View details** and choose **Configure KQL data connection**. The Eventhouse **Get data** wizard opens.
14. **Configure**: select the existing table `station_status_raw`. Eventstream and Stream are filled in. Data connection name `dc_es_station_status` (the default is the eventstream name plus a random suffix). **Next**. The sample takes 10 to 20 seconds.
15. **Inspect the data**: format **JSON**. By default the wizard proposes a new mapping, `station_status_raw_mapping`, that splits each event into new columns (`station_id`, `num_bikes_available`, ...) and leaves `payload` empty; finishing like that would add 13 columns to `station_status_raw` and break the contract. Open the mapping list (the box left of **Nested levels**), turn **Use existing mapping** on, and pick `station_status_raw_json`. The preview now shows the whole event in `payload` and `ingest_time` empty. (Learn's "Get data from Eventstream" lists Use existing mapping for tabular formats only; on Dec 2, 2026 the switch was there for JSON too.)
16. **Finish**. The summary lists "Use existing table (station_status_raw)", "Use existing mapping (station_status_raw_json)" and "Create data connection", each ticked. **Close**.
17. The destination details now read Status **Active**, Direct ingestion.

## Check that it works

In a queryset on `kqldb_citibike`, five minutes after step 17:

```kql
station_status_raw | count
station_status | summarize stations = dcount(station_id), rows = count(), last_ingest = max(ingest_time)
station_status
| where ingest_time > ago(10m)
| summarize stations = dcount(station_id), rows = count() by bin(ingest_time, 1m)
| order by ingest_time asc
.show ingestion failures | where Table in ("station_status_raw", "station_status") | where FailedOn > ago(1h)
```

Healthy: about 2,500 rows and 2,500 stations in each one-minute bin, `last_ingest` within the last two minutes, and no ingestion failures.

## Stop and start

Microsoft, "Pause and resume data streams" (last updated Sep 18, 2026): the HTTP source supports pause and resume, resuming only "when streaming was last stopped"; an Eventhouse destination in direct ingestion mode has no pause switch.

- **Stop:** open `es_station_status` (it opens in Live view). Ribbon **Deactivate all**, or the toggle on the source node `src_gbfs_station_status`. The source stops polling the feed, so nothing reaches the stream or `kqldb_citibike`, and the poller stops using capacity.
- **Start:** ribbon **Activate all**, or the source toggle. Resume is "when streaming was last stopped". For a poller that only means it starts polling again; the minutes it was stopped are not back-filled, because the feed holds only the current status.
- **Check:** within two minutes, `station_status | summarize max(ingest_time)` moves forward again (or, after a stop, stays put).
- In dev it was stopped on Dec 3, 2026, after T047 measured a full day (81% of the F4 with the Eventhouse). Start it for T048, leave it on through T049, and stop it again in T050.

## Source control

On Dec 2, 2026 the Source control pane offered `es_station_status` as a new item with an empty diff; it gave no "not supported" message. It is left uncommitted on purpose (ADR-007): Microsoft says the HTTP source does not support Git, and its definition would also carry the connection reference into the public repo. So from now on the pane always shows at least one change in `ws-citibike-dev`. Every workspace commit ticks its own items one by one and leaves `es_station_status` unticked; never use the select-all box. The data connection `dc_es_station_status` is not part of the KQL database's Git definition (the database showed no schema change after it was created).

## Prod

Same steps in `ws-citibike-prod` after the deployment pipeline has put `eh_citibike` there. Reuse `conn_gbfs_station_status` in step 4. Leave the stream running in prod; stop it in dev after T050 (`docs/environments.md`).

Built in prod in T079 (Sat Dec 5, 2026). What differed from the dev build: the deployment brought `kqldb_citibike` with its tables, the mapping and the update policy (checked with `.show table station_status_raw ingestion mappings` and `.show table station_status policy update`), so `kql/001` was not run. With an existing connection picked, the Base Url box only displays the connection's URL ("Select a connection to display url") and is not typed into. Adding the destination from the **+** after the stream node joined it to the stream at once, so step 11 was not needed. In the Get data wizard the mapping list opened from the box left of **Nested levels**, as in dev. First reading: 2,513 stations and 2,520 rows in each one-minute bin.

## Rebuild from scratch

Delete the eventstream (workspace list, **⋯** > **Delete**), keep the connection `conn_gbfs_station_status` and the tables, and run the Build section again. Whether deleting the eventstream also removes the data connection `dc_es_station_status` from `kqldb_citibike` was not tested in T046; if step 14 refuses the name, use `dc_es_station_status_2`. Rows already in the tables stay; `station_status_raw` ages out after 3 days and `station_status` after 30.
