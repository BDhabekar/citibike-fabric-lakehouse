# Fabric notebook source

# METADATA ********************

# META {
# META   "kernel_info": {
# META     "name": "synapse_pyspark"
# META   }
# META }

# MARKDOWN ********************

# # nb_ops_table_maintenance
# **Purpose.** Keep the bronze and silver Delta tables healthy: set each table's layout properties (ADR-040), compact small files with `OPTIMIZE`, and remove files older than the retention window with `VACUUM` (7 days).
# **Inputs.** The tables of `docs/data-contracts.md` §2 and §3, by their OneLake paths (`nb_lib_common.table_path`), so the same code serves dev, test and prod. A table that does not exist yet in a workspace is skipped and named in the message. Shortcuts (`kql_station_status`) are never touched: they belong to the Eventhouse. Parameters `run_id` and `vacuum_hours` (168).
# **Outputs.** No data changes. Exit JSON per `docs/conventions.md` §6: `rows_read` = tables checked, `rows_written` = tables optimized, `message` = files before and after per table.
# **Built in** T044 (version 1.1, ADR-029, ADR-040).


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
vacuum_hours = 168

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

NOTEBOOK = "nb_ops_table_maintenance"

# ADR-040. Bronze is written by Spark and read only by Spark: compaction, no V-Order. Silver is read by the
# SQL analytics endpoint (gold procedures) as well as Spark: V-Order on, so its files are written the way
# the SQL and Power BI engines read fastest. Optimize write on the tables that take small incremental
# MERGEs. No Z-order: no query here reads a slice of a table by a column other than its partition.
RETENTION = "interval 7 days"
BRONZE = {"lh_bronze": ("bronze_weather", "bronze_gbfs", "bronze_trips")}
SILVER = {"lh_silver": ("weather_hourly", "region", "station_scd2", "trips", "station_status_hourly",
                        "quarantine_trips", "quarantine_weather")}
PROPERTIES = {
    "lh_bronze": {"delta.deletedFileRetentionDuration": RETENTION},
    "lh_silver": {
        "delta.deletedFileRetentionDuration": RETENTION,
        "delta.parquet.vorder.enabled": "true",
    },
}
OPTIMIZE_WRITE = {"weather_hourly", "station_scd2", "station_status_hourly", "region"}


def file_count(path):
    return int(spark.sql(f"DESCRIBE DETAIL delta.`{path}`").first()["numFiles"])


def set_properties(path, props):
    wanted = {k: v for k, v in props.items()}
    current = DeltaTable.forPath(spark, path).detail().first()["properties"] or {}
    missing = {k: v for k, v in wanted.items() if current.get(k) != v}
    if missing:
        pairs = ", ".join(f"'{k}' = '{v}'" for k, v in sorted(missing.items()))
        spark.sql(f"ALTER TABLE delta.`{path}` SET TBLPROPERTIES ({pairs})")
    return sorted(missing)


def maintain(lakehouse, table):
    path = table_path(lakehouse, table)
    if not DeltaTable.isDeltaTable(spark, path):
        return None
    props = dict(PROPERTIES[lakehouse])
    if table in OPTIMIZE_WRITE:
        props["delta.autoOptimize.optimizeWrite"] = "true"
    changed = set_properties(path, props)
    before = file_count(path)
    target = DeltaTable.forPath(spark, path)
    target.optimize().executeCompaction()
    target.vacuum(vacuum_hours / 1.0)
    after = file_count(path)
    return {"table": f"{lakehouse}.{table}", "files_before": before, "files_after": after, "properties_set": changed}


def main():
    if vacuum_hours < 168:
        raise ValueError(f"vacuum_hours {vacuum_hours} is under the 7-day retention; refused so time travel and running readers keep their files")
    done, skipped = [], []
    for group in (BRONZE, SILVER):
        for lakehouse, tables in group.items():
            for table in tables:
                result = maintain(lakehouse, table)
                (done.append(result) if result else skipped.append(f"{lakehouse}.{table}"))
    parts = [f"{r['table']} {r['files_before']}->{r['files_after']}" for r in done]
    message = "files " + "; ".join(parts) + (f"; skipped (not created yet) {', '.join(skipped)}" if skipped else "")
    return exit_payload(NOTEBOOK, run_id, len(done) + len(skipped), len(done), 0, message=message[:3500])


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
