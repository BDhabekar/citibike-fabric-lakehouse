# Fabric notebook source

# METADATA ********************

# META {
# META   "kernel_info": {
# META     "name": "synapse_pyspark"
# META   }
# META }

# MARKDOWN ********************

# # nb_silver_station_status_hourly
# **Purpose.** Turn the live station status (one row per station per poll, from the Eventhouse) into one row per station per UTC hour in silver: samples, bike and dock averages, and the minutes a station sat empty, full or not renting.
# **Inputs.** `kql_station_status` in `lh_silver`, the OneLake shortcut to the KQL table `station_status` (ADR-019, T051). Only the polls from (watermark minus 2 hours) up to the start of the current hour are read. Parameter `run_id`.
# **Outputs.** `station_status_hourly` in `lh_silver` (the session's default lakehouse, set by name in the first code cell, ADR-032), contract in `docs/data-contracts.md` §3, written by `MERGE` on `station_id` + `hour_utc`; a matched row is rewritten only when a value changed. Then refreshes `lh_silver`'s SQL analytics endpoint and checks the table synced (ADR-036), so the gold step of the same run reads the new hours. Exit JSON per `docs/conventions.md` §6 with the new watermark.
# **Built in** T052 (version 1.1, ADR-029). The aggregation is `nb_lib_common.aggregate_station_hour`, tested in `tests/test_station_hour.py` (T053).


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

from datetime import datetime, timezone

from delta.tables import DeltaTable
from pyspark.sql import functions as F

NOTEBOOK = "nb_silver_station_status_hourly"
TABLE = "station_status_hourly"
SOURCE = "kql_station_status"

DDL = f"""
CREATE TABLE IF NOT EXISTS {TABLE} (
    station_id STRING NOT NULL,
    hour_utc TIMESTAMP NOT NULL,
    status_date_utc DATE NOT NULL,
    hour_local TIMESTAMP NOT NULL,
    samples INT NOT NULL,
    avg_bikes_available DOUBLE NOT NULL,
    min_bikes_available INT NOT NULL,
    max_bikes_available INT NOT NULL,
    avg_ebikes_available DOUBLE NOT NULL,
    avg_docks_available DOUBLE NOT NULL,
    minutes_empty INT NOT NULL,
    minutes_full INT NOT NULL,
    minutes_not_renting INT NOT NULL,
    _updated_ts TIMESTAMP NOT NULL
) USING DELTA PARTITIONED BY (status_date_utc)"""

VALUE_COLUMNS = [c for c in STATION_HOUR_COLUMNS if c not in ("station_id", "hour_utc", "status_date_utc")]
# Rewrite a matched hour only when a value moved, so a re-run with no new polls writes nothing.
CHANGED = " OR ".join(f"NOT (t.{c} <=> s.{c})" for c in VALUE_COLUMNS)


def source_polls():
    return spark.read.format("delta").load(table_path("lh_silver", SOURCE))


# Timestamps cross between Spark and Python as text in the session time zone (UTC, T009), never as Python
# datetimes, whose conversion would use the driver's own clock zone.
TS_FORMAT = "yyyy-MM-dd HH:mm:ss"
PY_FORMAT = "%Y-%m-%d %H:%M:%S"


def to_python(text):
    return None if text is None else datetime.strptime(text, PY_FORMAT)


def to_spark(value):
    return F.to_timestamp(F.lit(value.strftime(PY_FORMAT)))


def current_watermark():
    return to_python(spark.table(TABLE).agg(F.date_format(F.max("hour_utc"), TS_FORMAT).alias("w")).first()["w"])


def merge_into_silver(rows):
    target = DeltaTable.forName(spark, TABLE)
    (
        target.alias("t")
        .merge(rows.alias("s"), "t.station_id = s.station_id AND t.hour_utc = s.hour_utc")
        .whenMatchedUpdateAll(condition=CHANGED)
        .whenNotMatchedInsertAll()
        .execute()
    )
    last = target.history(1).select("operation", "operationMetrics").first()
    if last["operation"] != "MERGE":
        raise RuntimeError(f"expected the MERGE as the table's last commit, found {last['operation']}")
    m = last["operationMetrics"]
    return int(m.get("numTargetRowsInserted", "0")), int(m.get("numTargetRowsUpdated", "0"))


def main():
    spark.sql(DDL)
    polls = source_polls()
    watermark = current_watermark()
    first_hour = None
    if watermark is None:
        first_hour = to_python(polls.agg(F.date_format(F.min("poll_time"), TS_FORMAT).alias("f")).first()["f"])
    now_utc = datetime.now(timezone.utc).replace(tzinfo=None)
    window = station_hour_window(watermark, now_utc, first_hour)
    if window is None:
        endpoint_sync = refresh_sql_endpoint("lh_silver", TABLE)
        return exit_payload(NOTEBOOK, run_id, 0, 0, 0, watermark=None if watermark is None else watermark.strftime(PY_FORMAT),
                            message=f"no complete hour to write; watermark {watermark}; sql endpoint {endpoint_sync}")
    start, end = window
    in_window = polls.filter((F.col("poll_time") >= to_spark(start)) & (F.col("poll_time") < to_spark(end)))
    rows_read = in_window.count()

    hourly = with_key_counts(aggregate_station_hour(in_window)).persist()
    try:
        _good, _bad, results = apply_rules(hourly, STATION_HOUR_RULES, table=TABLE)
        raise_if_failed(results)  # every rule is an error at 0%: nothing is quarantined, the run stops
        rows = hourly.drop("_rows_for_key").withColumn("_updated_ts", F.current_timestamp())
        hours = rows.count()
        inserted, updated = merge_into_silver(rows)
    finally:
        hourly.unpersist()

    new_watermark = current_watermark()
    # ADR-036: gold reads this table through lh_silver's SQL analytics endpoint later in the same pl_daily run.
    endpoint_sync = refresh_sql_endpoint("lh_silver", TABLE)
    message = (
        f"window {start} to {end} (UTC, end excluded); watermark before {watermark}; polls {rows_read}; "
        f"station-hours {hours}; inserted {inserted}; updated {updated}; sql endpoint {endpoint_sync}"
    )
    return exit_payload(NOTEBOOK, run_id, rows_read, inserted + updated, 0,
                        watermark=new_watermark.strftime(PY_FORMAT), dq=results, message=message)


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
