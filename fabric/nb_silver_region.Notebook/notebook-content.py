# Fabric notebook source

# METADATA ********************

# META {
# META   "kernel_info": {
# META     "name": "synapse_pyspark"
# META   }
# META }

# MARKDOWN ********************

# # nb_silver_region
# **Purpose.** Rebuild silver `region` from the newest GBFS `system_regions` file in bronze: one row per region. Every region in the feed is kept, with or without stations (decided in T037, Dec 5, 2026); hiding empty regions is a report choice.
# **Inputs.** `bronze_gbfs` in `lh_bronze` (read by its OneLake path from `nb_lib_common.table_path`), the newest `gbfs_system_regions` row (`newest_gbfs_snapshot`: the feed's `last_updated`, then `_ingest_ts`, then `_source_file`). Parameter `run_id`.
# **Outputs.** `region` in `lh_silver` (the session's default lakehouse, set by name in the first code cell, ADR-032), contract in `docs/data-contracts.md` §3, written by `INSERT OVERWRITE`. Nothing is written when the table already holds the same snapshot. Exit JSON per `docs/conventions.md` §6.
# **Checks.** `REGION_RULES` from `nb_lib_common` on the whole snapshot before the write (`region_id` present and unique, `region_name` present, `last_updated` present): one failure rejects the file and the table keeps the last good snapshot. After the write, the table must equal the snapshot.
# **Then** refreshes `lh_silver`'s SQL analytics endpoint and checks that `region` synced (ADR-036), so `gold.usp_load_dim_region` in the same `pl_daily` run reads it.
# **Built in** T037.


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

from delta.tables import DeltaTable
from pyspark.sql import functions as F

NOTEBOOK = "nb_silver_region"
TABLE = "region"

# Contract order, docs/data-contracts.md §3.
CONTRACT_COLUMNS = [*REGION_COLUMNS, "_updated_ts"]

# Created once, never dropped: the explicit types and NOT NULLs are the contract.
DDL = """
    CREATE TABLE IF NOT EXISTS region (
        region_id STRING NOT NULL,
        region_name STRING NOT NULL,
        feed_last_updated_utc TIMESTAMP NOT NULL,
        _updated_ts TIMESTAMP NOT NULL
    ) USING DELTA"""


def read_newest_snapshot():
    """The newest gbfs_system_regions row of bronze_gbfs, cached (one row); RuntimeError when there is none."""
    bronze = spark.read.format("delta").load(table_path("lh_bronze", "bronze_gbfs"))
    snapshot = newest_gbfs_snapshot(bronze, GBFS_REGIONS_SOURCE_ID).cache()
    if snapshot.count() == 0:
        raise RuntimeError(f"bronze_gbfs has no {GBFS_REGIONS_SOURCE_ID} file; run pl_ingest_gbfs_reference and nb_bronze_load_json first")
    return snapshot


def same_as_table(regions):
    """True when region already holds exactly these regions (id, name and the file's last_updated)."""
    current = spark.table(TABLE).select(*REGION_COLUMNS)
    incoming = regions.select(*REGION_COLUMNS)
    return current.exceptAll(incoming).isEmpty() and incoming.exceptAll(current).isEmpty()


def overwrite_table(regions):
    """Replace region with these regions in one Delta commit; return the rows written from the commit's metrics."""
    regions.withColumn("_updated_ts", F.current_timestamp()).select(*CONTRACT_COLUMNS).write.insertInto(TABLE, overwrite=True)
    last = DeltaTable.forName(spark, TABLE).history(1).select("operation", "operationParameters", "operationMetrics").first()
    if last["operation"] != "WRITE" or last["operationParameters"].get("mode") != "Overwrite":
        raise RuntimeError(f"expected an overwrite as the table's last commit, found {last['operation']} {last['operationParameters']}")
    return int(last["operationMetrics"].get("numOutputRows", "0"))


def table_matches(regions):
    """After the write: the table holds exactly the snapshot, so region_id is unique there too."""
    table = spark.table(TABLE)
    keys = table.agg(F.count(F.lit(1)).alias("rows"), F.countDistinct("region_id").alias("ids")).first()
    if keys["rows"] != keys["ids"]:
        raise RuntimeError(f"region holds {keys['rows']} rows for {keys['ids']} region_id values after the write")
    if not same_as_table(regions):
        raise RuntimeError("region does not match the snapshot it was rebuilt from")
    return keys["rows"]


def main():
    spark.sql(DDL)
    snapshot = read_newest_snapshot()
    regions = explode_gbfs_regions(snapshot).cache()
    try:
        source = snapshot.select(
            F.date_format(F.timestamp_seconds("feed_last_updated"), "yyyy-MM-dd'T'HH:mm:ss'Z'").alias("last_updated"),
            F.date_format("_ingest_ts", "yyyy-MM-dd'T'HH:mm:ss'Z'").alias("ingested"),
        ).first()
        rows_read = regions.count()
        if rows_read == 0:
            raise RuntimeError(
                f"the newest {GBFS_REGIONS_SOURCE_ID} file (last_updated {source['last_updated']}) has no data.regions[]; "
                "region is left as it was"
            )
        dq = check_region_snapshot(regions)
        raise_if_failed(dq)

        if same_as_table(regions):
            written, action = 0, "unchanged, nothing written"
        else:
            written, action = overwrite_table(regions), "overwritten"
        held = table_matches(regions)
    finally:
        regions.unpersist()
        snapshot.unpersist()

    endpoint_sync = refresh_sql_endpoint("lh_silver", TABLE)
    message = (
        f"{GBFS_REGIONS_SOURCE_ID} last_updated {source['last_updated']} (ingested {source['ingested']}); "
        f"regions {rows_read}; table {action}, holds {held}; sql endpoint {endpoint_sync}"
    )
    return exit_payload(NOTEBOOK, run_id, rows_read, written, 0, dq=dq, message=message)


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
