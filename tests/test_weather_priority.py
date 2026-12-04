"""Tests for the weather priority rule in nb_lib_common (T036).

ADR-018: archive beats forecast; a newer forecast beats an older one; a forecast never beats an archive row.
Two places apply it. best_weather_rows picks one row per hour inside a batch; WEATHER_UPSERT_CONDITION decides,
in the MERGE, whether an incoming row replaces the row already in weather_hourly. Both are tested here, on the
local Spark from conftest.py. The MERGE itself needs Delta and runs in Fabric only, so the condition is evaluated
the way the MERGE evaluates it: incoming rows aliased s, silver rows aliased t, joined on hour_utc.
"""
from datetime import datetime, timezone

import pytest
from pyspark.sql import functions as F

ROW_SCHEMA = (
    "hour_utc timestamp, data_kind string, source_priority int, generated_at_utc timestamp, _source_file string, "
    "temperature_c double, apparent_temperature_c double, relative_humidity_pct int, precipitation_mm double, "
    "rain_mm double, snowfall_cm double, cloud_cover_pct int, wind_speed_kmh double, weather_code int"
)
PRIORITY = {"archive": 1, "forecast": 2}


def _utc(day, hour=0):
    return datetime(2026, 4, day, hour, tzinfo=timezone.utc)


def _row(hour, kind, loaded_day, file, temperature=10.0, all_null=False):
    """One candidate hour of 2026-04-01; loaded_day is the day of April the file was loaded into bronze."""
    measured = (None,) * 9 if all_null else (temperature, temperature - 2, 70, 0.0, 0.0, 0.0, 50, 12.0, 3)
    return (_utc(1, hour), kind, PRIORITY[kind], _utc(loaded_day), file, *measured)


def _best(nb_lib_common, spark, rows):
    out = nb_lib_common.best_weather_rows(spark.createDataFrame(rows, ROW_SCHEMA)).collect()
    return {r["hour_utc"].astimezone(timezone.utc).hour: (r["_source_file"], r["temperature_c"]) for r in out}


# --- the four cases on the card -------------------------------------------------------------------------------


def test_archive_beats_forecast(nb_lib_common, spark):
    # The usual order: the forecast came first, the archive measured the hour days later.
    rows = [_row(14, "forecast", 2, "forecast_0402.json", 11.0), _row(14, "archive", 6, "archive_0406.json", 12.5)]
    assert _best(nb_lib_common, spark, rows) == {14: ("archive_0406.json", 12.5)}


def test_newer_forecast_beats_older_forecast(nb_lib_common, spark):
    rows = [
        _row(14, "forecast", 2, "forecast_0402.json", 11.0),
        _row(14, "forecast", 3, "forecast_0403.json", 11.8),
        _row(15, "forecast", 3, "forecast_0403.json", 12.0),
        _row(15, "forecast", 2, "forecast_0402.json", 9.0),
    ]
    assert _best(nb_lib_common, spark, rows) == {
        14: ("forecast_0403.json", 11.8),
        15: ("forecast_0403.json", 12.0),
    }


def test_forecast_never_beats_archive_even_when_newer(nb_lib_common, spark):
    # A forecast file loaded after the archive file still loses: priority comes before load time.
    rows = [_row(14, "archive", 6, "archive_0406.json", 12.5), _row(14, "forecast", 9, "forecast_0409.json", 30.0)]
    assert _best(nb_lib_common, spark, rows) == {14: ("archive_0406.json", 12.5)}


def test_all_null_archive_row_is_dropped(nb_lib_common, spark):
    # Hour 14: the archive has not measured it yet, so the forecast holds it. Hour 15: nothing else, so no row.
    rows = [
        _row(14, "archive", 6, "archive_0406.json", all_null=True),
        _row(14, "forecast", 3, "forecast_0403.json", 11.8),
        _row(15, "archive", 6, "archive_0406.json", all_null=True),
    ]
    assert _best(nb_lib_common, spark, rows) == {14: ("forecast_0403.json", 11.8)}


# --- the rest of the batch pick ---------------------------------------------------------------------------------


def test_newer_archive_beats_older_archive_and_one_value_is_enough(nb_lib_common, spark):
    # An archive hour with a single measured value is not all null, so it counts.
    partly = _row(14, "archive", 9, "archive_0409.json", all_null=True)
    partly = (*partly[:5], 13.1, *partly[6:])
    rows = [_row(14, "archive", 6, "archive_0406.json", 12.5), partly]
    assert _best(nb_lib_common, spark, rows) == {14: ("archive_0409.json", 13.1)}


def test_a_tie_is_broken_by_file_name_so_every_run_picks_the_same_row(nb_lib_common, spark):
    rows = [_row(14, "archive", 6, "archive_a.json", 12.0), _row(14, "archive", 6, "archive_b.json", 12.4)]
    assert _best(nb_lib_common, spark, rows) == {14: ("archive_b.json", 12.4)}
    assert _best(nb_lib_common, spark, list(reversed(rows))) == {14: ("archive_b.json", 12.4)}


def test_all_null_forecast_is_kept(nb_lib_common, spark):
    # Only the archive's empty hours mean "not measured yet"; a forecast row is never dropped for being empty.
    rows = [_row(14, "forecast", 3, "forecast_0403.json", all_null=True)]
    assert _best(nb_lib_common, spark, rows) == {14: ("forecast_0403.json", None)}


def test_columns_come_back_unchanged(nb_lib_common, spark):
    df = spark.createDataFrame([_row(14, "archive", 6, "archive_0406.json")], ROW_SCHEMA)
    assert nb_lib_common.best_weather_rows(df).dtypes == df.dtypes


def test_a_missing_column_is_named(nb_lib_common, spark):
    df = spark.createDataFrame([_row(14, "archive", 6, "archive_0406.json")], ROW_SCHEMA).drop("generated_at_utc")
    with pytest.raises(ValueError, match="generated_at_utc"):
        nb_lib_common.best_weather_rows(df)


def test_all_null_flag_is_never_null(nb_lib_common, spark):
    rows = [(*_row(14, "archive", 6, "x.json", all_null=True)[:1], None, *_row(14, "archive", 6, "x.json")[2:])]
    flags = spark.createDataFrame(rows, ROW_SCHEMA).select(nb_lib_common.weather_all_null_archive().alias("f"))
    assert [r["f"] for r in flags.collect()] == [False]


def test_source_kinds_match_the_priorities(nb_lib_common):
    assert nb_lib_common.WEATHER_SOURCE_KIND == {
        "weather_archive": ("archive", 1),
        "weather_forecast": ("forecast", 2),
    }


# --- the MERGE condition against what silver already holds -----------------------------------------------------


@pytest.mark.parametrize(
    ("silver", "incoming", "replaces"),
    [
        (("forecast", 2), ("archive", 6), True),  # archive beats forecast
        (("forecast", 2), ("forecast", 3), True),  # newer forecast beats older
        (("forecast", 3), ("forecast", 2), False),  # an older forecast does not
        (("archive", 6), ("forecast", 9), False),  # a forecast never beats an archive row, even when newer
        (("archive", 6), ("archive", 9), True),  # a newer archive file corrects an archive row
        (("archive", 6), ("archive", 6), False),  # the same file again writes nothing (idempotent re-run)
    ],
    ids=["archive-over-forecast", "newer-forecast", "older-forecast", "forecast-vs-archive", "newer-archive", "same-file"],
)
def test_merge_condition(nb_lib_common, spark, silver, incoming, replaces):
    t = spark.createDataFrame([_row(14, silver[0], silver[1], "t.json")], ROW_SCHEMA).alias("t")
    s = spark.createDataFrame([_row(14, incoming[0], incoming[1], "s.json")], ROW_SCHEMA).alias("s")
    matched = s.join(t, F.col("s.hour_utc") == F.col("t.hour_utc"))
    assert matched.filter(F.expr(nb_lib_common.WEATHER_UPSERT_CONDITION)).count() == int(replaces)
