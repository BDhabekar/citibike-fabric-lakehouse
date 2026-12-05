# Fabric notebook source

# METADATA ********************

# META {
# META   "kernel_info": {
# META     "name": "synapse_pyspark"
# META   }
# META }

# MARKDOWN ********************

# # nb_bronze_load_trips
# 
# **Purpose.** Load one month of Citi Bike trip CSVs into `bronze_trips`, one row per CSV line, every source column kept as text exactly as published, plus the month and the lineage columns. A rerun replaces that month's partition and nothing else (`replaceWhere`).
# 
# **Inputs.** Every `*.csv` under `Files/bronze/trips/month=<trip_month>/` in `lh_bronze` (read recursively), which `pl_ingest_trips_month` lands (ADR-027). The first code cell makes `lh_bronze` the session's default lakehouse by name, so no lakehouse or workspace id is stored in Git (ADR-032). Parameters `run_id` and `trip_month` (`YYYYMM`).
# 
# **Outputs.** Delta table `bronze_trips`, partitioned by `trip_month`, contract in `docs/data-contracts.md` §2. Exit JSON per `docs/conventions.md` §6: rows written from the Delta history of this write, the file count in `message`.
# 
# **Built in** T030 (pass C, proven on 202604).


# CELL ********************

# MAGIC %%configure
# MAGIC {"defaultLakehouse": {"name": "lh_bronze"}}

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# PARAMETERS CELL ********************

run_id = "manual"
trip_month = "202604"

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

from delta.tables import DeltaTable
from pyspark.sql import functions as F
from pyspark.sql import types as T

NOTEBOOK = "nb_bronze_load_trips"
TABLE = "bronze_trips"

# The 13 source columns, in the order of the published header (docs/sources.md §4).
TRIP_COLUMNS = (
    "ride_id", "rideable_type", "started_at", "ended_at",
    "start_station_name", "start_station_id", "end_station_name", "end_station_id",
    "start_lat", "start_lng", "end_lat", "end_lng", "member_casual",
)

# All text: bronze keeps the CSV as published; types are a silver decision (T041).
TRIP_SCHEMA = T.StructType([T.StructField(c, T.StringType(), True) for c in TRIP_COLUMNS])

CONTRACT_COLUMNS = (*TRIP_COLUMNS, "trip_month", "_source_file", "_ingest_ts", "_run_id")

# Contract DDL. Created once, never dropped: the NOT NULLs and the partition column are the contract,
# not whatever the first overwrite would infer.
DDL = f"""
    CREATE TABLE IF NOT EXISTS {TABLE} (
        {", ".join(f"{c} STRING" for c in TRIP_COLUMNS)},
        trip_month STRING NOT NULL,
        _source_file STRING NOT NULL,
        _ingest_ts TIMESTAMP NOT NULL,
        _run_id STRING NOT NULL
    ) USING DELTA PARTITIONED BY (trip_month)"""

_TRIP_MONTH_RE = re.compile(r"[0-9]{4}(0[1-9]|1[0-2])")


def check_trip_month(text):
    """'202604' -> '202604'; ValueError for anything that is not YYYYMM with a month 01-12.

    The value goes into a folder name and into the replaceWhere predicate, so it is checked first.
    """
    if not isinstance(text, str) or not _TRIP_MONTH_RE.fullmatch(text.strip()):
        raise ValueError(f"trip_month must be YYYYMM with a month 01-12, got {text!r}")
    return text.strip()


def month_dir(month):
    return f"Files/bronze/trips/month={month}"


def read_month(month):
    """The month's CSVs as text, plus the file each row came from.

    enforceSchema false: Spark compares every file's header with the 13 names, by position, and fails
    the read if a file differs. A changed source format stops here, loudly, instead of shifting columns.
    The check runs when the columns are read (the write); a bare count() prunes them and skips it.
    Row-level problems are not rejected in bronze (mode PERMISSIVE, the default): one row per line,
    and silver decides what a bad row is.
    escape '"': the CSVs follow RFC 4180, where a quote inside a quoted field is doubled.
    """
    return (
        spark.read.format("csv")
        .schema(TRIP_SCHEMA)
        .option("header", True)
        .option("enforceSchema", False)
        .option("quote", '"')
        .option("escape", '"')
        .option("recursiveFileLookup", True)
        .option("pathGlobFilter", "*.csv")
        .load(month_dir(month))
        .select(*TRIP_COLUMNS, F.col("_metadata.file_path").alias("_source_file"))
    )


def shape_for_table(df, month):
    """Contract columns in contract order: the 13 source columns, trip_month, then lineage."""
    out = add_lineage_columns(df, "_source_file", run_id).withColumn("trip_month", F.lit(month))
    return out.select(*CONTRACT_COLUMNS)


def write_month(df, month):
    """Replace the month's partition, and only it. Other months are untouched, so a rerun is safe."""
    spark.sql(DDL)
    (
        df.write.format("delta")
        .mode("overwrite")
        .option("replaceWhere", f"trip_month = '{month}'")
        .partitionBy("trip_month")
        .saveAsTable(TABLE)
    )


def last_write(month):
    """(version, rows written) of the write just made, read from the Delta history, not by a count()."""
    h = DeltaTable.forName(spark, TABLE).history(1).first()
    params = h["operationParameters"] or {}
    if h["operation"] != "WRITE" or month not in (params.get("predicate") or ""):
        raise RuntimeError(
            f"last {TABLE} commit (version {h['version']}, {h['operation']}, {params}) "
            f"is not this month's replaceWhere write"
        )
    return h["version"], int(h["operationMetrics"]["numOutputRows"])


def main():
    month = check_trip_month(trip_month)
    # Every path here is relative to the default lakehouse. Without it, the month folder would look
    # missing and the message would blame the landing, so check the lakehouse first.
    if not notebookutils.fs.exists("Files/bronze"):
        raise RuntimeError("Files/bronze not found: the session's default lakehouse must be lh_bronze (first code cell)")
    folder = month_dir(month)
    if not notebookutils.fs.exists(folder):
        raise RuntimeError(f"{folder} not found: run pl_ingest_trips_month for {month} first")
    df = read_month(month)
    files = df.inputFiles()
    if not files:
        # Writing an empty frame with replaceWhere would wipe the month, so stop before the write.
        raise RuntimeError(f"no CSV under {folder}: run pl_ingest_trips_month for {month} again")
    write_month(shape_for_table(df, month), month)
    version, rows = last_write(month)
    # One row per CSV line in bronze, so rows read = rows written; nothing is rejected at this layer.
    return exit_payload(
        NOTEBOOK, run_id, rows, rows, 0,
        message=f"trip_month {month}: {len(files)} CSV files, {rows} rows, {TABLE} version {version}",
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
