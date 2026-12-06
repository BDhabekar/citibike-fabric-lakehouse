"""Tests for the trip functions in nb_lib_common (T041 shapes, T042 the card's eight rule tests).

Contract under test: docs/data-contracts.md §3 (trips), ADR-009 (UTC stored, New York local computed in Spark),
docs/sources.md §4 (CSV layout, times as New York local yyyy-MM-dd HH:mm:ss.SSS). Local Spark, session in UTC.
"""
import calendar
from datetime import date, datetime

import pytest

SOURCE = (
    "ride_id", "rideable_type", "started_at", "ended_at", "start_station_name", "start_station_id",
    "end_station_name", "end_station_id", "start_lat", "start_lng", "end_lat", "end_lng", "member_casual",
)
BRONZE = ", ".join(f"{c} string" for c in SOURCE) + ", trip_month string, _source_file string, _run_id string"

NORMAL = {
    "ride_id": "R1", "rideable_type": "classic_bike", "started_at": "2026-04-15 08:00:00.000",
    "ended_at": "2026-04-15 08:12:30.500", "start_station_name": "Pier Gate", "start_station_id": "6140.05",
    "end_station_name": "Mill Lane", "end_station_id": "4012.07", "start_lat": "40.712345",
    "start_lng": "-74.012345", "end_lat": "40.744444", "end_lng": "-74.033333", "member_casual": "member",
}


def _bronze(spark, *rides, month="202604", source_file="part1.csv"):
    rows = []
    for ride in rides:
        r = {**NORMAL, **ride}
        rows.append((*[r[c] for c in SOURCE], r.get("trip_month", month), r.get("_source_file", source_file), "run1"))
    return spark.createDataFrame(rows, BRONZE)


def _s(value):
    """Unix seconds of a collected timestamp (PySpark hands it back in the machine's zone) or of a naive
    datetime read as UTC, so the comparison does not depend on where the tests run."""
    return value.timestamp()


class _Utc(datetime):
    """A naive datetime meant as UTC (the session time zone)."""

    def timestamp(self):
        return calendar.timegm(self.timetuple()) + self.microsecond / 1e6


def _check(spark, nb, *rides):
    """shape + rules as the notebook does: returns (good rows by ride_id, bad rows by ride_id, results by rule)."""
    shaped = nb.shape_trips(_bronze(spark, *rides))
    good, bad, results = nb.apply_rules(shaped, nb.trip_rules(1.0), table="trips")
    good_rows = {r["ride_id"]: r for r in nb.trip_contract_frame(good).collect()}
    bad_rows = {r["ride_id"]: r for r in nb.trip_quarantine_frame(bad).collect()}
    return good_rows, bad_rows, {r["rule"]: r for r in results}


# ---- the card's eight ---------------------------------------------------------------------------------------

def test_normal_ride(spark, nb_lib_common):
    good, bad, _ = _check(spark, nb_lib_common, {})
    assert not bad and set(good) == {"R1"}
    r = good["R1"]
    # 08:00 New York on Apr 15 is daylight time (UTC-4): 12:00 UTC (card acceptance).
    assert _s(r["started_at_local"]) == _Utc(2026, 4, 15, 8, 0).timestamp()
    assert _s(r["started_at_utc"]) == _Utc(2026, 4, 15, 12, 0).timestamp()
    assert _s(r["start_hour_utc"]) == _Utc(2026, 4, 15, 12, 0).timestamp()
    assert _s(r["ended_at_utc"]) == _Utc(2026, 4, 15, 12, 12, 30, 500000).timestamp()
    assert (r["trip_date_local"], r["start_hour_local"], r["duration_sec"]) == (date(2026, 4, 15), 8, 750)
    assert (r["member_type"], r["rideable_type"]) == ("member", "classic_bike")
    assert (r["start_station_short_name"], r["end_station_short_name"]) == ("6140.05", "4012.07")
    assert (r["start_lat"], r["end_lng"]) == (40.712345, -74.033333)
    assert (r["is_round_trip"], r["has_end_station"], r["trip_month"], r["_source_file"]) == (False, True, "202604", "part1.csv")
    assert tuple(nb_lib_common.trip_contract_frame(nb_lib_common.shape_trips(_bronze(spark, {}))).columns) == nb_lib_common.SILVER_TRIP_COLUMNS


def test_end_before_start_is_quarantined(spark, nb_lib_common):
    good, bad, results = _check(spark, nb_lib_common, {"ride_id": "R2", "ended_at": "2026-04-15 07:59:00.000"})
    assert not good
    assert bad["R2"]["dq_rule"] == "end_not_before_start"
    assert bad["R2"]["ended_at"] == "2026-04-15 07:59:00.000"  # quarantined as it arrived
    assert results["end_not_before_start"]["rows_failed"] == 1


def test_59_seconds_is_quarantined_60_is_kept(spark, nb_lib_common):
    good, bad, _ = _check(spark, nb_lib_common,
                          {"ride_id": "S59", "ended_at": "2026-04-15 08:00:59.000"},
                          {"ride_id": "S60", "ended_at": "2026-04-15 08:01:00.000"})
    assert bad["S59"]["dq_rule"] == "duration_in_range" and set(good) == {"S60"}


def test_25_hours_is_quarantined(spark, nb_lib_common):
    good, bad, _ = _check(spark, nb_lib_common,
                          {"ride_id": "H25", "ended_at": "2026-04-16 09:00:00.000"},
                          {"ride_id": "H24", "ended_at": "2026-04-16 08:00:00.000"})
    assert bad["H25"]["dq_rule"] == "duration_in_range" and set(good) == {"H24"}


def test_unknown_member_type_is_quarantined(spark, nb_lib_common):
    good, bad, _ = _check(spark, nb_lib_common, {"ride_id": "M1", "member_casual": "subscriber"},
                          {"ride_id": "M2", "member_casual": " Casual "})
    assert bad["M1"]["dq_rule"] == "member_type_known"
    assert good["M2"]["member_type"] == "casual"


def test_empty_end_station_is_kept_and_flagged(spark, nb_lib_common):
    good, bad, results = _check(spark, nb_lib_common, {"ride_id": "E1", "rideable_type": "electric_bike",
                                                       "end_station_name": "", "end_station_id": " ",
                                                       "end_lat": "40.75", "end_lng": "-73.99"})
    assert not bad
    r = good["E1"]
    assert (r["end_station_short_name"], r["end_station_name"], r["has_end_station"], r["is_round_trip"]) == (None, None, False, False)
    assert r["end_lat"] == 40.75
    assert results["start_station_present"]["rows_failed"] == 0


def test_ride_across_the_november_clock_change(spark, nb_lib_common):
    # Sun Nov 1, 2026: 00:30 local is EDT (04:30 UTC), 02:30 local is EST (07:30 UTC). Two hours on the wall clock,
    # three hours of riding.
    good, bad, _ = _check(spark, nb_lib_common, {"ride_id": "N1", "started_at": "2026-11-01 00:30:00.000",
                                                 "ended_at": "2026-11-01 02:30:00.000", "trip_month": "202611"})
    assert not bad
    r = good["N1"]
    assert (_s(r["started_at_utc"]), _s(r["ended_at_utc"])) == (_Utc(2026, 11, 1, 4, 30).timestamp(), _Utc(2026, 11, 1, 7, 30).timestamp())
    assert r["duration_sec"] == 3 * 3600


def test_duplicate_ride_id_keeps_last_source_file(spark, nb_lib_common):
    bronze = _bronze(spark, {"ride_id": "D1", "_source_file": "part1.csv", "end_station_id": "1111.11"},
                     {"ride_id": "D1", "_source_file": "part2.csv", "end_station_id": "2222.22"},
                     {"ride_id": "U1"})
    kept, dropped = nb_lib_common.dedupe_trips(bronze)
    assert dropped.count() == 1 and kept.count() == 2
    d1 = kept.filter("ride_id = 'D1'").first()
    assert (d1["_source_file"], d1["end_station_id"]) == ("part2.csv", "2222.22")
    assert dropped.first()["_source_file"] == "part1.csv"


# ---- beyond the card -----------------------------------------------------------------------------------------

def test_unparseable_and_whole_second_times(spark, nb_lib_common):
    good, bad, _ = _check(spark, nb_lib_common, {"ride_id": "P1", "started_at": "15/04/2026 08:00"},
                          {"ride_id": "P2", "ended_at": ""},
                          {"ride_id": "P3", "started_at": "2026-04-15 08:00:00", "ended_at": "2026-04-15 08:05:00"})
    assert bad["P1"]["dq_rule"] == "started_at_parseable"
    assert bad["P2"]["dq_rule"] == "ended_at_parseable"
    assert good["P3"]["duration_sec"] == 300


def test_missing_ride_id_is_rejected_at_zero_percent(spark, nb_lib_common):
    shaped = nb_lib_common.shape_trips(_bronze(spark, *[{"ride_id": f"K{i}"} for i in range(999)], {"ride_id": " "}))
    _good, bad, results = nb_lib_common.apply_rules(shaped, nb_lib_common.trip_rules(1.0), table="trips")
    r = {x["rule"]: x for x in results}
    assert bad.count() == 1 and not r["ride_id_present"]["passed"]
    with pytest.raises(nb_lib_common.DataQualityError, match="ride_id_present"):
        nb_lib_common.raise_if_failed(results)


def test_reject_share_above_threshold_fails_below_passes(spark, nb_lib_common):
    rides = [{"ride_id": f"K{i}"} for i in range(98)]
    over = _bronze(spark, *rides, {"ride_id": "B1", "member_casual": "x"}, {"ride_id": "B2", "member_casual": "x"})
    _g, _b, results = nb_lib_common.apply_rules(nb_lib_common.shape_trips(over), nb_lib_common.trip_rules(1.0), table="trips")
    with pytest.raises(nb_lib_common.DataQualityError, match="member_type_known: 2 of 100"):
        nb_lib_common.raise_if_failed(results)
    under = _bronze(spark, *rides, {"ride_id": "K98"}, {"ride_id": "B1", "member_casual": "x"})  # 1 of 100 = 1%
    _g, _b, results = nb_lib_common.apply_rules(nb_lib_common.shape_trips(under), nb_lib_common.trip_rules(1.0), table="trips")
    nb_lib_common.raise_if_failed(results)


def test_round_trip_unknown_rideable_and_bad_coordinates(spark, nb_lib_common):
    good, bad, results = _check(spark, nb_lib_common, {"ride_id": "T1", "end_station_id": "6140.05",
                                                       "rideable_type": "scooter", "start_lat": "n/a"})
    assert not bad
    assert good["T1"]["is_round_trip"] is True and good["T1"]["start_lat"] is None
    assert results["rideable_type_known"]["rows_failed"] == 1 and results["rideable_type_known"]["passed"]


def test_quarantine_frame_has_the_bronze_columns(spark, nb_lib_common):
    shaped = nb_lib_common.shape_trips(_bronze(spark, {"ride_id": "Q1", "member_casual": "x"}))
    _good, bad, _ = nb_lib_common.apply_rules(shaped, nb_lib_common.trip_rules(1.0), table="trips")
    frame = nb_lib_common.quarantine_frame(nb_lib_common.trip_quarantine_frame(bad), "run2")
    assert frame.columns[:13] == list(SOURCE)
    row = frame.first()
    assert (row["trip_month"], row["_source_file"], row["_source_run_id"], row["_run_id"], row["dq_rule"]) == (
        "202604", "part1.csv", "run1", "run2", "member_type_known")


# ---- T080: the warn rule that rides from dev to prod ------------------------------------------------------------

def test_same_point_different_station_names_is_flagged_not_moved(spark, nb_lib_common):
    """Same coordinates, different names: counted by the warn rule, the ride is still written."""
    good, bad, results = _check(spark, nb_lib_common, {
        "ride_id": "P1", "start_lat": "40.72", "start_lng": "-73.99", "end_lat": "40.72", "end_lng": "-73.99",
        "start_station_name": "Pier Gate", "end_station_name": "Mill Lane"})
    assert not bad and "P1" in good
    rule = results["same_point_same_station"]
    assert (rule["severity"], rule["rows_failed"], rule["passed"]) == ("warn", 1, True)


def test_same_point_same_name_or_missing_parts_pass(spark, nb_lib_common):
    """A round trip at one dock, a ride with different points, and rides missing a name or a coordinate all pass:
    the rule only speaks when it has all six values."""
    same = {"start_lat": "40.72", "start_lng": "-73.99", "end_lat": "40.72", "end_lng": "-73.99"}
    _good, _bad, results = _check(
        spark, nb_lib_common,
        {"ride_id": "S1", **same, "end_station_name": "Pier Gate"},          # round trip, same name
        {"ride_id": "S2"},                                                    # NORMAL: different points
        {"ride_id": "S3", **same, "end_station_name": ""},                   # end name missing
        {"ride_id": "S4", **same, "end_lat": "n/a"},                         # end latitude not a number
    )
    rule = results["same_point_same_station"]
    assert (rule["rows_checked"], rule["rows_failed"]) == (4, 0)
