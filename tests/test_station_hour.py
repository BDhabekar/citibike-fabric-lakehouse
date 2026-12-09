"""Tests for the hourly station-status aggregation in nb_lib_common (T053).

Contract: docs/data-contracts.md §3 station_status_hourly (samples are distinct minutes; minutes_empty
needs the station renting; minutes_full needs it returning; 2-hour overlap for late events) and ADR-009
(UTC stored, New York local time computed once in Spark).
"""
import os
import time
from datetime import datetime, timedelta

import pytest

POLL_COLUMNS = (
    "station_id string, num_bikes_available int, num_ebikes_available int, num_docks_available int, "
    "is_renting boolean, is_returning boolean, poll_time timestamp, ingest_time timestamp"
)


@pytest.fixture(autouse=True)
def python_clock_in_utc():
    """PySpark turns naive Python datetimes into timestamps with the Python process's own time zone.

    The CI runner is on UTC; a laptop in India is not. Pin the process to UTC for these tests so a naive
    datetime here means UTC, as it does in Fabric (env_citibike runs in UTC, T009).
    """
    old = os.environ.get("TZ")
    os.environ["TZ"] = "UTC"
    time.tzset()
    yield
    if old is None:
        os.environ.pop("TZ", None)
    else:
        os.environ["TZ"] = old
    time.tzset()


def poll(station, when, bikes=5, docks=5, renting=True, returning=True, ebikes=1, ingest=None):
    return (station, bikes, ebikes, docks, renting, returning, when, ingest or when)


def t(text):
    return datetime.fromisoformat(text)


def rows(spark, nb_lib_common, polls):
    df = spark.createDataFrame(polls, POLL_COLUMNS)
    out = nb_lib_common.aggregate_station_hour(df).orderBy("station_id", "hour_utc").collect()
    return [r.asDict() for r in out]


# --------------------------------------------------------------------------- the five cases of the card


def test_two_polls_in_one_minute_count_once(spark, nb_lib_common):
    out = rows(spark, nb_lib_common, [
        poll("s1", t("2026-12-01 14:05:10"), bikes=0),
        poll("s1", t("2026-12-01 14:05:40"), bikes=4),  # same minute, later: this one counts
        poll("s1", t("2026-12-01 14:06:00"), bikes=2),
    ])
    assert len(out) == 1
    assert out[0]["samples"] == 2
    assert out[0]["minutes_empty"] == 0  # the empty reading was replaced by the later one in that minute
    assert out[0]["avg_bikes_available"] == 3.0
    assert (out[0]["min_bikes_available"], out[0]["max_bikes_available"]) == (2, 4)


def test_empty_only_while_renting(spark, nb_lib_common):
    out = rows(spark, nb_lib_common, [
        poll("s1", t("2026-12-01 14:00:00"), bikes=0, renting=True),
        poll("s1", t("2026-12-01 14:01:00"), bikes=0, renting=False),
        poll("s1", t("2026-12-01 14:02:00"), bikes=0, renting=None),
    ])
    assert out[0]["samples"] == 3
    assert out[0]["minutes_empty"] == 1
    assert out[0]["minutes_not_renting"] == 1  # an unknown flag counts in none of the three


def test_full_only_while_returning(spark, nb_lib_common):
    out = rows(spark, nb_lib_common, [
        poll("s1", t("2026-12-01 14:00:00"), docks=0, returning=True),
        poll("s1", t("2026-12-01 14:01:00"), docks=0, returning=False),
        poll("s1", t("2026-12-01 14:02:00"), docks=3, returning=True),
    ])
    assert out[0]["minutes_full"] == 1


def test_late_event_inside_the_overlap_updates_the_hour(spark, nb_lib_common):
    first = [poll("s1", t("2026-12-01 13:10:00"), bikes=6), poll("s1", t("2026-12-01 14:10:00"), bikes=6)]
    late = poll("s1", t("2026-12-01 13:20:00"), bikes=0)  # arrives after the 13:00 hour was written

    run1 = rows(spark, nb_lib_common, first)
    watermark = max(r["hour_utc"] for r in run1)  # 14:00
    window = nb_lib_common.station_hour_window(watermark, t("2026-12-01 16:05:00"), None)
    assert window == (t("2026-12-01 12:00:00"), t("2026-12-01 16:00:00"))
    start, end = window
    assert start <= late[6] < end  # the late poll falls inside the recomputed window

    run2 = {r["hour_utc"]: r for r in rows(spark, nb_lib_common, first + [late])}
    assert run2[t("2026-12-01 13:00:00")]["samples"] == 2
    assert run2[t("2026-12-01 13:00:00")]["minutes_empty"] == 1
    assert run2[t("2026-12-01 14:00:00")] == {r["hour_utc"]: r for r in run1}[t("2026-12-01 14:00:00")]


def test_fall_back_day_has_25_utc_hours(spark, nb_lib_common):
    # Sun Nov 1, 2026: New York goes from EDT (UTC-4) back to EST (UTC-5) at 02:00 local.
    start = t("2026-11-01 04:00:00")  # 00:00 EDT
    polls = [poll("s1", start + timedelta(hours=h, minutes=1)) for h in range(30)]
    out = rows(spark, nb_lib_common, polls)
    local_day = [r for r in out if r["hour_local"].date() == datetime(2026, 11, 1).date()]
    assert len(local_day) == 25
    assert len({r["hour_utc"] for r in local_day}) == 25
    one_am = [r["hour_utc"] for r in local_day if r["hour_local"].hour == 1]
    assert one_am == [t("2026-11-01 05:00:00"), t("2026-11-01 06:00:00")]  # 01:00 EDT and 01:00 EST


# --------------------------------------------------------------------------- shape and edges


def test_columns_and_partition_date(spark, nb_lib_common):
    df = spark.createDataFrame([poll("s1", t("2026-12-01 23:59:59"))], POLL_COLUMNS)
    out = nb_lib_common.aggregate_station_hour(df)
    assert tuple(out.columns) == nb_lib_common.STATION_HOUR_COLUMNS
    r = out.first()
    assert r["status_date_utc"] == datetime(2026, 12, 1).date()
    assert r["hour_local"] == t("2026-12-01 18:00:00")  # EST


def test_rows_without_station_or_time_are_ignored(spark, nb_lib_common):
    out = rows(spark, nb_lib_common, [poll(None, t("2026-12-01 14:00:00")), poll("s1", None), poll("s2", t("2026-12-01 14:00:00"))])
    assert [r["station_id"] for r in out] == ["s2"]


def test_missing_column_is_named(spark, nb_lib_common):
    df = spark.createDataFrame([("s1",)], "station_id string")
    with pytest.raises(ValueError, match="poll_time"):
        nb_lib_common.aggregate_station_hour(df)


def test_rules_pass_on_real_shape(spark, nb_lib_common):
    df = spark.createDataFrame([poll("s1", t("2026-12-01 14:00:00"), bikes=0)], POLL_COLUMNS)
    hourly = nb_lib_common.with_key_counts(nb_lib_common.aggregate_station_hour(df))
    _good, bad, results = nb_lib_common.apply_rules(hourly, nb_lib_common.STATION_HOUR_RULES, table="station_status_hourly")
    assert bad.count() == 0
    assert all(r["passed"] for r in results)


# --------------------------------------------------------------------------- station_hour_window


def test_window_first_run_starts_at_first_hour(nb_lib_common):
    w = nb_lib_common.station_hour_window(None, t("2026-12-09 05:30:00"), t("2026-12-01 03:17:00"))
    assert w == (t("2026-12-01 03:00:00"), t("2026-12-09 05:00:00"))


def test_window_none_when_no_complete_hour(nb_lib_common):
    assert nb_lib_common.station_hour_window(None, t("2026-12-09 05:30:00"), t("2026-12-09 05:01:00")) is None
    assert nb_lib_common.station_hour_window(None, t("2026-12-09 05:30:00"), None) is None


def test_window_refuses_aware_datetimes(nb_lib_common):
    from datetime import timezone

    with pytest.raises(ValueError, match="now_utc"):
        nb_lib_common.station_hour_window(None, datetime(2026, 12, 9, tzinfo=timezone.utc), t("2026-12-01 00:00:00"))
