# Fabric notebook source

# METADATA ********************

# META {
# META   "kernel_info": {
# META     "name": "synapse_pyspark"
# META   }
# META }

# MARKDOWN ********************

# # nb_silver_station_scd2
# **Purpose.** Keep silver `station_scd2` as the history of every station: one row per version, SCD Type 2 (ADR-011). A station's first version opens at 1900-01-01 (ADR-028); a changed name, short name, region, capacity or position closes the old version at the snapshot time and opens a new one; a station missing from a snapshot is closed.
# **Inputs.** `bronze_gbfs` in `lh_bronze` (read by its OneLake path from `nb_lib_common.table_path`): every `gbfs_station_information` file whose feed `last_updated` is later than the newest version boundary in the table (`scd2_applied_through`), one file per `last_updated`, oldest first. Parameter `run_id`.
# **Outputs.** `station_scd2` in `lh_silver` (the session's default lakehouse, set by name in the first code cell, ADR-032), contract in `docs/data-contracts.md` §3. One `MERGE` per snapshot applies its closes and inserts together; a snapshot that changes nothing writes nothing. Exit JSON per `docs/conventions.md` §6.
# **Checks.** Before each snapshot: `STATION_SNAPSHOT_RULES` on the whole file (id present and unique, name present, coordinates in range, capacity valid); one failure rejects the file and the run stops with the table as it was (no station quarantine). After each `MERGE`: one current version per station, no overlapping windows, `valid_from_utc < valid_to_utc`, all error at 0%.
# **Then** refreshes `lh_silver`'s SQL analytics endpoint and checks that `station_scd2` synced (ADR-036), so `gold.usp_load_dim_station` in the same `pl_daily` run reads it.
# **Built in** T039.


# CELL ********************

# MAGIC %%configure
# MAGIC {"defaultLakehouse": {"name": "lh_silver"}}

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# PARAMETERS CELL ********************

run_id = "manual"

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

%run nb_lib_common

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

from datetime import timezone

from pyspark.sql import functions as F

# T070: one snapshot is a few thousand rows, and the actions DataFrame is cached, so adaptive query
# execution does not shrink its shuffles: the default 200 partitions gave a 4 s stage of 200 tasks for
# 707 bytes (prod run of Dec 11, 2026). Eight partitions match one executor's cores.
spark.conf.set("spark.sql.shuffle.partitions", "8")

NOTEBOOK = "nb_silver_station_scd2"
TABLE = "station_scd2"
CONTRACT_COLUMNS = [*STATION_SCD2_COLUMNS, "_updated_ts"]

# Created once, never dropped: the explicit types and NOT NULLs are the contract (docs/data-contracts.md §3).
DDL = """
    CREATE TABLE IF NOT EXISTS station_scd2 (
        station_version_key BIGINT NOT NULL,
        station_id STRING NOT NULL,
        short_name STRING,
        station_name STRING NOT NULL,
        region_id STRING,
        capacity INT,
        latitude DOUBLE NOT NULL,
        longitude DOUBLE NOT NULL,
        attr_hash STRING NOT NULL,
        valid_from_utc TIMESTAMP NOT NULL,
        valid_to_utc TIMESTAMP NOT NULL,
        is_current BOOLEAN NOT NULL,
        _source_file STRING NOT NULL,
        _updated_ts TIMESTAMP NOT NULL
    ) USING DELTA"""

# Closes update the version they name; inserts add a version. Both in one commit per snapshot.
MERGE_SQL = f"""
    MERGE INTO {TABLE} AS t
    USING station_scd2_actions AS s
    ON t.station_version_key = s.station_version_key
    WHEN MATCHED AND s.action IN ('close', 'close_missing') THEN UPDATE SET
        t.valid_to_utc = s.valid_to_utc, t.is_current = false, t._updated_ts = current_timestamp()
    WHEN NOT MATCHED AND s.action IN ('insert_new', 'insert_version') THEN INSERT ({', '.join(CONTRACT_COLUMNS)})
        VALUES ({', '.join('s.' + c for c in STATION_SCD2_COLUMNS)}, current_timestamp())"""


def iso(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def check_actions(actions):
    """Before the MERGE: every close names a current version in the table, no insert reuses a key there.
    A MERGE would skip either silently, so they stop the run instead."""
    table = spark.table(TABLE).select("station_version_key", "is_current")
    closes = actions.filter(F.col("action").isin("close", "close_missing"))
    inserts = actions.filter(F.col("action").isin("insert_new", "insert_version"))
    bad_closes = closes.join(table.filter("is_current"), "station_version_key", "left_anti").count()
    taken_keys = inserts.join(table, "station_version_key", "left_semi").count()
    if bad_closes or taken_keys:
        raise RuntimeError(f"{bad_closes} close(s) name no current version and {taken_keys} insert(s) reuse a key; nothing written")
    return closes.count(), inserts.count()


def merge_snapshot(actions):
    """Apply one snapshot's actions in one MERGE; return (updated, inserted) from the commit's metrics."""
    expected_closes, expected_inserts = check_actions(actions)
    actions.createOrReplaceTempView("station_scd2_actions")
    spark.sql(MERGE_SQL)
    last = spark.sql(f"DESCRIBE HISTORY {TABLE} LIMIT 1").select("operation", "operationMetrics").first()
    if last["operation"] != "MERGE":
        raise RuntimeError(f"expected a MERGE as the table's last commit, found {last['operation']}")
    metrics = last["operationMetrics"]
    updated, inserted = int(metrics.get("numTargetRowsUpdated", "0")), int(metrics.get("numTargetRowsInserted", "0"))
    if (updated, inserted) != (expected_closes, expected_inserts):
        raise RuntimeError(
            f"MERGE updated {updated} and inserted {inserted}; the actions held {expected_closes} closes and {expected_inserts} inserts")
    return updated, inserted


def apply_snapshot(bronze, snap):
    """Check one station_information file, work out its SCD2 actions and apply them. Returns a summary dict."""
    stations = explode_gbfs_stations(bronze.filter(F.col("_source_file") == F.lit(snap["_source_file"]))).cache()
    try:
        read = stations.count()
        if read == 0:
            raise RuntimeError(f"{snap['_source_file']} has no data.stations[]; station_scd2 is left as it was")
        raise_if_failed(check_station_snapshot(stations))
        actions = scd2_changes(spark.table(TABLE), stations.select(*STATION_SNAPSHOT_COLUMNS), int(snap["feed_last_updated"])).cache()
        try:
            counts = {a: 0 for a in SCD2_ACTIONS}
            counts.update({r["action"]: r["n"] for r in actions.groupBy("action").agg(F.count(F.lit(1)).alias("n")).collect()})
            updated, inserted = merge_snapshot(actions) if sum(counts.values()) else (0, 0)
        finally:
            actions.unpersist()
    finally:
        stations.unpersist()
    dq = station_scd2_results(spark.table(TABLE))
    raise_if_failed(dq)
    return {"last_updated": iso(int(snap["feed_last_updated"])), "read": read, "updated": updated,
            "inserted": inserted, "counts": counts, "dq": dq}


def main():
    spark.sql(DDL)
    through = scd2_applied_through(spark.table(TABLE))
    bronze = spark.read.format("delta").load(table_path("lh_bronze", "bronze_gbfs"))
    snapshots = gbfs_snapshots_after(bronze, GBFS_STATIONS_SOURCE_ID, through)

    done = [apply_snapshot(bronze, snap) for snap in snapshots]
    dq = done[-1]["dq"] if done else station_scd2_results(spark.table(TABLE))
    raise_if_failed(dq)
    held = spark.table(TABLE).agg(F.count(F.lit(1)).alias("versions"), F.sum(F.col("is_current").cast("int")).alias("current")).first()

    endpoint_sync = refresh_sql_endpoint("lh_silver", TABLE)
    steps = "; ".join(
        f"{d['last_updated']}: {d['read']} stations, new {d['counts']['insert_new']}, changed {d['counts']['close']}, "
        f"back {d['counts']['insert_version'] - d['counts']['close']}, closed missing {d['counts']['close_missing']}"
        for d in done
    ) or "no snapshot after the table's last boundary"
    message = (
        f"applied through {iso(through) if through is not None else 'nothing'}; {len(done)} snapshot(s): {steps}; "
        f"table {held['versions']} versions, {held['current'] or 0} current; sql endpoint {endpoint_sync}"
    )
    watermark = done[-1]["last_updated"] if done else (iso(through) if through is not None else None)
    return exit_payload(
        NOTEBOOK, run_id,
        rows_read=sum(d["read"] for d in done),
        rows_written=sum(d["updated"] + d["inserted"] for d in done),
        rows_rejected=0, watermark=watermark, dq=dq, message=message[:1500],
    )


result = main()

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

notebookutils.notebook.exit(result)

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }
