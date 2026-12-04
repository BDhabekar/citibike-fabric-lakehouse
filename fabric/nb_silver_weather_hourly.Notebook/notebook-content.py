# Fabric notebook source

# METADATA ********************

# META {
# META   "kernel_info": {
# META     "name": "synapse_pyspark"
# META   }
# META }

# MARKDOWN ********************

# # nb_silver_weather_hourly
# **Purpose.** Turn the weather files in bronze into one row per UTC hour in silver, keeping the best source for each hour (ADR-018): an archive row beats a forecast row, a newer file beats an older one of the same kind, a forecast never replaces an archive row.
# **Inputs.** `bronze_weather` in `lh_bronze` (read by its OneLake path from `nb_lib_common.table_path`), only the rows loaded after the newest `generated_at_utc` already in silver. Parameter `run_id`. Variable `dq_max_reject_pct` from `vl_citibike`.
# **Outputs.** `weather_hourly` in `lh_silver` (the session's default lakehouse, set by name in the first code cell, ADR-032), contract in `docs/data-contracts.md` §3, written by `MERGE` on `hour_utc`. Rows that break an error rule go to `quarantine_weather`. Exit JSON per `docs/conventions.md` §6.
# **Built in** T035 (pass B: archive rows only; the forecast side of the rule is proved by T036's tests and seen on real files in T027).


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

from functools import reduce

from delta.tables import DeltaTable
from pyspark.sql import Window
from pyspark.sql import functions as F

NOTEBOOK = "nb_silver_weather_hourly"
TABLE = "weather_hourly"

config = get_config()
MAX_REJECT_PCT = float(config["dq_max_reject_pct"])

# source_id in bronze -> (data_kind, source_priority); a lower priority wins (ADR-018).
SOURCE_KIND = {
    "weather_archive": ("archive", 1),
    "weather_forecast": ("forecast", 2),
}

MEASURED_COLUMNS = [column for _, column, _ in OPEN_METEO_HOURLY_COLUMNS]

# Contract order, docs/data-contracts.md §3.
CONTRACT_COLUMNS = [
    "hour_utc", "hour_local", *MEASURED_COLUMNS,
    "data_kind", "source_priority", "generated_at_utc", "_source_file", "_updated_ts",
]

# Created once, never dropped: the explicit types and NOT NULLs are the contract.
DDL = """
    CREATE TABLE IF NOT EXISTS weather_hourly (
        hour_utc TIMESTAMP NOT NULL,
        hour_local TIMESTAMP NOT NULL,
        temperature_c DOUBLE,
        apparent_temperature_c DOUBLE,
        relative_humidity_pct INT,
        precipitation_mm DOUBLE,
        rain_mm DOUBLE,
        snowfall_cm DOUBLE,
        cloud_cover_pct INT,
        wind_speed_kmh DOUBLE,
        weather_code INT,
        data_kind STRING NOT NULL,
        source_priority INT NOT NULL,
        generated_at_utc TIMESTAMP NOT NULL,
        _source_file STRING NOT NULL,
        _updated_ts TIMESTAMP NOT NULL
    ) USING DELTA"""

# ADR-018: replace a silver row only with a better source, or with a newer file of the same source.
# A forecast (2) never passes this against an archive row (1); an equal or older file never passes it,
# so a re-run of the same rows changes nothing.
UPSERT_CONDITION = (
    "s.source_priority < t.source_priority "
    "OR (s.source_priority = t.source_priority AND s.generated_at_utc > t.generated_at_utc)"
)

# Checked on every candidate hour before the best row per hour is chosen, so a bad value in one file
# does not hide a good value for the same hour in another file.
BATCH_RULES = [
    {"name": "hour_present", "severity": "error", "condition": "hour_utc IS NOT NULL",
     "threshold_pct": 0, "reason": "hour_utc could not be read from the payload's time"},
    {"name": "temperature_in_range", "severity": "error",
     "condition": "temperature_c IS NULL OR temperature_c BETWEEN -40 AND 50",
     "threshold_pct": MAX_REJECT_PCT, "reason": "temperature_c outside -40 to 50"},
    {"name": "precipitation_not_negative", "severity": "error",
     "condition": "precipitation_mm IS NULL OR precipitation_mm >= 0",
     "threshold_pct": MAX_REJECT_PCT, "reason": "precipitation_mm below 0"},
]

# Checked on the whole table after the MERGE (about 9,000 rows a year, so a full read is cheap).
TABLE_RULES = [
    {"name": "hour_unique", "severity": "error", "condition": "_rows_for_hour = 1", "threshold_pct": 0},
    {"name": "archive_gap_at_most_2h", "severity": "warn",
     "condition": "_missing_hours_before IS NULL OR _missing_hours_before <= 2", "threshold_pct": 0},
]

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

def weather_hours(bronze_rows):
    """bronze_weather rows -> one row per (file, hour): the weather_hourly columns but _updated_ts, plus
    _all_null_archive (true for an archive hour whose nine measured values are all null)."""
    kind = F.lit(None).cast("string")
    priority = F.lit(None).cast("int")
    for source_id, (data_kind, source_priority) in SOURCE_KIND.items():
        is_source = F.col("source_id") == source_id
        kind = F.when(is_source, F.lit(data_kind)).otherwise(kind)
        priority = F.when(is_source, F.lit(source_priority)).otherwise(priority)
    hours = explode_open_meteo_hourly(
        bronze_rows.select(
            "payload",
            kind.alias("data_kind"),
            priority.alias("source_priority"),
            F.col("_ingest_ts").alias("generated_at_utc"),
            "_source_file",
        )
    )
    all_null = reduce(lambda a, b: a & b, [F.col(c).isNull() for c in MEASURED_COLUMNS])
    return hours.withColumn("_all_null_archive", (F.col("data_kind") == "archive") & all_null)


def best_row_per_hour(candidates):
    """Keep one row per hour_utc: lowest source_priority, then newest generated_at_utc, then the
    larger _source_file, so the choice is the same on every run."""
    order = Window.partitionBy("hour_utc").orderBy(
        F.col("source_priority").asc(), F.col("generated_at_utc").desc(), F.col("_source_file").desc()
    )
    return candidates.withColumn("_rank", F.row_number().over(order)).filter(F.col("_rank") == 1).drop("_rank")


def to_contract(rows):
    return rows.withColumn("_updated_ts", F.current_timestamp()).select(*CONTRACT_COLUMNS)


def current_watermark():
    """The newest generated_at_utc in silver as text (session time zone), or None for an empty table.

    Bronze stamps every file of one load with the same _ingest_ts and this notebook reads all rows past
    the watermark in one go, so no file is ever half read. A file that adds nothing (every hour lost to
    a better row, or every hour all null) leaves the watermark where it was and is read again next time,
    which writes nothing and quarantines nothing twice (not_yet_quarantined).
    """
    newest = spark.table(TABLE).agg(
        F.date_format(F.max("generated_at_utc"), "yyyy-MM-dd HH:mm:ss.SSSSSS").alias("w")
    ).first()["w"]
    return newest


def read_new_bronze(watermark):
    bronze = spark.read.format("delta").load(table_path("lh_bronze", "bronze_weather"))
    bronze = bronze.filter(F.col("source_id").isin(list(SOURCE_KIND)))
    if watermark is not None:
        bronze = bronze.filter(F.col("_ingest_ts") > F.to_timestamp(F.lit(watermark)))
    return bronze


def not_yet_quarantined(bad_df):
    """Drop bad rows that an earlier run already put in quarantine_weather (same file, same hour).

    A run that fails on a data-quality error writes its quarantine rows and stops before the MERGE,
    so the next run reads the same file again; this keeps quarantine free of repeats.
    """
    path = table_path("lh_silver", "quarantine_weather")
    if not DeltaTable.isDeltaTable(spark, path):
        return bad_df
    seen = (
        spark.read.format("delta").load(path)
        .select(F.col("_source_file").alias("_q_file"), F.col("hour_utc").alias("_q_hour"))
        .distinct()
    )
    # eqNullSafe: a row quarantined for a missing hour_utc must match its earlier copy too.
    match = F.col("_source_file").eqNullSafe(F.col("_q_file")) & F.col("hour_utc").cast("string").eqNullSafe(F.col("_q_hour"))
    return bad_df.join(seen, match, "left_anti")


def merge_into_silver(rows):
    """MERGE rows into weather_hourly on hour_utc with the ADR-018 condition; return (inserted, updated)."""
    target = DeltaTable.forName(spark, TABLE)
    (
        target.alias("t")
        .merge(rows.alias("s"), "t.hour_utc = s.hour_utc")
        .whenMatchedUpdateAll(condition=UPSERT_CONDITION)
        .whenNotMatchedInsertAll()
        .execute()
    )
    last = target.history(1).select("operation", "operationMetrics").first()
    if last["operation"] != "MERGE":
        raise RuntimeError(f"expected the MERGE as the table's last commit, found {last['operation']}")
    metrics = last["operationMetrics"]
    return int(metrics.get("numTargetRowsInserted", "0")), int(metrics.get("numTargetRowsUpdated", "0"))


def table_checks():
    """hour_unique (error) and the archive gap (warn) over the whole table; returns apply_rules results."""
    archive = F.col("data_kind") == "archive"
    by_hour = Window.partitionBy("hour_utc")
    by_kind = Window.partitionBy("data_kind").orderBy("hour_utc")
    missing = (F.unix_timestamp("hour_utc") - F.unix_timestamp(F.lag("hour_utc").over(by_kind))) / 3600 - 1
    checked = spark.table(TABLE).withColumns({
        "_rows_for_hour": F.count(F.lit(1)).over(by_hour),
        "_missing_hours_before": F.when(archive, missing),
    })
    _good, _bad, results = apply_rules(checked, TABLE_RULES, table=TABLE)
    return results


def main():
    spark.sql(DDL)
    watermark = current_watermark()
    hours = weather_hours(read_new_bronze(watermark)).persist()
    try:
        counts = hours.agg(
            F.countDistinct("_source_file").alias("files"),
            F.count(F.lit(1)).alias("hours"),
            F.sum(F.col("_all_null_archive").cast("int")).alias("all_null"),
        ).first()
        files, rows_read, all_null = counts["files"], counts["hours"], counts["all_null"] or 0

        candidates = hours.filter(~F.col("_all_null_archive")).drop("_all_null_archive")
        good, bad, batch_results = apply_rules(candidates, BATCH_RULES, table=TABLE)
        rejected = write_quarantine(not_yet_quarantined(bad), "weather", run_id)
        raise_if_failed(batch_results)

        best = to_contract(best_row_per_hour(good))
        inserted = updated = 0
        if rows_read - all_null > 0:
            inserted, updated = merge_into_silver(best)
    finally:
        hours.unpersist()

    table_results = table_checks()
    raise_if_failed(table_results)
    message = (
        f"watermark before {watermark}; files {files}; hours {rows_read}; all-null archive hours dropped {all_null}; "
        f"inserted {inserted}; updated {updated}; quarantined {rejected}"
    )
    return exit_payload(
        NOTEBOOK, run_id, rows_read, inserted + updated, rejected,
        dq=batch_results + table_results, message=message,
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
