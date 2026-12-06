"""Tests for the GBFS station_information functions in nb_lib_common (T039).

Contracts under test: docs/sources.md §3 (data.stations[]) and docs/data-contracts.md §3 (station_scd2: one current
version per station, no overlapping windows, valid_from before valid_to). Pure functions, local Spark from conftest.py.
"""
import json
from datetime import datetime, timezone

import pytest

BRONZE_COLUMNS = "source_id string, feed_last_updated long, payload string, _ingest_ts timestamp, _source_file string"
SCD2_COLUMNS = (
    "station_version_key long, station_id string, short_name string, station_name string, region_id string, "
    "capacity int, latitude double, longitude double, attr_hash string, valid_from_utc timestamp, "
    "valid_to_utc timestamp, is_current boolean, _source_file string"
)
SOURCE = "gbfs_station_information"

COLONIAL = {"station_id": "2124037250266884686", "name": "Colonial Rd & 89 St", "short_name": "2312.02",
            "lon": -74.03726, "lat": 40.62254, "region_id": "71", "capacity": 12,
            "rental_uris": {"android": "a", "ios": "i"}, "is_charging": False}
PIER = {"station_id": "B", "name": "Pier Gate", "short_name": "6140.05", "lon": -74.012345, "lat": 40.712345,
        "region_id": 71, "capacity": 30}


def _ts(text):
    return datetime.fromisoformat(text).replace(tzinfo=timezone.utc)


def _payload(stations, last_updated=1796490151):
    return json.dumps({"data": {"stations": stations}, "last_updated": last_updated, "ttl": 60, "version": "2.3"})


def _row(last_updated=1796490151, ingest="2026-12-05 17:05:24", file="f1", stations=(COLONIAL, PIER), source=SOURCE):
    return (source, last_updated, _payload(list(stations), last_updated), _ts(ingest), file)


def _bronze(spark, rows):
    return spark.createDataFrame(rows, BRONZE_COLUMNS)


# ---- gbfs_snapshots_after -------------------------------------------------------------------------------------

def test_snapshots_oldest_first_one_per_feed_version(spark, nb_lib_common):
    bronze = _bronze(spark, [
        _row(last_updated=300, ingest="2026-12-05 10:00:00", file="c"),
        _row(last_updated=100, ingest="2026-12-04 10:00:00", file="a-old"),
        _row(last_updated=100, ingest="2026-12-05 10:00:00", file="a-new"),
        _row(last_updated=200, ingest="2026-12-05 10:00:00", file="b"),
        _row(last_updated=999, file="regions", source="gbfs_system_regions"),
    ])
    picked = nb_lib_common.gbfs_snapshots_after(bronze, SOURCE)
    assert [(r["feed_last_updated"], r["_source_file"]) for r in picked] == [(100, "a-new"), (200, "b"), (300, "c")]


def test_snapshots_after_a_boundary_skip_applied_ones(spark, nb_lib_common):
    bronze = _bronze(spark, [_row(last_updated=t, file=f"f{t}") for t in (100, 200, 300)])
    assert [r["feed_last_updated"] for r in nb_lib_common.gbfs_snapshots_after(bronze, SOURCE, 200)] == [300]
    assert nb_lib_common.gbfs_snapshots_after(bronze, SOURCE, 300) == []


def test_snapshot_without_feed_clock_is_refused(spark, nb_lib_common):
    bronze = _bronze(spark, [_row(last_updated=None, file="undated")])
    with pytest.raises(ValueError, match="undated"):
        nb_lib_common.gbfs_snapshots_after(bronze, SOURCE)
    with pytest.raises(TypeError):
        nb_lib_common.gbfs_snapshots_after(_bronze(spark, [_row()]), SOURCE, "100")


# ---- explode_gbfs_stations and check_station_snapshot ---------------------------------------------------------

def test_explode_reads_contract_columns_and_ignores_extra_fields(spark, nb_lib_common):
    rows = {r["station_id"]: r for r in nb_lib_common.explode_gbfs_stations(_bronze(spark, [_row()])).collect()}
    assert set(rows) == {"2124037250266884686", "B"}
    c = rows["2124037250266884686"]
    assert (c["short_name"], c["station_name"], c["region_id"], c["capacity"]) == ("2312.02", "Colonial Rd & 89 St", "71", 12)
    assert (c["latitude"], c["longitude"], c["_source_file"]) == (40.62254, -74.03726, "f1")
    assert rows["B"]["region_id"] == "71"  # a number in the JSON arrives as its digits
    cols = nb_lib_common.explode_gbfs_stations(_bronze(spark, [_row()])).columns
    assert all(c in cols for c in nb_lib_common.STATION_SNAPSHOT_COLUMNS)


def test_explode_of_a_payload_without_stations_is_empty(spark, nb_lib_common):
    bronze = _bronze(spark, [(SOURCE, 1, '{"data": {}}', _ts("2026-12-05 00:00:00"), "x"),
                             (SOURCE, 2, "not json", _ts("2026-12-05 00:00:00"), "y")])
    assert nb_lib_common.explode_gbfs_stations(bronze).count() == 0


def _results(spark, nb_lib_common, stations):
    df = nb_lib_common.explode_gbfs_stations(_bronze(spark, [_row(stations=stations)]))
    return {r["rule"]: r for r in nb_lib_common.check_station_snapshot(df)}


def test_clean_snapshot_passes_every_rule(spark, nb_lib_common):
    results = _results(spark, nb_lib_common, (COLONIAL, PIER))
    assert set(results) == {r["name"] for r in nb_lib_common.STATION_SNAPSHOT_RULES}
    assert all(r["passed"] and r["rows_failed"] == 0 for r in results.values())
    nb_lib_common.raise_if_failed(list(results.values()))


@pytest.mark.parametrize("change, rule", [
    ({"station_id": " "}, "station_id_present"),
    ({"name": None}, "station_name_present"),
    ({"lat": 91.0}, "coordinates_valid"),
    ({"lon": None}, "coordinates_valid"),
    ({"capacity": -1}, "capacity_valid"),
    ({"capacity": 3_000_000_000}, "capacity_valid"),
])
def test_one_bad_station_fails_its_rule(spark, nb_lib_common, change, rule):
    results = _results(spark, nb_lib_common, (COLONIAL, {**PIER, **change}))
    assert results[rule]["rows_failed"] == 1 and not results[rule]["passed"]
    with pytest.raises(nb_lib_common.DataQualityError, match=rule):
        nb_lib_common.raise_if_failed(list(results.values()))


def test_repeated_station_id_fails_unique(spark, nb_lib_common):
    results = _results(spark, nb_lib_common, (COLONIAL, PIER, {**PIER, "capacity": 31}))
    assert results["station_id_unique"]["rows_failed"] == 2


def test_missing_capacity_is_allowed(spark, nb_lib_common):
    results = _results(spark, nb_lib_common, (COLONIAL, {k: v for k, v in PIER.items() if k != "capacity"}))
    assert results["capacity_valid"]["passed"]


# ---- scd2_applied_through and the table checks ----------------------------------------------------------------

FIRST, OPEN = _ts("1900-01-01 00:00:00"), _ts("9999-12-31 00:00:00")
T1, T2 = _ts("2026-11-20 09:00:00"), _ts("2026-12-02 09:00:00")


def _hist(spark, rows):
    full = [(i, sid, "s", "n", "71", 10, 40.0, -74.0, "h", vf, vt, cur, "f") for i, (sid, vf, vt, cur) in enumerate(rows)]
    return spark.createDataFrame(full, SCD2_COLUMNS)


def test_applied_through_is_the_latest_boundary(spark, nb_lib_common):
    assert nb_lib_common.scd2_applied_through(_hist(spark, [])) is None
    assert nb_lib_common.scd2_applied_through(_hist(spark, [("A", FIRST, OPEN, True)])) is None
    closed_only = _hist(spark, [("A", FIRST, T1, False)])
    assert nb_lib_common.scd2_applied_through(closed_only) == int(T1.timestamp())
    both = _hist(spark, [("A", FIRST, T1, False), ("A", T1, T2, False), ("A", T2, OPEN, True)])
    assert nb_lib_common.scd2_applied_through(both) == int(T2.timestamp())


def test_table_checks_pass_on_good_history(spark, nb_lib_common):
    good = _hist(spark, [("A", FIRST, T1, False), ("A", T1, OPEN, True), ("B", FIRST, T2, False)])
    # B was closed as missing (ADR-011): no current version is allowed.
    counts = nb_lib_common.station_scd2_check_counts(good)
    assert counts == {"at_most_one_current_per_station": 0, "no_overlapping_windows": 0, "valid_from_before_valid_to": 0}
    results = nb_lib_common.station_scd2_results(good)
    assert [r["rule"] for r in results] == list(nb_lib_common.STATION_SCD2_CHECKS)
    assert all(r["passed"] for r in results)


def test_table_checks_catch_overlap_two_current_and_backward_window(spark, nb_lib_common):
    bad = _hist(spark, [
        ("A", FIRST, T2, False), ("A", T1, OPEN, True),   # overlap: next opens before this closes
        ("C", FIRST, OPEN, True), ("C", T2, OPEN, True),  # two current (and an overlap)
        ("D", T2, T1, True),                              # window runs backward
    ])
    counts = nb_lib_common.station_scd2_check_counts(bad)
    assert counts == {"at_most_one_current_per_station": 1, "no_overlapping_windows": 2, "valid_from_before_valid_to": 1}
    with pytest.raises(nb_lib_common.DataQualityError):
        nb_lib_common.raise_if_failed(nb_lib_common.station_scd2_results(bad))
