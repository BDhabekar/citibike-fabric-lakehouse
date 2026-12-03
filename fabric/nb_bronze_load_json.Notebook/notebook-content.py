# Fabric notebook source

# METADATA ********************

# META {
# META   "kernel_info": {
# META     "name": "synapse_pyspark"
# META   }
# META }

# MARKDOWN ********************

# # nb_bronze_load_json
# 
# **Purpose.** Load every landed JSON file not yet in bronze into its bronze table, one row per file, with the file's lineage. Spark Structured Streaming with `trigger(availableNow=True)` and one checkpoint per source, so each run reads exactly the files the last run did not (ADR-008).
# 
# **Inputs.** `Files/bronze/<source_id>/ingest_date=YYYY-MM-DD/run_id=<run_id>/*.json` in `lh_bronze`, which the first code cell makes the session's default lakehouse by name, so no lakehouse or workspace id is stored in Git (ADR-032). Parameters `run_id` and `source_ids` (comma list).
# 
# **Outputs.** Delta tables `bronze_weather` (`weather_archive`, `weather_forecast`) and `bronze_gbfs` (`gbfs_station_information`, `gbfs_system_regions`), contract in `docs/data-contracts.md` §2. Checkpoints in `Files/_checkpoints/<source_id>/`. Exit JSON per `docs/conventions.md` §6, with the rows written per source in `message`.
# 
# **Built in** T029 (pass B: proven on `weather_archive`; the GBFS sources in T025, the forecast in T027).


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
source_ids = "weather_archive,weather_forecast,gbfs_station_information,gbfs_system_regions"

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

import json

from pyspark.sql import functions as F
from pyspark.sql import types as T

NOTEBOOK = "nb_bronze_load_json"

# One bronze table per family of JSON sources (docs/data-contracts.md §2).
TARGET_TABLE = {
    "weather_archive": "bronze_weather",
    "weather_forecast": "bronze_weather",
    "gbfs_station_information": "bronze_gbfs",
    "gbfs_system_regions": "bronze_gbfs",
}

# Contract DDL. Created once, never dropped: the explicit types and NOT NULLs are the contract,
# not whatever the first append would infer.
DDL = {
    "bronze_weather": """
        CREATE TABLE IF NOT EXISTS bronze_weather (
            source_id STRING NOT NULL,
            payload STRING NOT NULL,
            latitude DOUBLE,
            longitude DOUBLE,
            utc_offset_seconds INT,
            _source_file STRING NOT NULL,
            _ingest_date DATE NOT NULL,
            _run_id STRING NOT NULL,
            _ingest_ts TIMESTAMP NOT NULL
        ) USING DELTA PARTITIONED BY (_ingest_date)""",
    "bronze_gbfs": """
        CREATE TABLE IF NOT EXISTS bronze_gbfs (
            source_id STRING NOT NULL,
            feed_last_updated BIGINT,
            feed_ttl INT,
            feed_version STRING,
            payload STRING NOT NULL,
            _source_file STRING NOT NULL,
            _ingest_date DATE NOT NULL,
            _run_id STRING NOT NULL,
            _ingest_ts TIMESTAMP NOT NULL
        ) USING DELTA PARTITIONED BY (_ingest_date)""",
}

PATH_SCHEMA = T.StructType([
    T.StructField("_source_file", T.StringType(), False),
    T.StructField("_ingest_date", T.StringType(), False),
    T.StructField("_run_id", T.StringType(), False),
])


def parse_source_ids(text):
    """'a, b' -> ['a', 'b'] in the given order, no repeats; ValueError for an unknown source."""
    ids = []
    for part in (text or "").split(","):
        s = part.strip()
        if not s:
            continue
        if s not in TARGET_TABLE:
            raise ValueError(f"unknown source_id {s!r}; expected some of {sorted(TARGET_TABLE)}")
        if s not in ids:
            ids.append(s)
    if not ids:
        raise ValueError("source_ids is empty")
    return ids


def lineage_from_paths(batch_df):
    """One row per file: _source_file, _ingest_date and _run_id parsed by nb_lib_common.parse_landing_path.

    A micro-batch holds one row per file, so collecting the paths to the driver is small. A path
    that is not a landing path raises here and the run fails, rather than landing a row with nulls.
    """
    rows = []
    for r in batch_df.select("_source_file").distinct().collect():
        _sid, ingest_date, run_id = parse_landing_path(r["_source_file"])
        rows.append((r["_source_file"], ingest_date, run_id))
    return spark.createDataFrame(rows, PATH_SCHEMA).withColumn("_ingest_date", F.to_date("_ingest_date"))


def shape_for_table(df, source_id):
    """Select the contract columns, in contract order, from (payload, _source_file + lineage)."""
    lineage = [
        F.col("_source_file"),
        F.col("_ingest_date"),
        F.col("_run_id"),
        F.current_timestamp().alias("_ingest_ts"),
    ]
    p = F.col("payload")
    if TARGET_TABLE[source_id] == "bronze_weather":
        cols = [
            F.lit(source_id).alias("source_id"),
            p,
            F.get_json_object(p, "$.latitude").cast("double").alias("latitude"),
            F.get_json_object(p, "$.longitude").cast("double").alias("longitude"),
            F.get_json_object(p, "$.utc_offset_seconds").cast("int").alias("utc_offset_seconds"),
        ]
    else:
        cols = [
            F.lit(source_id).alias("source_id"),
            F.get_json_object(p, "$.last_updated").cast("bigint").alias("feed_last_updated"),
            F.get_json_object(p, "$.ttl").cast("int").alias("feed_ttl"),
            F.get_json_object(p, "$.version").alias("feed_version"),
            p,
        ]
    return df.select(*cols, *lineage)


def load_source(source_id, written):
    """Stream the files of one source not yet seen by its checkpoint into its bronze table."""
    table = TARGET_TABLE[source_id]
    source_dir = f"Files/bronze/{source_id}"
    if not notebookutils.fs.exists(source_dir):
        written[source_id] = 0  # nothing has ever landed for this source (e.g. a pass C source)
        return
    spark.sql(DDL[table])

    def write_batch(batch_df, batch_id):
        if batch_df.isEmpty():
            return
        out = shape_for_table(batch_df.join(lineage_from_paths(batch_df), "_source_file"), source_id)
        n = out.count()
        # txnAppId + txnVersion make the append idempotent: if this batch is retried after the
        # write but before the checkpoint commit, Delta skips it instead of adding the rows twice.
        (out.write.format("delta").mode("append").partitionBy("_ingest_date")
            .option("txnAppId", f"{NOTEBOOK}.{source_id}")
            .option("txnVersion", batch_id)
            .saveAsTable(table))
        written[source_id] += n

    written[source_id] = 0
    stream = (
        spark.readStream.format("text")
        .option("wholetext", True)
        .load(f"{source_dir}/*/*/*.json")
        .select(F.col("value").alias("payload"), F.col("_metadata.file_path").alias("_source_file"))
        .writeStream
        .foreachBatch(write_batch)
        .option("checkpointLocation", f"Files/_checkpoints/{source_id}/")
        .trigger(availableNow=True)
        .queryName(f"{NOTEBOOK}_{source_id}")
        .start()
    )
    stream.awaitTermination()


def main():
    ids = parse_source_ids(source_ids)
    # Every path here is relative to the default lakehouse. Without it, each source would look
    # empty and the run would "succeed" with 0 rows, so fail loudly instead.
    if not notebookutils.fs.exists("Files/bronze"):
        raise RuntimeError("Files/bronze not found: the session's default lakehouse must be lh_bronze (first code cell)")
    written = {}
    for source_id in ids:
        load_source(source_id, written)
    total = sum(written.values())
    per_source = ", ".join(f"{k}={v}" for k, v in written.items())
    # One row per file in bronze, so files read = rows written; nothing is rejected at this layer.
    return exit_payload(NOTEBOOK, run_id, total, total, 0, message=f"rows per source: {per_source}")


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
