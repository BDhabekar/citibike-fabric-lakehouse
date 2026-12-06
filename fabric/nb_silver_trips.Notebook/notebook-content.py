# Fabric notebook source

# METADATA ********************

# META {
# META   "kernel_info": {
# META     "name": "synapse_pyspark"
# META   }
# META }

# MARKDOWN ********************

# # nb_silver_trips
# **Purpose.** One clean row per ride for one month in silver `trips`: New York local times from the CSV, UTC times and the hour that joins to weather (ADR-009), duration, station short names and the round-trip and end-station flags.
# **Inputs.** `bronze_trips` in `lh_bronze` (read by its OneLake path from `nb_lib_common.table_path`), the partition `trip_month`. Parameters `trip_month` (YYYYMM) and `run_id`. Variable `dq_max_reject_pct` from `vl_citibike`.
# **Outputs.** `trips` in `lh_silver` (the session's default lakehouse, set by name in the first code cell, ADR-032), contract in `docs/data-contracts.md` §3, written with `replaceWhere trip_month = '<month>'`, so a rerun replaces the month and nothing else. Rejected rides go to `quarantine_trips` as they arrived, once per run. Exit JSON per `docs/conventions.md` §6.
# **Steps.** Deduplicate on `ride_id` (keep the lexically last `_source_file`, count the drops), shape with `shape_trips`, check with `trip_rules`: `ride_id` present (0%), times parseable, end not before start, duration 60 s to 24 h, member type known (each up to `dq_max_reject_pct`), rideable type known, start station present and, since T080, same point means same station (warn). Quarantine first, then fail if an error rule is over its threshold, then write.
# **Built in** T041 (functions tested in T042).


# CELL ********************

# MAGIC %%configure
# MAGIC {"defaultLakehouse": {"name": "lh_silver"}}

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# PARAMETERS CELL ********************

trip_month = "202604"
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

import re

from pyspark.sql import functions as F

NOTEBOOK = "nb_silver_trips"
TABLE = "trips"

# Created once, never dropped: the explicit types and NOT NULLs are the contract (docs/data-contracts.md §3).
DDL = """
    CREATE TABLE IF NOT EXISTS trips (
        ride_id STRING NOT NULL,
        rideable_type STRING NOT NULL,
        member_type STRING NOT NULL,
        started_at_local TIMESTAMP NOT NULL,
        ended_at_local TIMESTAMP NOT NULL,
        started_at_utc TIMESTAMP NOT NULL,
        ended_at_utc TIMESTAMP NOT NULL,
        start_hour_utc TIMESTAMP NOT NULL,
        trip_date_local DATE NOT NULL,
        start_hour_local INT NOT NULL,
        duration_sec INT NOT NULL,
        start_station_short_name STRING,
        end_station_short_name STRING,
        start_station_name STRING,
        end_station_name STRING,
        start_lat DOUBLE,
        start_lng DOUBLE,
        end_lat DOUBLE,
        end_lng DOUBLE,
        is_round_trip BOOLEAN NOT NULL,
        has_end_station BOOLEAN NOT NULL,
        trip_month STRING NOT NULL,
        _source_file STRING NOT NULL,
        _updated_ts TIMESTAMP NOT NULL
    ) USING DELTA PARTITIONED BY (trip_month)"""

_TRIP_MONTH_RE = re.compile(r"[0-9]{4}(0[1-9]|1[0-2])")


def check_trip_month(text):
    """'202604' -> '202604'; ValueError otherwise (the value goes into a predicate)."""
    if not isinstance(text, str) or not _TRIP_MONTH_RE.fullmatch(text.strip()):
        raise ValueError(f"trip_month must be YYYYMM with a month 01-12, got {text!r}")
    return text.strip()


def write_month(good, month):
    """Replace the month's partition of trips in one commit; return the rows written from the commit's metrics."""
    (good.withColumn("_updated_ts", F.current_timestamp())
         .select(*SILVER_TRIP_COLUMNS, "_updated_ts")
         .write.format("delta").mode("overwrite")
         .option("replaceWhere", f"trip_month = '{month}'")
         .saveAsTable(TABLE))
    last = spark.sql(f"DESCRIBE HISTORY {TABLE} LIMIT 1").select("operation", "operationParameters", "operationMetrics").first()
    predicate = last["operationParameters"].get("predicate", "")
    if last["operation"] not in ("WRITE", "CREATE OR REPLACE TABLE AS SELECT") or month not in predicate:
        raise RuntimeError(f"expected this month's replaceWhere write as the last commit, found {last['operation']} {predicate}")
    return int(last["operationMetrics"].get("numOutputRows", "0"))


def main():
    month = check_trip_month(trip_month)
    max_reject_pct = float(get_config()["dq_max_reject_pct"])
    spark.sql(DDL)

    bronze = spark.read.format("delta").load(table_path("lh_bronze", "bronze_trips")).filter(F.col("trip_month") == month)
    deduped, dropped = dedupe_trips(bronze)
    shaped = shape_trips(deduped).persist()
    try:
        rows_read = shaped.count()
        if rows_read == 0:
            raise RuntimeError(f"bronze_trips has no rows for {month}; run pl_ingest_trips_month and nb_bronze_load_trips first")
        duplicates = dropped.count()
        good, bad, dq = apply_rules(shaped, trip_rules(max_reject_pct), table=TABLE)
        rejected = write_quarantine(trip_quarantine_frame(bad), TABLE, run_id)
        raise_if_failed(dq)  # after the quarantine write, so the rejected rows are kept when the run fails
        written = write_month(trip_contract_frame(good), month)
    finally:
        shaped.unpersist()

    held = spark.table(TABLE).filter(F.col("trip_month") == month).agg(
        F.count(F.lit(1)).alias("rows"), F.countDistinct("ride_id").alias("ids")).first()
    if held["rows"] != held["ids"] or held["rows"] != written:
        raise RuntimeError(f"trips {month}: {held['rows']} rows, {held['ids']} ride_ids, {written} written")
    message = (f"trips {month}: bronze rows {rows_read + duplicates}, duplicate ride_id dropped {duplicates}, "
               f"rejected {rejected}, written {written} (ride_id unique)")
    return exit_payload(NOTEBOOK, run_id, rows_read, written, rejected, watermark=month, dq=dq, message=message)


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
