"""Tests for explode_open_meteo_hourly in nb_lib_common (T034).

Contracts under test: docs/sources.md §1 (Open-Meteo's parallel arrays, requested with timezone=GMT) and
docs/data-contracts.md §3 (weather_hourly column names and types). The function touches no storage, so it
runs on the local Spark session from conftest.py (session time zone UTC, as in env_citibike).
"""
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from conftest import REPO_ROOT

CONTRACT_COLUMNS = [
    ("hour_utc", "timestamp"),
    ("hour_local", "timestamp"),
    ("temperature_c", "double"),
    ("apparent_temperature_c", "double"),
    ("relative_humidity_pct", "int"),
    ("precipitation_mm", "double"),
    ("rain_mm", "double"),
    ("snowfall_cm", "double"),
    ("cloud_cover_pct", "int"),
    ("wind_speed_kmh", "double"),
    ("weather_code", "int"),
]

# Three hours as the archive returns them: hour 2 is not measured yet (null), "rain" is missing altogether,
# and humidity arrives as 81.0 once, which an int schema would not parse.
PAYLOAD = {
    "latitude": 40.78,
    "longitude": -73.97,
    "utc_offset_seconds": 0,
    "timezone": "GMT",
    "hourly": {
        "time": ["2026-04-01T00:00", "2026-04-01T01:00", "2026-04-01T02:00"],
        "temperature_2m": [4.2, 3.9, None],
        "apparent_temperature": [1.1, 0.8, None],
        "relative_humidity_2m": [80, 81.0, None],
        "precipitation": [0.0, 0.1, None],
        "snowfall": [0.0, 0.0, None],
        "cloud_cover": [100, 75, None],
        "wind_speed_10m": [12.5, 10.1, None],
        "weather_code": [3, 51, None],
    },
}


def _utc(h, day=1):
    return datetime(2026, 4, day, h, tzinfo=timezone.utc)


def _rows(df):
    return sorted(df.collect(), key=lambda r: r["hour_utc"])


def _as_utc(value):
    # collect() gives a naive datetime in the Python process's local zone (IST on Bharat's laptop, see T032),
    # so compare instants, not wall clocks.
    return value.astimezone(timezone.utc)


@pytest.fixture
def bronze_df(spark):
    # Shaped like bronze_weather: the payload plus columns T035 needs to carry onto every hour.
    return spark.createDataFrame(
        [("weather_archive", json.dumps(PAYLOAD), "Files/bronze/weather_archive/x.json", _utc(5, day=3))],
        "source_id string, payload string, _source_file string, _ingest_ts timestamp",
    )


def test_three_hours_come_out_with_the_contract_columns(nb_lib_common, bronze_df):
    out = nb_lib_common.explode_open_meteo_hourly(bronze_df)
    assert out.count() == 3
    assert out.dtypes[: len(CONTRACT_COLUMNS)] == CONTRACT_COLUMNS
    assert out.columns[len(CONTRACT_COLUMNS) :] == ["source_id", "_source_file", "_ingest_ts"]
    assert [c for _, c, _ in nb_lib_common.OPEN_METEO_HOURLY_COLUMNS] == [c for c, _ in CONTRACT_COLUMNS[2:]]


def test_element_i_of_every_array_lands_on_time_i(nb_lib_common, bronze_df):
    first, second, _ = _rows(nb_lib_common.explode_open_meteo_hourly(bronze_df))
    assert _as_utc(first["hour_utc"]) == _utc(0)
    assert (first["temperature_c"], first["relative_humidity_pct"], first["cloud_cover_pct"], first["weather_code"]) == (
        4.2,
        80,
        100,
        3,
    )
    assert _as_utc(second["hour_utc"]) == _utc(1)
    assert (second["precipitation_mm"], second["relative_humidity_pct"], second["wind_speed_kmh"]) == (0.1, 81, 10.1)


def test_a_null_value_stays_null_and_keeps_its_hour(nb_lib_common, bronze_df):
    third = _rows(nb_lib_common.explode_open_meteo_hourly(bronze_df))[2]
    assert _as_utc(third["hour_utc"]) == _utc(2)
    measured = [c for _, c, _ in nb_lib_common.OPEN_METEO_HOURLY_COLUMNS]
    assert all(third[c] is None for c in measured)


def test_a_missing_variable_is_a_null_column_not_lost_hours(nb_lib_common, bronze_df):
    rows = _rows(nb_lib_common.explode_open_meteo_hourly(bronze_df))
    assert len(rows) == 3
    assert [r["rain_mm"] for r in rows] == [None, None, None]
    assert [r["snowfall_cm"] for r in rows] == [0.0, 0.0, None]


def test_hour_utc_does_not_depend_on_the_session_time_zone(nb_lib_common, spark, bronze_df):
    before = spark.conf.get("spark.sql.session.timeZone")
    spark.conf.set("spark.sql.session.timeZone", "Asia/Kolkata")
    try:
        rows = _rows(nb_lib_common.explode_open_meteo_hourly(bronze_df))
        got = [_as_utc(r["hour_utc"]) for r in rows]
    finally:
        spark.conf.set("spark.sql.session.timeZone", before)
    assert got == [_utc(0), _utc(1), _utc(2)]


def test_hour_local_is_new_york_time(nb_lib_common, bronze_df):
    first = _rows(nb_lib_common.explode_open_meteo_hourly(bronze_df))[0]
    # 2026-04-01 00:00 UTC is 20:00 the evening before in New York (EDT, UTC-4). hour_local holds that
    # wall clock as a timestamp (from_utc_timestamp), so as an instant it reads 20:00 UTC.
    assert _as_utc(first["hour_local"]) == datetime(2026, 3, 31, 20, tzinfo=timezone.utc)


def test_a_non_zero_utc_offset_is_taken_off(nb_lib_common, spark):
    payload = {**PAYLOAD, "utc_offset_seconds": -14400}  # local times at UTC-4
    df = spark.createDataFrame([(json.dumps(payload),)], "payload string")
    first = _rows(nb_lib_common.explode_open_meteo_hourly(df))[0]
    assert _as_utc(first["hour_utc"]) == _utc(4)


def test_each_payload_explodes_on_its_own(nb_lib_common, spark):
    later = {**PAYLOAD, "hourly": {**PAYLOAD["hourly"], "time": ["2026-04-02T00:00"], "temperature_2m": [9.9]}}
    df = spark.createDataFrame([("a", json.dumps(PAYLOAD)), ("b", json.dumps(later))], "_source_file string, payload string")
    out = nb_lib_common.explode_open_meteo_hourly(df)
    rows = out.collect()
    assert len(rows) == 4  # 3 hours from a, 1 from b: time decides the hours, longer arrays are cut
    b = [r for r in rows if r["_source_file"] == "b"]
    assert [_as_utc(r["hour_utc"]) for r in b] == [_utc(0, day=2)]
    assert b[0]["temperature_c"] == 9.9
    assert b[0]["apparent_temperature_c"] == 1.1  # element 0 of b's own (longer) array


def test_a_payload_without_hours_gives_no_rows(nb_lib_common, spark):
    df = spark.createDataFrame([('{"latitude": 40.78}',), ("not json",)], "payload string")
    assert nb_lib_common.explode_open_meteo_hourly(df).count() == 0


def test_the_input_is_not_changed(nb_lib_common, bronze_df):
    before = bronze_df.collect()
    nb_lib_common.explode_open_meteo_hourly(bronze_df)
    assert bronze_df.collect() == before


@pytest.mark.parametrize(
    ("schema", "rows", "message"),
    [
        ("body string", [("{}",)], "no payload column"),
        ("payload binary", [(bytearray(b"{}"),)], "must be a string column"),
        ("payload string, hour_utc string", [("{}", "x")], "already has hour_utc"),
    ],
)
def test_bad_input_is_refused(nb_lib_common, spark, schema, rows, message):
    with pytest.raises(ValueError, match=message):
        nb_lib_common.explode_open_meteo_hourly(spark.createDataFrame(rows, schema))


def test_the_request_asks_for_exactly_the_variables_the_function_reads(nb_lib_common):
    # pl_ingest_weather_archive requests vl_citibike weather_hourly_vars; a variable added there without a
    # column here (or the other way round) would be dropped or always null.
    library = Path(REPO_ROOT, "fabric", "vl_citibike.VariableLibrary", "variables.json")
    variables = {v["name"]: v["value"] for v in json.loads(library.read_text(encoding="utf-8"))["variables"]}
    requested = variables["weather_hourly_vars"].split(",")
    assert requested == [name for name, _, _ in nb_lib_common.OPEN_METEO_HOURLY_COLUMNS]
