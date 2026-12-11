# Fabric notebook source

# METADATA ********************

# META {
# META   "kernel_info": {
# META     "name": "synapse_pyspark"
# META   },
# META   "dependencies": {}
# META }

# CELL ********************

from pyspark.sql import DataFrame, Window, functions as F


def add_lineage_columns(df: DataFrame, source_file_col: str, run_id: str) -> DataFrame:
    """Add the three lineage columns of docs/data-contracts.md to a DataFrame.

    source_file_col: name of the column that already holds the file path.
    Returns df plus _source_file (string), _run_id (string), _ingest_ts (timestamp).
    """
    if source_file_col not in df.columns:
        raise ValueError(f"source_file_col '{source_file_col}' is not a column of the DataFrame")
    return (
        df.withColumn("_source_file", F.col(source_file_col).cast("string"))
        .withColumn("_run_id", F.lit(run_id).cast("string"))
        .withColumn("_ingest_ts", F.current_timestamp())
    )

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

import json
import re
from datetime import datetime

# Sources that land under Files/bronze/<source_id>/ingest_date=YYYY-MM-DD/run_id=<run_id>/
# (docs/data-contracts.md §1). trips is not here: it lands under month=YYYYMM.
LANDING_SOURCES = ("weather_archive", "weather_forecast", "gbfs_station_information", "gbfs_system_regions")

CONFIG_LIBRARY = "vl_citibike"
# Must match fabric/vl_citibike.VariableLibrary/variables.json; a test fails when they drift.
CONFIG_VARIABLES = (
    "env_name", "gbfs_base_url", "weather_archive_url", "weather_forecast_url",
    "weather_latitude", "weather_longitude", "weather_hourly_vars", "trips_base_url",
    "backfill_first_month", "backfill_last_month", "weather_backfill_start", "dq_max_reject_pct",
)

LAKEHOUSES = ("lh_bronze", "lh_silver")
ONELAKE_HOST = "onelake.dfs.fabric.microsoft.com"

# ctl.run_log.details_json is nvarchar(8000); ctl.usp_run_end fails above it (T021).
EXIT_JSON_MAX_CHARS = 8000

# ASCII only: \d would also accept digits from other scripts.
_DATE_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_RUN_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}")
_TABLE_RE = re.compile(r"[a-z][a-z0-9_]{0,127}")
_WORKSPACE_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,255}")
# The landing folders, anchored at a path segment so 'xFiles/bronze/...' does not count.
_LANDING_RE = re.compile(r"(?:^|/)Files/bronze/([^/]+)/ingest_date=([^/]+)/run_id=([^/]+)(?=/|$)")


def _preview(value, limit=200):
    """repr() of a value for an error message, cut short so a log never carries a huge string."""
    text = repr(value)
    return text if len(text) <= limit else text[:limit] + "...'"

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

def _validate_ingest_date(ingest_date):
    if not isinstance(ingest_date, str) or not _DATE_RE.fullmatch(ingest_date):
        raise ValueError(f"ingest_date must be YYYY-MM-DD, got {_preview(ingest_date)}")
    try:
        datetime.strptime(ingest_date, "%Y-%m-%d")
    except ValueError:
        raise ValueError(f"ingest_date is not a real calendar date, got {_preview(ingest_date)}") from None


def _validate_run_id(run_id):
    if not isinstance(run_id, str) or not _RUN_ID_RE.fullmatch(run_id):
        raise ValueError(
            "run_id must be 1-128 letters, digits, '_' or '-', starting with a letter or digit, "
            f"got {_preview(run_id)}"
        )


def _validate_landing_source(source_id):
    if source_id not in LANDING_SOURCES:
        raise ValueError(f"source_id must be one of {LANDING_SOURCES}, got {_preview(source_id)}")


def landing_dir(source_id, ingest_date, run_id):
    """Return 'Files/bronze/<source_id>/ingest_date=<ingest_date>/run_id=<run_id>', no trailing slash.

    The path is relative to the lakehouse root, the form the lakehouse's default mount and
    notebookutils.fs accept. Callers add '/<file name>'.
    ValueError, naming the parameter, when source_id is not in LANDING_SOURCES, ingest_date is not a
    real YYYY-MM-DD date, or run_id has characters a folder name must not carry ('/', '=', spaces, '..').
    """
    _validate_landing_source(source_id)
    _validate_ingest_date(ingest_date)
    _validate_run_id(run_id)
    return f"Files/bronze/{source_id}/ingest_date={ingest_date}/run_id={run_id}"


def parse_landing_path(path):
    """Return (source_id, ingest_date, run_id) from the path of a landed file or folder.

    Accepts a relative path ('Files/bronze/...'), a full abfss:// path and a '/lakehouse/default/...'
    path, with or without a file name or trailing slash. Every part is checked with the same rules
    as landing_dir, so parse_landing_path(landing_dir(s, d, r) + '/f.json') == (s, d, r).
    ValueError when the path has no landing folder, has more than one, or a part fails its check.
    """
    if not isinstance(path, str) or not path:
        raise ValueError(f"path must be a non-empty string, got {_preview(path)}")
    matches = _LANDING_RE.findall(path)
    if not matches:
        raise ValueError(f"not a landing path (no Files/bronze/<source>/ingest_date=/run_id=): {_preview(path)}")
    if len(matches) > 1:
        raise ValueError(f"path holds more than one landing folder: {_preview(path)}")
    source_id, ingest_date, run_id = matches[0]
    _validate_landing_source(source_id)
    _validate_ingest_date(ingest_date)
    _validate_run_id(run_id)
    return (source_id, ingest_date, run_id)

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

def _validate_count(name, value):
    # bool is a subclass of int in Python, so True would otherwise pass as 1.
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{name} must be an int >= 0, got {_preview(value)}")


def exit_payload(notebook, run_id, rows_read, rows_written, rows_rejected, watermark=None, dq=None, message=""):
    """Return the exit JSON of docs/conventions.md §6 as text, keys in contract order.

    A notebook calls notebookutils.notebook.exit(exit_payload(...)) only when it succeeded;
    a failure raises, so status is always "succeeded" here.
    watermark: the new high-water mark as text (an ISO date or YYYYMM), or None.
    dq: a list of rule-result dicts, [] when None. message: short text for the run log.
    ValueError, naming the field, for a wrong type or value; ValueError mentioning the limit when
    the JSON is longer than EXIT_JSON_MAX_CHARS, so the notebook fails, not ctl.usp_run_end.
    Never put secrets or connection strings in message: it is stored in ctl.run_log.
    """
    if not isinstance(notebook, str) or not notebook.strip():
        raise ValueError(f"notebook must be a non-empty string, got {_preview(notebook)}")
    if not isinstance(run_id, str) or not run_id:
        raise ValueError(f"run_id must be a non-empty string, got {_preview(run_id)}")
    _validate_run_id(run_id)
    _validate_count("rows_read", rows_read)
    _validate_count("rows_written", rows_written)
    _validate_count("rows_rejected", rows_rejected)
    if watermark is not None and not isinstance(watermark, str):
        raise ValueError(f"watermark must be text or None, got {_preview(watermark)}")
    if dq is None:
        dq = []
    if not isinstance(dq, (list, tuple)) or not all(isinstance(row, dict) for row in dq):
        raise ValueError(f"dq must be a list of dicts, got {_preview(dq)}")
    if not isinstance(message, str):
        raise ValueError(f"message must be text, got {_preview(message)}")

    payload = {
        "status": "succeeded",
        "notebook": notebook,
        "run_id": run_id,
        "rows_read": rows_read,
        "rows_written": rows_written,
        "rows_rejected": rows_rejected,
        "watermark": watermark,
        "dq": list(dq),
        "message": message,
    }
    try:
        # allow_nan=False: NaN or Infinity in a dq value is not valid JSON and OPENJSON would reject it.
        text = json.dumps(payload, ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"dq holds a value that is not plain JSON (str, number, bool, None): {exc}") from None
    if len(text) > EXIT_JSON_MAX_CHARS:
        raise ValueError(
            f"exit payload is {len(text)} characters; ctl.run_log holds {EXIT_JSON_MAX_CHARS}. "
            "Shorten message or log fewer dq rows."
        )
    return text

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

def get_config():
    """Return {name: value} for every name in CONFIG_VARIABLES, read from vl_citibike's active value set.

    Reads the library each call (not at %run time), so a test can stand in for notebookutils.
    RuntimeError listing every variable it could not read; values are never put in the message.
    """
    import notebookutils  # Fabric only; imported here so CI can import this notebook

    config, failed = {}, []
    for name in CONFIG_VARIABLES:
        try:
            config[name] = notebookutils.variableLibrary.get(f"$(/**/{CONFIG_LIBRARY}/{name})")
        except Exception as exc:  # noqa: BLE001 - collect every failure, then raise once
            failed.append(f"{name} ({type(exc).__name__})")
    if failed:
        raise RuntimeError(f"could not read from variable library {CONFIG_LIBRARY}: {', '.join(failed)}")
    return config


def table_path(lakehouse, table):
    """Return abfss://<workspace>@onelake.dfs.fabric.microsoft.com/<lakehouse>.Lakehouse/Tables/<table>.

    The workspace is the one the notebook runs in, so the same code points at dev, test or prod.
    Arguments are checked before Fabric is asked anything. ValueError naming 'lakehouse' or
    'table' for a bad argument; RuntimeError when the workspace name cannot go into a path.
    """
    if lakehouse not in LAKEHOUSES:
        raise ValueError(f"lakehouse must be one of {LAKEHOUSES}, got {_preview(lakehouse)}")
    if not isinstance(table, str) or not _TABLE_RE.fullmatch(table):
        raise ValueError(
            "table must be 1-128 lowercase letters, digits or '_', starting with a letter, "
            f"got {_preview(table)}"
        )
    import notebookutils  # Fabric only

    workspace = notebookutils.runtime.context["currentWorkspaceName"]
    if not isinstance(workspace, str) or not _WORKSPACE_RE.fullmatch(workspace):
        raise RuntimeError(f"workspace name {_preview(workspace)} cannot be used in a OneLake path")
    return f"abfss://{workspace}@{ONELAKE_HOST}/{lakehouse}.Lakehouse/Tables/{table}"

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

# Data-quality rules (T032): docs/conventions.md §6 (exit payload "dq"), docs/data-contracts.md §3 (quarantine).
# A rule is a dict: name, severity ("error" or "warn"), condition (Spark SQL, true for a GOOD row),
# threshold_pct (the share of failing rows, 0-100, that still lets the run pass), optional reason.
import math

DQ_SEVERITIES = ("error", "warn")
DQ_RULE_KEYS = ("name", "severity", "condition", "threshold_pct")
DQ_RESULT_KEYS = ("table", "rule", "severity", "rows_checked", "rows_failed", "threshold_pct", "passed")
_RULE_NAME_RE = re.compile(r"[a-z][a-z0-9_]{0,63}")


class DataQualityError(RuntimeError):
    """Raised by raise_if_failed when an error rule fails more rows than its threshold allows."""


def _validate_rules(rules):
    if not isinstance(rules, (list, tuple)) or not rules:
        raise ValueError(f"rules must be a non-empty list of dicts, got {_preview(rules)}")
    seen = set()
    for i, rule in enumerate(rules):
        if not isinstance(rule, dict):
            raise ValueError(f"rules[{i}] must be a dict, got {_preview(rule)}")
        missing = [key for key in DQ_RULE_KEYS if key not in rule]
        if missing:
            raise ValueError(f"rules[{i}] is missing {', '.join(missing)}")
        unknown = sorted(set(rule) - set(DQ_RULE_KEYS) - {"reason"})
        if unknown:
            raise ValueError(f"rules[{i}] has unknown keys {', '.join(unknown)}")
        name = rule["name"]
        if not isinstance(name, str) or not _RULE_NAME_RE.fullmatch(name):
            raise ValueError(
                f"rules[{i}] name must be 1-64 lowercase letters, digits or '_', starting with a letter, "
                f"got {_preview(name)}"
            )
        if name in seen:
            raise ValueError(f"rule name {name} appears twice")
        seen.add(name)
        if rule["severity"] not in DQ_SEVERITIES:
            raise ValueError(f"rule {name}: severity must be one of {DQ_SEVERITIES}, got {_preview(rule['severity'])}")
        if not isinstance(rule["condition"], str) or not rule["condition"].strip():
            raise ValueError(f"rule {name}: condition must be a non-empty Spark SQL expression")
        threshold = rule["threshold_pct"]
        if (
            isinstance(threshold, bool)
            or not isinstance(threshold, (int, float))
            or not math.isfinite(threshold)
            or not 0 <= threshold <= 100
        ):
            raise ValueError(f"rule {name}: threshold_pct must be a number from 0 to 100, got {_preview(threshold)}")
        if "reason" in rule and (not isinstance(rule["reason"], str) or not rule["reason"].strip()):
            raise ValueError(f"rule {name}: reason, when given, must be non-empty text")


def apply_rules(df, rules, table=None):
    """Check df against rules and split it. Returns (good_df, bad_df, results).

    A row fails a rule when the condition is false or null. bad_df holds the rows that fail at least
    one error rule, with dq_rule and dq_reason set by the FIRST error rule (in list order) they fail.
    Warn rules never move a row; they are only counted. results is a list of dicts with the keys of
    DQ_RESULT_KEYS, ready for exit_payload(dq=...): passed is rows_failed / rows_checked * 100 <= threshold_pct.
    table: the contract table name the results are reported under (None leaves it null).
    Reads no storage of its own: one aggregation over df for the counts; good_df and bad_df stay lazy,
    so cache df first when it is expensive to compute. ValueError for a bad rule or a condition that
    does not parse, names an unknown column or is not boolean.
    """
    from pyspark.errors import AnalysisException

    _validate_rules(rules)
    if table is not None and (not isinstance(table, str) or not _TABLE_RE.fullmatch(table)):
        raise ValueError(f"table must be a contract table name or None, got {_preview(table)}")
    taken = [col for col in ("dq_rule", "dq_reason") if col in df.columns]
    if taken:
        raise ValueError(f"df already has {', '.join(taken)}; apply_rules adds them")

    fails = []
    for rule in rules:
        try:
            condition = F.expr(rule["condition"])
            kind = df.select(condition.alias("_c")).schema["_c"].dataType.typeName()
        except AnalysisException as exc:
            raise ValueError(f"rule {rule['name']}: condition {rule['condition']!r} does not work on df: {exc}") from None
        if kind != "boolean":
            raise ValueError(f"rule {rule['name']}: condition {rule['condition']!r} gives {kind}, not boolean")
        # A rule states what a good row looks like, so an unknown (null) answer counts as a failure.
        fails.append(~F.coalesce(condition, F.lit(False)))

    counts = df.agg(
        F.count(F.lit(1)).alias("rows"),
        *[F.sum(F.when(fail, 1).otherwise(0)).alias(f"f{i}") for i, fail in enumerate(fails)],
    ).first()
    rows_checked = counts["rows"]
    results = []
    for i, rule in enumerate(rules):
        rows_failed = counts[f"f{i}"] or 0  # sum over no rows is null
        failed_pct = rows_failed * 100.0 / rows_checked if rows_checked else 0.0
        results.append({
            "table": table,
            "rule": rule["name"],
            "severity": rule["severity"],
            "rows_checked": rows_checked,
            "rows_failed": rows_failed,
            "threshold_pct": float(rule["threshold_pct"]),
            "passed": failed_pct <= rule["threshold_pct"],
        })

    errors = [(rule, fail) for rule, fail in zip(rules, fails, strict=True) if rule["severity"] == "error"]
    if not errors:
        return df, df.limit(0).withColumns({"dq_rule": F.lit(None).cast("string"), "dq_reason": F.lit(None).cast("string")}), results
    dq_rule, dq_reason = F.lit(None).cast("string"), F.lit(None).cast("string")
    for rule, fail in reversed(errors):  # built from the last rule back, so the first failing rule wins
        reason = rule.get("reason") or f"not true: {rule['condition']}"
        dq_rule = F.when(fail, F.lit(rule["name"])).otherwise(dq_rule)
        dq_reason = F.when(fail, F.lit(reason)).otherwise(dq_reason)
    tagged = df.withColumns({"dq_rule": dq_rule, "dq_reason": dq_reason})
    good_df = tagged.filter(F.col("dq_rule").isNull()).drop("dq_rule", "dq_reason")
    bad_df = tagged.filter(F.col("dq_rule").isNotNull())
    return good_df, bad_df, results


def quarantine_frame(bad_df, run_id):
    """Shape bad_df for a quarantine table (docs/data-contracts.md §3), without writing it.

    Every column of the row as it arrived becomes a string (structs, arrays and maps as JSON), then
    dq_rule, dq_reason, _run_id (this run) and _quarantined_ts follow. An arriving _run_id (a bronze
    lineage column) is kept as _source_run_id, so this run's id does not overwrite it.
    """
    if not isinstance(run_id, str) or not run_id:
        raise ValueError(f"run_id must be a non-empty string, got {_preview(run_id)}")
    _validate_run_id(run_id)
    missing = [col for col in ("dq_rule", "dq_reason") if col not in bad_df.columns]
    if missing:
        raise ValueError(f"bad_df has no {', '.join(missing)}; pass the bad_df that apply_rules returned")
    if "_quarantined_ts" in bad_df.columns or "_source_run_id" in bad_df.columns:
        raise ValueError("bad_df already has _quarantined_ts or _source_run_id")
    arrived = []
    for field in bad_df.schema.fields:
        if field.name in ("dq_rule", "dq_reason"):
            continue
        col = F.col(f"`{field.name}`")
        if field.dataType.typeName() in ("struct", "array", "map"):
            value = F.to_json(col)
        else:
            value = col.cast("string")
        arrived.append(value.alias("_source_run_id" if field.name == "_run_id" else field.name))
    return bad_df.select(
        *arrived,
        F.col("dq_rule").cast("string").alias("dq_rule"),
        F.col("dq_reason").cast("string").alias("dq_reason"),
        F.lit(run_id).cast("string").alias("_run_id"),
        F.current_timestamp().alias("_quarantined_ts"),
    )


def write_quarantine(bad_df, table, run_id):
    """Append bad_df to quarantine_<table> in lh_silver (Delta, append only). Returns the rows written.

    Writes nothing, and creates no empty table version, when bad_df has no rows. mergeSchema lets a
    new source column arrive without failing the run; every column is a string, so no type can clash.
    """
    if not isinstance(table, str) or not _TABLE_RE.fullmatch(table):
        raise ValueError(f"table must be a contract table name, got {_preview(table)}")
    frame = quarantine_frame(bad_df, run_id)
    path = table_path("lh_silver", f"quarantine_{table}")
    frame = frame.persist()  # counted, then written: compute the bad rows once
    try:
        rows = frame.count()
        if rows:
            frame.write.format("delta").mode("append").option("mergeSchema", "true").save(path)
    finally:
        frame.unpersist()
    return rows


def raise_if_failed(results):
    """Raise DataQualityError naming every error rule whose result did not pass; return None otherwise.

    Warn rules never raise. Call it after write_quarantine, so the bad rows are kept before the run fails.
    """
    if not isinstance(results, (list, tuple)) or not all(isinstance(row, dict) for row in results):
        raise ValueError(f"results must be the list apply_rules returned, got {_preview(results)}")
    failed = []
    for row in results:
        missing = [key for key in DQ_RESULT_KEYS if key not in row]
        if missing:
            raise ValueError(f"result {_preview(row)} is missing {', '.join(missing)}")
        if row["severity"] == "error" and not row["passed"]:
            checked = row["rows_checked"]
            pct = row["rows_failed"] * 100.0 / checked if checked else 0.0
            failed.append(
                f"{row['table'] or '(no table)'}.{row['rule']}: {row['rows_failed']} of {checked} rows "
                f"({pct:.2f}%) over the {row['threshold_pct']:g}% threshold"
            )
    if failed:
        raise DataQualityError("data-quality check failed: " + "; ".join(failed))

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

# Open-Meteo hourly payloads (T034): docs/sources.md §1 (parallel arrays), docs/data-contracts.md §3 (weather_hourly).
# "hourly" holds one array per variable, all indexed by "time": element i of each array belongs to time[i].

LOCAL_TIME_ZONE = "America/New_York"  # ADR-009: UTC in storage, New York local time computed once in Spark

# (Open-Meteo variable, weather_hourly column, column type), in contract order. The request's variable list
# (vl_citibike weather_hourly_vars) must name the same variables; a test fails when they drift.
OPEN_METEO_HOURLY_COLUMNS = (
    ("temperature_2m", "temperature_c", "double"),
    ("apparent_temperature", "apparent_temperature_c", "double"),
    ("relative_humidity_2m", "relative_humidity_pct", "int"),
    ("precipitation", "precipitation_mm", "double"),
    ("rain", "rain_mm", "double"),
    ("snowfall", "snowfall_cm", "double"),
    ("cloud_cover", "cloud_cover_pct", "int"),
    ("wind_speed_10m", "wind_speed_kmh", "double"),
    ("weather_code", "weather_code", "int"),
)

# Explicit schema for from_json (docs/conventions.md §4). Every measured array is read as double, then cast:
# a whole-number field typed int would turn the record null if the API ever wrote 65.0 instead of 65.
OPEN_METEO_HOURLY_SCHEMA = (
    "utc_offset_seconds int, hourly struct<time: array<string>, "
    + ", ".join(f"{name}: array<double>" for name, _, _ in OPEN_METEO_HOURLY_COLUMNS)
    + ">"
)

OPEN_METEO_OUTPUT_COLUMNS = ("hour_utc", "hour_local", *(column for _, column, _ in OPEN_METEO_HOURLY_COLUMNS))


def explode_open_meteo_hourly(df_payload):
    """Turn Open-Meteo payloads into one row per hour, with the weather_hourly column names.

    df_payload: rows with a string column `payload` (a bronze_weather row, say). Its other columns are
    carried onto every hour of that payload; `payload` itself is dropped. Returns hour_utc, hour_local,
    the nine measured columns (docs/data-contracts.md §3), then the carried columns.

    - The arrays are zipped (arrays_zip) and exploded, so row i takes element i of every array.
    - A variable missing from the payload becomes a null column instead of losing the hours: arrays_zip
      gives null when any input array is null, so a missing array is replaced by nulls as long as `time`.
    - A null value stays null (the archive returns null for hours it has not measured yet).
    - `time` decides the hours: a longer array is cut to its length, a shorter one is padded with nulls.
    - hour_utc is `time` read as UTC, minus utc_offset_seconds (0 for this project's timezone=GMT requests,
      taken as 0 when absent), so the session time zone plays no part. hour_local is New York time.
    - A payload with no `hourly.time` gives no rows.
    """
    if "payload" not in df_payload.columns:
        raise ValueError("df_payload has no payload column")
    kind = df_payload.schema["payload"].dataType.typeName()
    if kind != "string":
        raise ValueError(f"payload must be a string column, got {kind}")
    taken = sorted(set(OPEN_METEO_OUTPUT_COLUMNS) & set(df_payload.columns))
    if taken:
        raise ValueError(f"df_payload already has {', '.join(taken)}; explode_open_meteo_hourly adds them")

    carried = [F.col(f"`{name}`") for name in df_payload.columns if name != "payload"]
    parsed = F.from_json(F.col("payload"), OPEN_METEO_HOURLY_SCHEMA)
    hourly = parsed["hourly"]
    times = hourly["time"]
    hours = F.greatest(F.size(times), F.lit(0))  # size(null) is -1 with ANSI off, as in Fabric's runtime
    arrays = [times.alias("time")]
    for name, _, _ in OPEN_METEO_HOURLY_COLUMNS:
        filler = F.array_repeat(F.lit(None).cast("double"), hours)
        # Cut to the length of time: arrays_zip pads to the LONGEST array, which would add hours with no time.
        arrays.append(F.slice(F.coalesce(hourly[name], filler), 1, hours).alias(name))

    exploded = df_payload.select(
        *carried,
        F.coalesce(parsed["utc_offset_seconds"], F.lit(0)).alias("_om_offset"),
        F.explode(F.arrays_zip(*arrays)).alias("_om_hour"),
    )
    # "2026-04-01T00:00" + "Z" pins the zone, so to_timestamp does not use the session time zone.
    wall = F.to_timestamp(F.concat(F.col("_om_hour.time"), F.lit("Z")), "yyyy-MM-dd'T'HH:mmX")
    hour_utc = F.timestamp_seconds(F.unix_timestamp(wall) - F.col("_om_offset"))
    measured = []
    for name, column, kind in OPEN_METEO_HOURLY_COLUMNS:
        value = F.col(f"_om_hour.{name}")
        if kind == "int":
            value = F.round(value)
        measured.append(value.cast(kind).alias(column))
    return exploded.select(
        hour_utc.alias("hour_utc"),
        F.from_utc_timestamp(hour_utc, LOCAL_TIME_ZONE).alias("hour_local"),
        *measured,
        *carried,
    )

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

# Weather source priority (T036): ADR-018. Pure functions, no storage, so CI tests them on a local Spark.
# Archive beats forecast; a newer file beats an older one of the same kind; a forecast never beats an archive row.

# bronze_weather source_id -> (data_kind, source_priority); a lower priority wins.
WEATHER_SOURCE_KIND = {
    "weather_archive": ("archive", 1),
    "weather_forecast": ("forecast", 2),
}

# The MERGE into weather_hourly (s = incoming row, t = silver row): replace only with a better source, or with a
# newer file of the same source. A forecast (2) never passes against an archive row (1), and an equal or older
# file never passes, so a re-run of the same rows changes nothing.
WEATHER_UPSERT_CONDITION = (
    "s.source_priority < t.source_priority "
    "OR (s.source_priority = t.source_priority AND s.generated_at_utc > t.generated_at_utc)"
)

WEATHER_PRIORITY_COLUMNS = ("hour_utc", "data_kind", "source_priority", "generated_at_utc", "_source_file")


def weather_all_null_archive():
    """Column: true for an archive hour whose nine measured values are all null (an hour the archive has not
    measured yet). Never null itself, so ~weather_all_null_archive() keeps forecast rows and rows with no kind."""
    all_null = F.lit(True)
    for _, column, _ in OPEN_METEO_HOURLY_COLUMNS:
        all_null = all_null & F.col(column).isNull()
    return F.coalesce(F.col("data_kind") == "archive", F.lit(False)) & all_null


def best_weather_rows(candidates):
    """The batch side of ADR-018: one row per hour_utc out of every file's rows for that hour.

    Drops all-null archive hours first, so an unmeasured archive hour never wins over a forecast for the same hour.
    Then keeps the lowest source_priority, then the newest generated_at_utc, then the larger _source_file, so the
    pick is the same on every run. Columns come back unchanged.
    """
    missing = [c for c in WEATHER_PRIORITY_COLUMNS if c not in candidates.columns]
    missing += [c for _, c, _ in OPEN_METEO_HOURLY_COLUMNS if c not in candidates.columns]
    if missing:
        raise ValueError(f"best_weather_rows needs {', '.join(missing)}")
    if "_weather_rank" in candidates.columns:
        raise ValueError("candidates already has _weather_rank; best_weather_rows adds it")
    order = Window.partitionBy("hour_utc").orderBy(
        F.col("source_priority").asc(), F.col("generated_at_utc").desc(), F.col("_source_file").desc()
    )
    return (
        candidates.filter(~weather_all_null_archive())
        .withColumn("_weather_rank", F.row_number().over(order))
        .filter(F.col("_weather_rank") == 1)
        .drop("_weather_rank")
    )

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

# GBFS system_regions (T037): docs/sources.md §3, docs/data-contracts.md §3 (region). Pure functions, no storage,
# so CI tests them on a local Spark. Every region in the feed is kept, with or without stations (Bharat, Dec 5, 2026).

GBFS_REGIONS_SOURCE_ID = "gbfs_system_regions"

# Explicit schema (docs/conventions.md §4): only data.regions[].region_id and name are read, so a field Lyft adds
# is ignored. region_id is read as text whatever its JSON type (GBFS says string; a number arrives as its digits).
GBFS_REGIONS_SCHEMA = "data struct<regions: array<struct<region_id: string, name: string>>>"

REGION_COLUMNS = ("region_id", "region_name", "feed_last_updated_utc")
_GBFS_SNAPSHOT_COLUMNS = ("source_id", "feed_last_updated", "payload", "_ingest_ts", "_source_file")

# Checked on the whole snapshot before region is rebuilt: one bad region rejects the file and the table keeps the
# last good snapshot (a dimension of a few rows is not published with a hole in it; there is no region quarantine).
REGION_RULES = [
    {"name": "region_id_present", "severity": "error",
     "condition": "region_id IS NOT NULL AND trim(region_id) <> ''",
     "threshold_pct": 0, "reason": "region_id missing or blank in data.regions[]"},
    {"name": "region_name_present", "severity": "error",
     "condition": "region_name IS NOT NULL AND trim(region_name) <> ''",
     "threshold_pct": 0, "reason": "name missing or blank in data.regions[]"},
    {"name": "feed_last_updated_present", "severity": "error",
     "condition": "feed_last_updated_utc IS NOT NULL",
     "threshold_pct": 0, "reason": "the file's envelope has no last_updated"},
    {"name": "region_id_unique", "severity": "error", "condition": "_rows_for_region = 1",
     "threshold_pct": 0, "reason": "region_id appears more than once in the file"},
]


def _require_columns(df, columns, what):
    missing = [c for c in columns if c not in df.columns]
    if missing:
        raise ValueError(f"{what} needs {', '.join(missing)}")


def newest_gbfs_snapshot(bronze_gbfs, source_id):
    """The newest bronze_gbfs row of one GBFS source: a DataFrame of at most one row, empty when there is none.

    Newest = the latest feed_last_updated (the feed's own clock), then the latest _ingest_ts, then the larger
    _source_file. The feed's clock goes first because the files of one bronze load share one _ingest_ts (seen
    in dev in T037: two system_regions files, same _ingest_ts). A row with no feed_last_updated sorts last.
    The tie-breaks make the pick the same on every run.
    """
    _require_columns(bronze_gbfs, _GBFS_SNAPSHOT_COLUMNS, "newest_gbfs_snapshot")
    return (
        bronze_gbfs.filter(F.col("source_id") == F.lit(source_id))
        .orderBy(F.col("feed_last_updated").desc_nulls_last(), F.col("_ingest_ts").desc(), F.col("_source_file").desc())
        .limit(1)
    )


def explode_gbfs_regions(snapshot):
    """bronze_gbfs system_regions rows -> one row per entry of data.regions[].

    Returns region_id, region_name, feed_last_updated_utc (the envelope's last_updated, Unix seconds, as a
    timestamp), then _source_file. Values are kept as the feed wrote them: no trim, no filter, no de-duplication,
    so check_region_snapshot sees a bad or repeated region instead of it being hidden. A payload that is not JSON
    or has no data.regions gives no rows.
    """
    _require_columns(snapshot, ("payload", "feed_last_updated", "_source_file"), "explode_gbfs_regions")
    parsed = F.from_json(F.col("payload"), GBFS_REGIONS_SCHEMA)
    return (
        snapshot.select(
            F.explode(parsed["data"]["regions"]).alias("_region"),
            F.timestamp_seconds(F.col("feed_last_updated")).alias("feed_last_updated_utc"),
            "_source_file",
        )
        .select(
            F.col("_region.region_id").alias("region_id"),
            F.col("_region.name").alias("region_name"),
            "feed_last_updated_utc",
            "_source_file",
        )
    )


def check_region_snapshot(regions):
    """Run REGION_RULES over one snapshot's regions (explode_gbfs_regions' columns); return apply_rules' results.

    region_id_unique counts the rows of each region_id over the whole snapshot. Pass the results to
    raise_if_failed before region is written.
    """
    _require_columns(regions, REGION_COLUMNS, "check_region_snapshot")
    counted = regions.withColumn("_rows_for_region", F.count(F.lit(1)).over(Window.partitionBy("region_id")))
    _good, _bad, results = apply_rules(counted, REGION_RULES, table="region")
    return results

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

# Station SCD Type 2 (T038): docs/data-contracts.md §3 (station_scd2), ADR-010, ADR-011, ADR-028. A pure function,
# no storage, so CI tests it on a local Spark. nb_silver_station_scd2 (T039) applies the actions with one MERGE.

STATION_ATTRIBUTES = ("short_name", "station_name", "region_id", "capacity", "latitude", "longitude")
STATION_SNAPSHOT_COLUMNS = ("station_id", *STATION_ATTRIBUTES, "_source_file")
STATION_SCD2_COLUMNS = (
    "station_version_key", "station_id", *STATION_ATTRIBUTES, "attr_hash",
    "valid_from_utc", "valid_to_utc", "is_current", "_source_file",
)
SCD2_ACTIONS = ("insert_new", "close", "insert_version", "close_missing")
SCD2_ACTION_COLUMNS = ("action", *STATION_SCD2_COLUMNS)

# The fixed ends of a validity window as Unix seconds, so they mean the same instant in any session time zone.
SCD2_FIRST_VALID_FROM_SECONDS = -2208988800  # 1900-01-01 00:00:00 UTC, a station's first version (ADR-028)
SCD2_OPEN_VALID_TO_SECONDS = 253402214400  # 9999-12-31 00:00:00 UTC, a version still open
COORDINATE_DECIMALS = 6
# Unit separator between hashed values: a station name cannot hold it, so ("a|b", "c") and ("a", "b|c") differ.
ATTR_HASH_SEPARATOR = "\u001f"

_STATION_TYPES = {
    "station_version_key": "long", "station_id": "string", "short_name": "string", "station_name": "string",
    "region_id": "string", "capacity": "int", "latitude": "double", "longitude": "double", "attr_hash": "string",
    "valid_from_utc": "timestamp", "valid_to_utc": "timestamp", "is_current": "boolean", "_source_file": "string",
}


def scd2_first_valid_from():
    """Column: 1900-01-01 00:00:00 UTC, where a station's first version opens (ADR-028)."""
    return F.timestamp_seconds(F.lit(SCD2_FIRST_VALID_FROM_SECONDS))


def scd2_open_valid_to():
    """Column: 9999-12-31 00:00:00 UTC, the valid_to_utc of a version that is still current."""
    return F.timestamp_seconds(F.lit(SCD2_OPEN_VALID_TO_SECONDS))


def station_attr_hash():
    """Column: sha2-256 over the six tracked attributes of ADR-011 in contract order, nulls as empty strings,
    joined with ATTR_HASH_SEPARATOR. Coordinates must already be rounded to COORDINATE_DECIMALS."""
    parts = [F.coalesce(F.col(c).cast("string"), F.lit("")) for c in STATION_ATTRIBUTES]
    return F.sha2(F.concat_ws(ATTR_HASH_SEPARATOR, *parts), 256)


def station_version_key(valid_from):
    """Column: xxhash64(station_id, valid_from_utc) (ADR-010). The same inputs give the same key on every run."""
    return F.xxhash64(F.col("station_id"), valid_from)


def _scd2_snapshot_seconds(snapshot_ts):
    if isinstance(snapshot_ts, bool) or not isinstance(snapshot_ts, (int, datetime)):
        raise TypeError(f"snapshot_ts must be Unix seconds (int) or a datetime with a time zone, got {_preview(snapshot_ts)}")
    if isinstance(snapshot_ts, datetime):
        if snapshot_ts.tzinfo is None or snapshot_ts.utcoffset() is None:
            raise ValueError("snapshot_ts has no time zone; pass UTC explicitly (a naive datetime depends on the machine)")
        seconds = snapshot_ts.timestamp()
    else:
        seconds = snapshot_ts
    if not SCD2_FIRST_VALID_FROM_SECONDS < seconds < SCD2_OPEN_VALID_TO_SECONDS:
        raise ValueError(f"snapshot_ts {_preview(snapshot_ts)} is outside 1900-01-01 .. 9999-12-31")
    return seconds


def _typed(df, columns):
    return df.select(*[F.col(c).cast(_STATION_TYPES[c]).alias(c) for c in columns])


def scd2_changes(current_df, snapshot_df, snapshot_ts):
    """The SCD Type 2 actions that one station_information snapshot makes on station_scd2 (ADR-010, ADR-011, ADR-028).

    current_df is station_scd2 as it stands, every version (is_current picks the open ones; the closed ones tell a
    returning station from a new one). snapshot_df has one row per station: station_id, the six tracked attributes
    and _source_file. snapshot_ts is the snapshot's last_updated, as Unix seconds or a datetime with a time zone.

    Returns SCD2_ACTION_COLUMNS, one row per action:
    - insert_new: a station_id with no version at all; opens at 1900-01-01 00:00:00 (ADR-028).
    - close: the current version of a station whose attr_hash changed; valid_to_utc = snapshot_ts.
    - insert_version: the new version of a changed station, or of a station that comes back after being closed as
      missing; opens at snapshot_ts.
    - close_missing: the current version of a station absent from the snapshot; valid_to_utc = snapshot_ts.
    A station in the snapshot with an unchanged hash gives no row, so re-applying a snapshot gives no rows.
    Inserted rows carry the new key, hash and _source_file; close rows keep the version's own key, values and
    _source_file. _updated_ts is left to the MERGE. Coordinates are rounded to 6 decimals before hashing.

    Raises ValueError for a snapshot with no stations, a blank or repeated station_id, or a snapshot older than a
    version boundary already in current_df (snapshots are applied oldest first).
    """
    seconds = _scd2_snapshot_seconds(snapshot_ts)
    _require_columns(current_df, STATION_SCD2_COLUMNS, "scd2_changes current_df")
    _require_columns(snapshot_df, STATION_SNAPSHOT_COLUMNS, "scd2_changes snapshot_df")
    snap_ts = F.timestamp_seconds(F.lit(seconds))

    snapshot = (
        _typed(snapshot_df, STATION_SNAPSHOT_COLUMNS)
        .withColumn("latitude", F.round("latitude", COORDINATE_DECIMALS))
        .withColumn("longitude", F.round("longitude", COORDINATE_DECIMALS))
        .withColumn("attr_hash", station_attr_hash())
    )
    stats = snapshot.agg(
        F.count(F.lit(1)).alias("rows"),
        F.countDistinct("station_id").alias("ids"),
        F.sum(F.when(F.coalesce(F.trim("station_id"), F.lit("")) == "", 1).otherwise(0)).alias("blank"),
    ).first()
    if stats["rows"] == 0:
        raise ValueError("snapshot has no stations; refusing to close every current station")
    if stats["blank"]:
        raise ValueError(f"snapshot has {stats['blank']} station(s) with a missing or blank station_id")
    if stats["ids"] != stats["rows"]:
        raise ValueError(f"snapshot repeats a station_id ({stats['rows']} rows, {stats['ids']} station ids)")

    history = _typed(current_df, STATION_SCD2_COLUMNS)
    later = history.filter(
        (F.col("valid_from_utc") > snap_ts) | ((F.col("valid_to_utc") < scd2_open_valid_to()) & (F.col("valid_to_utc") > snap_ts))
    ).limit(1).count()
    if later:
        raise ValueError("station_scd2 already holds a version boundary after snapshot_ts; apply snapshots oldest first")

    current = history.filter(F.col("is_current"))
    seen = history.select("station_id").distinct()
    s, c = snapshot.alias("s"), current.alias("c")
    changed = s.join(c, F.col("s.station_id") == F.col("c.station_id"), "inner").filter(
        ~F.col("s.attr_hash").eqNullSafe(F.col("c.attr_hash"))
    )
    returning = snapshot.join(current, "station_id", "left_anti").join(seen, "station_id", "left_semi")
    new = snapshot.join(seen, "station_id", "left_anti")
    missing = current.join(snapshot.select("station_id"), "station_id", "left_anti")

    def opened(df, action, valid_from):
        return df.select(
            F.lit(action).alias("action"),
            station_version_key(valid_from).alias("station_version_key"),
            "station_id", *STATION_ATTRIBUTES, "attr_hash",
            valid_from.alias("valid_from_utc"),
            scd2_open_valid_to().alias("valid_to_utc"),
            F.lit(True).alias("is_current"),
            "_source_file",
        )

    def closed(df, action):
        return df.select(
            F.lit(action).alias("action"),
            "station_version_key", "station_id", *STATION_ATTRIBUTES, "attr_hash", "valid_from_utc",
            snap_ts.alias("valid_to_utc"),
            F.lit(False).alias("is_current"),
            "_source_file",
        )

    actions = (
        opened(new, "insert_new", scd2_first_valid_from())
        .unionByName(closed(changed.select("c.*"), "close"))
        .unionByName(opened(changed.select("s.*").unionByName(returning), "insert_version", snap_ts))
        .unionByName(closed(missing, "close_missing"))
    )
    return actions.select(
        F.col("action").cast("string").alias("action"),
        *[F.col(c).cast(_STATION_TYPES[c]).alias(c) for c in STATION_SCD2_COLUMNS],
    )

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

# GBFS station_information into station_scd2 (T039): docs/sources.md §3, docs/data-contracts.md §3. Pure
# functions, no storage, so CI tests them on a local Spark. nb_silver_station_scd2 reads bronze, calls these and
# scd2_changes, and applies the actions with one MERGE per snapshot.

GBFS_STATIONS_SOURCE_ID = "gbfs_station_information"

# Explicit schema (docs/conventions.md §4): fields Lyft adds are ignored. Ids are read as text whatever their JSON
# type; capacity as a long first, so a value too large for an int fails the cast check instead of wrapping.
GBFS_STATIONS_SCHEMA = (
    "data struct<stations: array<struct<station_id: string, short_name: string, name: string, region_id: string, "
    "capacity: long, lat: double, lon: double>>>"
)

# Checked on the whole snapshot before scd2_changes: one bad station rejects the file and station_scd2 keeps what
# it had (a version opened from a broken row would live for ever; there is no station quarantine, card T039).
STATION_SNAPSHOT_RULES = [
    {"name": "station_id_present", "severity": "error",
     "condition": "station_id IS NOT NULL AND trim(station_id) <> ''",
     "threshold_pct": 0, "reason": "station_id missing or blank in data.stations[]"},
    {"name": "station_id_unique", "severity": "error", "condition": "_rows_for_station = 1",
     "threshold_pct": 0, "reason": "station_id appears more than once in the file"},
    {"name": "station_name_present", "severity": "error",
     "condition": "station_name IS NOT NULL AND trim(station_name) <> ''",
     "threshold_pct": 0, "reason": "name missing or blank"},
    {"name": "coordinates_valid", "severity": "error",
     "condition": "latitude BETWEEN -90 AND 90 AND longitude BETWEEN -180 AND 180",
     "threshold_pct": 0, "reason": "lat or lon missing or out of range"},
    {"name": "capacity_valid", "severity": "error",
     "condition": "_capacity_raw IS NULL OR (_capacity_raw BETWEEN 0 AND 2147483647)",
     "threshold_pct": 0, "reason": "capacity negative or too large"},
]

# The checks of the contract on the table after each MERGE (docs/data-contracts.md §3, station_scd2): all error.
# A station closed as missing has no current version (ADR-011), so the first check is "at most one".
STATION_SCD2_CHECKS = ("at_most_one_current_per_station", "no_overlapping_windows", "valid_from_before_valid_to")


def gbfs_snapshots_after(bronze_gbfs, source_id, after_seconds=None):
    """The bronze_gbfs files of one GBFS source not yet applied, one per feed last_updated, oldest first.

    Returns a list of Row(feed_last_updated, payload, _source_file). A file is not yet applied when its
    feed_last_updated is later than after_seconds (None = everything). Two files with the same last_updated hold
    the same feed version: the one ingested last is kept (then the larger _source_file), so the pick is the same
    on every run. ValueError when a file of the source has no feed_last_updated (its order would be unknown).
    """
    _require_columns(bronze_gbfs, _GBFS_SNAPSHOT_COLUMNS, "gbfs_snapshots_after")
    rows = bronze_gbfs.filter(F.col("source_id") == F.lit(source_id))
    undated = rows.filter(F.col("feed_last_updated").isNull()).select("_source_file").limit(3).collect()
    if undated:
        names = ", ".join(r["_source_file"] for r in undated)
        raise ValueError(f"{source_id} file(s) without feed_last_updated cannot be ordered: {names}")
    if after_seconds is not None:
        if isinstance(after_seconds, bool) or not isinstance(after_seconds, int):
            raise TypeError(f"after_seconds must be Unix seconds (int) or None, got {_preview(after_seconds)}")
        rows = rows.filter(F.col("feed_last_updated") > F.lit(after_seconds))
    newest_per_version = Window.partitionBy("feed_last_updated").orderBy(
        F.col("_ingest_ts").desc(), F.col("_source_file").desc())
    return (
        rows.withColumn("_pick", F.row_number().over(newest_per_version))
        .filter("_pick = 1")
        .select("feed_last_updated", "payload", "_source_file")
        .orderBy("feed_last_updated")
        .collect()
    )


def explode_gbfs_stations(snapshot):
    """bronze_gbfs station_information rows -> one row per entry of data.stations[].

    Returns station_id, short_name, station_name, region_id, capacity (int), latitude, longitude (as the feed
    wrote them; scd2_changes rounds), _capacity_raw (the long read, for the capacity check), _source_file. No
    trim, filter or de-duplication, so check_station_snapshot sees a bad or repeated station. A payload that is not
    JSON or has no data.stations gives no rows.
    """
    _require_columns(snapshot, ("payload", "_source_file"), "explode_gbfs_stations")
    parsed = F.from_json(F.col("payload"), GBFS_STATIONS_SCHEMA)
    s = F.col("_station")
    return snapshot.select(F.explode(parsed["data"]["stations"]).alias("_station"), "_source_file").select(
        s["station_id"].alias("station_id"),
        s["short_name"].alias("short_name"),
        s["name"].alias("station_name"),
        s["region_id"].alias("region_id"),
        F.when(s["capacity"].between(0, 2147483647), s["capacity"].cast("int")).alias("capacity"),
        s["lat"].alias("latitude"),
        s["lon"].alias("longitude"),
        s["capacity"].alias("_capacity_raw"),
        "_source_file",
    )


def check_station_snapshot(stations):
    """Run STATION_SNAPSHOT_RULES over one snapshot's stations (explode_gbfs_stations' columns); return the results.

    Pass them to raise_if_failed before scd2_changes.
    """
    _require_columns(stations, ("station_id", "station_name", "latitude", "longitude", "_capacity_raw"),
                     "check_station_snapshot")
    counted = stations.withColumn("_rows_for_station", F.count(F.lit(1)).over(Window.partitionBy("station_id")))
    _good, _bad, results = apply_rules(counted, STATION_SNAPSHOT_RULES, table="station_scd2")
    return results


def scd2_applied_through(history):
    """Unix seconds of the latest version boundary in station_scd2 (a later valid_from or a closing valid_to),
    or None when the table holds only first versions or nothing. Snapshots up to it are already applied; a later
    snapshot that changed nothing left no boundary, so it is read again and gives no actions."""
    _require_columns(history, ("valid_from_utc", "valid_to_utc"), "scd2_applied_through")
    first, open_end = scd2_first_valid_from(), scd2_open_valid_to()
    boundary = history.select(
        F.greatest(
            F.max(F.when(F.col("valid_from_utc") > first, F.unix_seconds("valid_from_utc"))),
            F.max(F.when(F.col("valid_to_utc") < open_end, F.unix_seconds("valid_to_utc"))),
        ).alias("through")
    ).first()["through"]
    return None if boundary is None else int(boundary)


def station_scd2_check_counts(history):
    """{check: failing count} for STATION_SCD2_CHECKS over station_scd2: station ids with more than one current
    version, versions that overlap the next version of their station, and windows that do not run forward."""
    _require_columns(history, ("station_id", "valid_from_utc", "valid_to_utc", "is_current"), "station_scd2_check_counts")
    by_station = Window.partitionBy("station_id").orderBy("valid_from_utc", "valid_to_utc")
    per_station = history.groupBy("station_id").agg(F.sum(F.col("is_current").cast("int")).alias("current"))
    windows = history.withColumn("_next_from", F.lead("valid_from_utc").over(by_station))
    return {
        "at_most_one_current_per_station": per_station.filter("current > 1").count(),
        "no_overlapping_windows": windows.filter("_next_from IS NOT NULL AND _next_from < valid_to_utc").count(),
        "valid_from_before_valid_to": history.filter("NOT (valid_from_utc < valid_to_utc)").count(),
    }


def station_scd2_results(history):
    """STATION_SCD2_CHECKS as apply_rules-style result dicts (error, 0%) for exit_payload and raise_if_failed."""
    counts = station_scd2_check_counts(history)
    rows = history.count()
    return [
        {"table": "station_scd2", "rule": name, "severity": "error", "rows_checked": rows,
         "rows_failed": counts[name], "threshold_pct": 0, "passed": counts[name] == 0}
        for name in STATION_SCD2_CHECKS
    ]

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

# Trips silver (T041, T042): docs/data-contracts.md §3 (trips), ADR-009 (UTC stored, New York local computed in
# Spark), docs/sources.md §4. Pure functions, no storage, so CI tests them on a local Spark.

TRIP_SOURCE_COLUMNS = (
    "ride_id", "rideable_type", "started_at", "ended_at", "start_station_name", "start_station_id",
    "end_station_name", "end_station_id", "start_lat", "start_lng", "end_lat", "end_lng", "member_casual",
)
SILVER_TRIP_COLUMNS = (
    "ride_id", "rideable_type", "member_type", "started_at_local", "ended_at_local", "started_at_utc",
    "ended_at_utc", "start_hour_utc", "trip_date_local", "start_hour_local", "duration_sec",
    "start_station_short_name", "end_station_short_name", "start_station_name", "end_station_name",
    "start_lat", "start_lng", "end_lat", "end_lng", "is_round_trip", "has_end_station", "trip_month", "_source_file",
)
TRIP_TIME_ZONE = "America/New_York"
# T015 saw "yyyy-MM-dd HH:mm:ss.SSS"; the fraction is optional so a whole-second value still parses.
TRIP_TIMESTAMP_FORMAT = "yyyy-MM-dd HH:mm:ss[.SSS]"
KNOWN_RIDEABLE_TYPES = ("classic_bike", "electric_bike")
TRIP_MIN_SECONDS, TRIP_MAX_SECONDS = 60, 86400


def trip_rules(max_reject_pct):
    """The contract's rules for trips, in order (the first error rule a row fails names it in quarantine).

    ride_id must be there on every row (0%); the row rules allow max_reject_pct (vl_citibike dq_max_reject_pct)
    before the run fails; the three warn rules only count.
    """
    pct = float(max_reject_pct)
    return [
        {"name": "ride_id_present", "severity": "error", "condition": "ride_id IS NOT NULL",
         "threshold_pct": 0, "reason": "ride_id missing or blank"},
        {"name": "started_at_parseable", "severity": "error", "condition": "started_at_local IS NOT NULL",
         "threshold_pct": pct, "reason": "started_at missing or not yyyy-MM-dd HH:mm:ss[.SSS]"},
        {"name": "ended_at_parseable", "severity": "error", "condition": "ended_at_local IS NOT NULL",
         "threshold_pct": pct, "reason": "ended_at missing or not yyyy-MM-dd HH:mm:ss[.SSS]"},
        {"name": "end_not_before_start", "severity": "error", "condition": "ended_at_utc >= started_at_utc",
         "threshold_pct": pct, "reason": "ended_at is before started_at"},
        {"name": "duration_in_range", "severity": "error",
         "condition": f"duration_sec BETWEEN {TRIP_MIN_SECONDS} AND {TRIP_MAX_SECONDS}",
         "threshold_pct": pct, "reason": f"duration outside {TRIP_MIN_SECONDS} to {TRIP_MAX_SECONDS} seconds"},
        {"name": "member_type_known", "severity": "error", "condition": "member_type IN ('member', 'casual')",
         "threshold_pct": pct, "reason": "member_casual is not member or casual"},
        {"name": "rideable_type_known", "severity": "warn",
         "condition": "rideable_type IN (" + ", ".join(f"'{t}'" for t in KNOWN_RIDEABLE_TYPES) + ")",
         "threshold_pct": 100, "reason": "rideable_type not in the known list"},
        {"name": "start_station_present", "severity": "warn", "condition": "start_station_short_name IS NOT NULL",
         "threshold_pct": 100, "reason": "start station empty"},
        # T080: two different stations at exactly the same point means coordinates that stand for a place, not a
        # position (rounded, or copied from another station), so any distance worked out from them is wrong.
        # A ride counts only when all four coordinates and both names are there; anything missing passes.
        {"name": "same_point_same_station", "severity": "warn",
         "condition": "coalesce(NOT (start_lat = end_lat AND start_lng = end_lng"
                      " AND start_station_name <> end_station_name), true)",
         "threshold_pct": 100, "reason": "start and end coordinates identical but station names differ"},
    ]


def _blank_to_null(name):
    return F.when(F.trim(F.col(name)) != "", F.trim(F.col(name)))


def dedupe_trips(bronze_trips):
    """One row per ride_id: a repeated ride_id keeps the row from the lexically last _source_file (then the larger
    raw values, so the pick is the same on every run). Rows with no ride_id are all kept, for the rules to reject.
    Returns (deduped_df, dropped_rows_df)."""
    _require_columns(bronze_trips, (*TRIP_SOURCE_COLUMNS, "trip_month", "_source_file"), "dedupe_trips")
    order = [F.col("_source_file").desc(), *[F.col(c).desc_nulls_last() for c in TRIP_SOURCE_COLUMNS[1:]]]
    keyed = bronze_trips.withColumn("_ride_key", _blank_to_null("ride_id"))
    ranked = keyed.withColumn(
        "_copy", F.when(F.col("_ride_key").isNull(), F.lit(1)).otherwise(
            F.row_number().over(Window.partitionBy("_ride_key").orderBy(*order))))
    kept = ranked.filter("_copy = 1").drop("_copy", "_ride_key")
    dropped = ranked.filter("_copy > 1").drop("_copy", "_ride_key")
    return kept, dropped


def shape_trips(bronze_trips):
    """bronze_trips rows (13 text columns + trip_month + lineage) -> the bronze columns plus every contract column.

    Times are New York local in the CSV: parsed with TRIP_TIMESTAMP_FORMAT (unparseable = null), then
    to_utc_timestamp(..., 'America/New_York'); duration_sec from the UTC instants, so a ride across a clock change
    is timed correctly. Blank text becomes null; coordinates that are not numbers become null. The raw columns are
    kept (prefixed _raw_ where a contract column takes the name) so a rejected row is quarantined as it arrived.
    """
    _require_columns(bronze_trips, (*TRIP_SOURCE_COLUMNS, "trip_month", "_source_file"), "shape_trips")
    raw_renamed = {c: f"_raw_{c}" for c in ("ride_id", "rideable_type", "start_station_name", "end_station_name",
                                            "start_lat", "start_lng", "end_lat", "end_lng")}
    df = bronze_trips.withColumnsRenamed(raw_renamed)
    started_local = F.try_to_timestamp(F.trim(F.col("started_at")), F.lit(TRIP_TIMESTAMP_FORMAT))
    ended_local = F.try_to_timestamp(F.trim(F.col("ended_at")), F.lit(TRIP_TIMESTAMP_FORMAT))
    df = df.withColumns({
        "ride_id": _blank_to_null("_raw_ride_id"),
        "rideable_type": F.lower(_blank_to_null("_raw_rideable_type")),
        "member_type": F.lower(_blank_to_null("member_casual")),
        "started_at_local": started_local,
        "ended_at_local": ended_local,
        "start_station_short_name": _blank_to_null("start_station_id"),
        "end_station_short_name": _blank_to_null("end_station_id"),
        "start_station_name": _blank_to_null("_raw_start_station_name"),
        "end_station_name": _blank_to_null("_raw_end_station_name"),
        **{c: F.expr(f"try_cast(trim(_raw_{c}) AS DOUBLE)") for c in ("start_lat", "start_lng", "end_lat", "end_lng")},
    })
    df = df.withColumns({
        "started_at_utc": F.to_utc_timestamp("started_at_local", TRIP_TIME_ZONE),
        "ended_at_utc": F.to_utc_timestamp("ended_at_local", TRIP_TIME_ZONE),
    })
    return df.withColumns({
        "start_hour_utc": F.date_trunc("hour", "started_at_utc"),
        "trip_date_local": F.to_date("started_at_local"),
        "start_hour_local": F.hour("started_at_local"),
        "duration_sec": (F.unix_seconds("ended_at_utc") - F.unix_seconds("started_at_utc")).cast("int"),
        "is_round_trip": F.coalesce(F.col("start_station_short_name") == F.col("end_station_short_name"), F.lit(False)),
        "has_end_station": F.col("end_station_short_name").isNotNull(),
    })


def trip_contract_frame(shaped):
    """The good rows of shape_trips in contract order and types (no _updated_ts; the writer stamps it)."""
    return shaped.select(*SILVER_TRIP_COLUMNS)


def trip_quarantine_frame(bad):
    """The bad rows of apply_rules as they arrived from bronze: the 13 source columns, trip_month, the bronze
    lineage and dq_rule / dq_reason (quarantine_frame then makes them strings and adds this run's id)."""
    back = {f"_raw_{c}": c for c in ("ride_id", "rideable_type", "start_station_name", "end_station_name",
                                     "start_lat", "start_lng", "end_lat", "end_lng")}
    lineage = [c for c in ("_source_file", "_ingest_ts", "_run_id") if c in bad.columns]
    return bad.select(*[F.col(k).alias(v) for k, v in back.items()], *[c for c in TRIP_SOURCE_COLUMNS if c not in back.values()],
                      "trip_month", *lineage, "dq_rule", "dq_reason").select(
        *TRIP_SOURCE_COLUMNS, "trip_month", *lineage, "dq_rule", "dq_reason")

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

# Rebinding a deployed pipeline to its own stage's warehouse (ADR-034, T078).
ZERO_WORKSPACE_ID = "00000000-0000-0000-0000-000000000000"


def rebind_warehouse_endpoints(pipeline_content, workspace_id, endpoints):
    """Point every warehouse activity of one pipeline definition at its own stage's SQL endpoint (ADR-034).

    pipeline_content: the parsed pipeline-content.json; it is changed in place.
    workspace_id: the workspace the pipeline lives in. endpoints: {warehouse id: SQL connection string} for that
    workspace, as the Fabric REST API lists them.
    A deployment rebinds an activity's workspaceId and artifactId to the target stage but keeps the source stage's
    endpoint. Every DataWarehouse activity whose workspaceId is this workspace (or the all-zero Git placeholder)
    gets the endpoint of the warehouse it names; activities on other workspaces are left alone, at any depth
    (inside ForEach or If too). Returns how many activities changed; 0 means the definition was already right.
    ValueError when an argument has the wrong type, or when an activity names a warehouse missing from endpoints.
    """
    if not isinstance(pipeline_content, dict):
        raise ValueError(f"pipeline_content must be a dict, got {_preview(pipeline_content)}")
    if not isinstance(workspace_id, str) or not workspace_id:
        raise ValueError(f"workspace_id must be a non-empty string, got {_preview(workspace_id)}")
    if not isinstance(endpoints, dict):
        raise ValueError(f"endpoints must be a dict, got {_preview(endpoints)}")
    own = {workspace_id.lower(), ZERO_WORKSPACE_ID}
    known = {str(k).lower(): v for k, v in endpoints.items()}
    changed = 0

    def visit(node):
        nonlocal changed
        if isinstance(node, list):
            for value in node:
                visit(value)
            return
        if not isinstance(node, dict):
            return
        service = node.get("linkedService")
        if isinstance(service, dict):
            props = service.get("properties") or {}
            target = props.get("typeProperties") or {}
            if props.get("type") == "DataWarehouse" and str(target.get("workspaceId", "")).lower() in own:
                warehouse = str(target.get("artifactId", "")).lower()
                if warehouse not in known:
                    raise ValueError(
                        f"activity {node.get('name')!r} names warehouse {_preview(target.get('artifactId'))}, "
                        "which is not in this workspace"
                    )
                if target.get("endpoint") != known[warehouse]:
                    target["endpoint"] = known[warehouse]
                    changed += 1
        for value in node.values():
            visit(value)

    visit(pipeline_content)
    return changed

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

# Refreshing a lakehouse's SQL analytics endpoint before the warehouse reads it (ADR-036, T090).
# Microsoft Learn, "Items - Refresh Sql Endpoint Metadata" (REST, read Dec 5, 2026): POST
# workspaces/{workspaceId}/sqlEndpoints/{sqlEndpointId}/refreshMetadata, Contributor or higher, long-running
# (202 + Location); each table comes back Success, NotRun (nothing new since the last sync) or Failure.
# The endpoint is found by the lakehouse's name at run time, so no id is written to Git (ADR-032).
FABRIC_API_BASE = "https://api.fabric.microsoft.com/v1"
SQL_ENDPOINT_SYNC_OK = ("Success", "NotRun")


def find_sql_endpoint_id(lakehouses, lakehouse):
    """The SQL analytics endpoint id of the lakehouse named `lakehouse` in a Lakehouses - List result.

    lakehouses: the "value" rows of GET workspaces/{id}/lakehouses. The name match is exact (the workspace
    collation is case-sensitive). ValueError when the lakehouse is missing or its endpoint is not provisioned.
    """
    if not isinstance(lakehouses, list):
        raise ValueError(f"lakehouses must be a list, got {_preview(lakehouses)}")
    if not isinstance(lakehouse, str) or not lakehouse:
        raise ValueError(f"lakehouse must be a non-empty string, got {_preview(lakehouse)}")
    for row in lakehouses:
        if isinstance(row, dict) and row.get("displayName") == lakehouse:
            endpoint = (row.get("properties") or {}).get("sqlEndpointProperties") or {}
            if endpoint.get("provisioningStatus") != "Success" or not endpoint.get("id"):
                raise ValueError(
                    f"{lakehouse} has no ready SQL analytics endpoint "
                    f"(provisioningStatus {_preview(endpoint.get('provisioningStatus'))})"
                )
            return endpoint["id"]
    raise ValueError(f"lakehouse {lakehouse!r} is not in this workspace")


def sql_endpoint_sync_result(response, table):
    """One table's status from a Refresh Sql Endpoint Metadata response, as a short text.

    response: the parsed JSON, {"value": [...]} (the bare list of the preview API is accepted too).
    table: the lakehouse table, e.g. "weather_hourly"; a schema prefix in the response ("dbo.") is ignored.
    Success and NotRun pass. RuntimeError when the table is missing from the response or its status is
    anything else, with the error the API gave, so the notebook fails before gold reads an endpoint that lags.
    """
    rows = response.get("value") if isinstance(response, dict) else response
    if not isinstance(rows, list):
        raise RuntimeError(f"refresh response has no table list: {_preview(response)}")
    if not isinstance(table, str) or not table:
        raise ValueError(f"table must be a non-empty string, got {_preview(table)}")
    for row in rows:
        if not isinstance(row, dict):
            continue
        name = str(row.get("tableName", "")).replace("[", "").replace("]", "")
        if name == table or name.endswith("." + table):
            status = row.get("status")
            if status in SQL_ENDPOINT_SYNC_OK:
                synced = row.get("lastSuccessfulSyncDateTime") or "never"
                return f"{table} {status}, last sync {synced}"
            raise RuntimeError(
                f"SQL analytics endpoint refresh of {table} ended {_preview(status)}: {_preview(row.get('error'), 300)}"
            )
    names = [r.get("tableName") for r in rows if isinstance(r, dict)]
    raise RuntimeError(f"SQL analytics endpoint refresh did not list {table}; it listed {_preview(names, 300)}")


def fabric_request(method, path, body=None, wait_seconds=300):
    """Call the Fabric REST API as the notebook's user; follow a long-running operation; return its JSON."""
    import time

    import notebookutils  # Fabric only
    import requests

    headers = {"Authorization": f"Bearer {notebookutils.credentials.getToken('pbi')}"}
    response = requests.request(method, f"{FABRIC_API_BASE}/{path}", headers=headers, json=body, timeout=60)
    if response.status_code == 202:
        location = response.headers["Location"]
        waited = 0
        while waited < wait_seconds:
            pause = int(response.headers.get("Retry-After", 5))
            time.sleep(pause)
            waited += pause
            state = requests.get(location, headers=headers, timeout=60)
            status = state.json().get("status")
            if status == "Succeeded":
                result = requests.get(f"{location}/result", headers=headers, timeout=60)
                return result.json() if result.status_code == 200 and result.content else {}
            if status in ("Failed", "Cancelled"):
                raise RuntimeError(f"{method} {path} ended {status}: {state.text[:300]}")
        raise TimeoutError(f"{method} {path} still running after {wait_seconds} s")
    if response.status_code >= 400:
        raise RuntimeError(f"{method} {path} returned {response.status_code}: {response.text[:300]}")
    return response.json() if response.content else {}


def refresh_sql_endpoint(lakehouse, table, attempts=3, pause_seconds=20):
    """Refresh the SQL analytics endpoint of `lakehouse` in this workspace and check `table` synced.

    Run it after the last write to the lakehouse in a run, before a warehouse procedure reads the table by its
    three-part name. Microsoft documents intermittent failures when writes hold the table, so a failed attempt
    is tried again `attempts` times in all, `pause_seconds` apart. Returns sql_endpoint_sync_result's text.
    """
    import time

    import notebookutils  # Fabric only

    workspace = notebookutils.runtime.context["currentWorkspaceId"]
    endpoint = find_sql_endpoint_id(fabric_request("GET", f"workspaces/{workspace}/lakehouses").get("value", []), lakehouse)
    last_error = None
    for attempt in range(1, attempts + 1):
        try:
            response = fabric_request("POST", f"workspaces/{workspace}/sqlEndpoints/{endpoint}/refreshMetadata", {})
            return sql_endpoint_sync_result(response, table)
        except (RuntimeError, TimeoutError) as error:
            last_error = error
            if attempt < attempts:
                time.sleep(pause_seconds)
    raise RuntimeError(f"SQL analytics endpoint of {lakehouse} not refreshed after {attempts} attempts: {last_error}")

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

# Calling a JSON API with retries (T027; docs/sources.md §2). The session is passed in, so the function never
# opens a connection of its own and CI can test it with a fake session (tests/test_http.py, T028).
HTTP_RETRY_STATUS_MIN = 500  # any 5xx is retried, plus 429
HTTP_RETRY_AFTER_MAX_SECONDS = 60


class HttpRetryExhausted(RuntimeError):
    """Every attempt failed with a retryable error (429, 5xx, connection error or timeout)."""


def _retryable_errors():
    """Exceptions worth another attempt: the built-in connection and timeout errors, and requests' own."""
    errors = [ConnectionError, TimeoutError]
    try:
        import requests

        errors += [requests.ConnectionError, requests.Timeout]
    except ImportError:  # CI has no requests; the fake session raises the built-in errors
        pass
    return tuple(errors)


def _is_retryable_status(status):
    return status == 429 or HTTP_RETRY_STATUS_MIN <= status <= 599


def backoff_seconds(attempt, backoff_base=2, jitter=0.0, retry_after=None):
    """Seconds to wait after failed attempt `attempt` (1-based): backoff_base ** attempt plus jitter.

    With the defaults that is 2, 4, 8 and 16 s before attempts 2 to 5 (docs/sources.md §2). jitter is a value
    in [0, 1) seconds added on top, so parallel callers do not retry in step. A Retry-After header of a 429,
    in whole seconds, wins when it asks for longer, capped at HTTP_RETRY_AFTER_MAX_SECONDS.
    """
    if isinstance(attempt, bool) or not isinstance(attempt, int) or attempt < 1:
        raise ValueError(f"attempt must be an int >= 1, got {_preview(attempt)}")
    if not isinstance(jitter, (int, float)) or not 0 <= jitter < 1:
        raise ValueError(f"jitter must be in [0, 1), got {_preview(jitter)}")
    wait = backoff_base ** attempt + jitter
    if retry_after is not None:
        try:
            asked = float(retry_after)
        except (TypeError, ValueError):
            asked = None  # an HTTP date or junk: keep the backoff
        if asked is not None and asked > wait:
            wait = min(asked, HTTP_RETRY_AFTER_MAX_SECONDS)
    return wait


def http_get_json(session, url, params=None, timeout=30, max_attempts=5, backoff_base=2, sleep=None, jitter=None):
    """GET `url` with `params` through `session` and return (data, attempts, text).

    data: the parsed JSON; attempts: how many calls it took (1 = first time); text: the response body as
    received, which the caller lands unchanged. Retries only on 429, 5xx, a connection error or a timeout,
    waiting backoff_seconds() between attempts; any other HTTP error (a 404, a 400) raises at once with
    requests' HTTPError (or RuntimeError for a session without raise_for_status), and a body that is not
    JSON raises ValueError, because asking again would get the same answer. HttpRetryExhausted when
    max_attempts all fail. sleep and jitter are for tests (defaults: time.sleep, random.random).
    """
    import random
    import time

    if not isinstance(url, str) or not url.startswith("https://"):
        raise ValueError(f"url must be an https:// URL, got {_preview(url)}")
    if isinstance(max_attempts, bool) or not isinstance(max_attempts, int) or max_attempts < 1:
        raise ValueError(f"max_attempts must be an int >= 1, got {_preview(max_attempts)}")
    sleep = sleep or time.sleep
    jitter = jitter or random.random
    retryable = _retryable_errors()
    last = None
    for attempt in range(1, max_attempts + 1):
        retry_after = None
        try:
            response = session.get(url, params=params, timeout=timeout)
        except retryable as exc:
            last = f"{type(exc).__name__}: {_preview(str(exc), 200)}"
        else:
            status = response.status_code
            if 200 <= status <= 299:
                text = response.text
                try:
                    data = json.loads(text)
                except ValueError:
                    raise ValueError(f"{url} returned {status} but the body is not JSON: {_preview(text, 200)}") from None
                return data, attempt, text
            if not _is_retryable_status(status):
                if hasattr(response, "raise_for_status"):
                    response.raise_for_status()
                raise RuntimeError(f"{url} returned {status}: {_preview(getattr(response, 'text', ''), 200)}")
            last = f"HTTP {status}"
            retry_after = (getattr(response, "headers", None) or {}).get("Retry-After")
        if attempt < max_attempts:
            sleep(backoff_seconds(attempt, backoff_base, jitter(), retry_after))
    raise HttpRetryExhausted(f"{url}: {max_attempts} attempts failed, last: {last}")


def open_meteo_hours(data):
    """Number of hours in an Open-Meteo response (len of hourly.time); ValueError when it has none.

    Every hourly array must be as long as `time`: a shorter one would land as nulls in silver, so it fails here.
    """
    hourly = data.get("hourly") if isinstance(data, dict) else None
    times = hourly.get("time") if isinstance(hourly, dict) else None
    if not isinstance(times, list) or not times:
        raise ValueError("Open-Meteo response has no hourly.time array")
    short = sorted(k for k, v in hourly.items() if not isinstance(v, list) or len(v) != len(times))
    if short:
        raise ValueError(f"hourly arrays not as long as hourly.time ({len(times)}): {short}")
    return len(times)

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

# Station status by hour (T052, T053; docs/data-contracts.md §3 station_status_hourly, ADR-009, ADR-019).
# Input: station_status rows read through the lh_silver shortcut kql_station_status (one row per station per poll).
from datetime import timedelta

STATION_HOUR_TZ = "America/New_York"
STATION_HOUR_OVERLAP_HOURS = 2
STATION_HOUR_COLUMNS = (
    "station_id", "hour_utc", "status_date_utc", "hour_local", "samples",
    "avg_bikes_available", "min_bikes_available", "max_bikes_available", "avg_ebikes_available",
    "avg_docks_available", "minutes_empty", "minutes_full", "minutes_not_renting",
)
STATION_HOUR_RULES = [
    {"name": "samples_in_range", "severity": "error", "condition": "samples BETWEEN 1 AND 60", "threshold_pct": 0,
     "reason": "an hour has 1 to 60 distinct minutes"},
    {"name": "empty_within_samples", "severity": "error", "condition": "minutes_empty <= samples", "threshold_pct": 0,
     "reason": "minutes_empty counts minutes that are also samples"},
    {"name": "full_within_samples", "severity": "error", "condition": "minutes_full <= samples", "threshold_pct": 0,
     "reason": "minutes_full counts minutes that are also samples"},
    {"name": "key_unique", "severity": "error", "condition": "_rows_for_key = 1", "threshold_pct": 0,
     "reason": "one row per station_id and hour_utc"},
]


def _floor_hour(ts):
    return ts.replace(minute=0, second=0, microsecond=0)


def station_hour_window(watermark, now_utc, first_hour, overlap_hours=STATION_HOUR_OVERLAP_HOURS):
    """The hours to recompute, as (from_inclusive, to_exclusive) naive UTC datetimes, or None when none are complete.

    watermark: max hour_utc already in the table (None for an empty table). The window starts overlap_hours
    before it, so a late poll inside those hours updates its hour on the next run; with no watermark it starts
    at first_hour, the first hour the source holds. It ends at the start of the current hour: only complete
    hours are written. Arguments are naive UTC datetimes (the session time zone is UTC, ADR-009).
    """
    for name, value in (("now_utc", now_utc), ("first_hour", first_hour), ("watermark", watermark)):
        if value is not None and (not isinstance(value, datetime) or value.tzinfo is not None):
            raise ValueError(f"{name} must be a naive UTC datetime, got {_preview(value)}")
    if now_utc is None:
        raise ValueError("now_utc is required")
    if watermark is None and first_hour is None:
        return None  # nothing in the table and nothing in the source
    start = _floor_hour(watermark) - timedelta(hours=overlap_hours) if watermark is not None else _floor_hour(first_hour)
    end = _floor_hour(now_utc)
    return (start, end) if start < end else None


def aggregate_station_hour(polls):
    """station_status polls -> one row per station per UTC hour, the station_status_hourly columns but _updated_ts.

    Two polls in the same minute count once: each station-minute keeps its latest poll (by poll_time, then
    ingest_time). samples = distinct minutes with a reading; minutes_empty = minutes with no bike and the
    station renting; minutes_full = minutes with no dock and the station returning; minutes_not_renting =
    minutes with is_renting false (an unknown flag counts in none of the three). hour_local is the New York
    wall-clock hour, computed once here (ADR-009), so the repeated 01:00 of a clock change stays two rows.
    """
    required = ("station_id", "num_bikes_available", "num_ebikes_available", "num_docks_available",
                "is_renting", "is_returning", "poll_time", "ingest_time")
    _require_columns(polls, required, "station_status polls")
    minute = F.date_trunc("minute", "poll_time")
    latest_in_minute = Window.partitionBy("station_id", "_minute").orderBy(
        F.col("poll_time").desc(), F.col("ingest_time").desc_nulls_last()
    )
    per_minute = (
        polls.filter(F.col("station_id").isNotNull() & F.col("poll_time").isNotNull())
        .withColumn("_minute", minute)
        .withColumn("_n", F.row_number().over(latest_in_minute))
        .filter(F.col("_n") == 1)
    )
    renting = F.col("is_renting") == F.lit(True)
    returning = F.col("is_returning") == F.lit(True)
    hourly = (
        per_minute.withColumn("hour_utc", F.date_trunc("hour", "poll_time"))
        .groupBy("station_id", "hour_utc")
        .agg(
            F.count(F.lit(1)).cast("int").alias("samples"),
            F.avg("num_bikes_available").alias("avg_bikes_available"),
            F.min("num_bikes_available").cast("int").alias("min_bikes_available"),
            F.max("num_bikes_available").cast("int").alias("max_bikes_available"),
            F.avg("num_ebikes_available").alias("avg_ebikes_available"),
            F.avg("num_docks_available").alias("avg_docks_available"),
            F.sum(F.when((F.col("num_bikes_available") == 0) & renting, 1).otherwise(0)).cast("int").alias("minutes_empty"),
            F.sum(F.when((F.col("num_docks_available") == 0) & returning, 1).otherwise(0)).cast("int").alias("minutes_full"),
            F.sum(F.when(F.col("is_renting") == F.lit(False), 1).otherwise(0)).cast("int").alias("minutes_not_renting"),
        )
        .withColumn("status_date_utc", F.to_date("hour_utc"))
        .withColumn("hour_local", F.from_utc_timestamp("hour_utc", STATION_HOUR_TZ))
    )
    return hourly.select(*STATION_HOUR_COLUMNS)


def with_key_counts(hourly):
    """hourly plus _rows_for_key (rows sharing station_id and hour_utc), for the key_unique rule."""
    return hourly.withColumn("_rows_for_key", F.count(F.lit(1)).over(Window.partitionBy("station_id", "hour_utc")))

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }
