"""Tests for the GBFS system_regions functions in nb_lib_common (T037).

Contracts under test: docs/sources.md §3 (the GBFS envelope and data.regions[]) and docs/data-contracts.md §3
(silver region: one row per region, region_id unique, region_name not null). The functions touch no storage, so
they run on the local Spark session from conftest.py (session time zone UTC, as in env_citibike).
"""
import json
from datetime import datetime, timezone

import pytest
from pyspark.sql import functions as F

BRONZE_COLUMNS = "source_id string, feed_last_updated long, payload string, _ingest_ts timestamp, _source_file string"

# The seven regions read from the feed on Oct 28 and again in dev bronze on Dec 5, 2026 (docs/sources.md §3).
SEVEN = [
    ("70", "JC District"), ("71", "NYC District"), ("158", "8D"), ("185", "Bronx"),
    ("189", "IC HQ"), ("190", "testzone"), ("311", "Hoboken District"),
]


def _payload(regions, last_updated=1796490151, extra=None):
    body = {"data": {"regions": [{"region_id": rid, "name": name} for rid, name in regions]},
            "last_updated": last_updated, "ttl": 60, "version": "2.3"}
    if extra:
        body["data"]["regions"][0].update(extra)
    return json.dumps(body)


def _ts(text):
    return datetime.fromisoformat(text).replace(tzinfo=timezone.utc)


def _bronze(spark, rows):
    return spark.createDataFrame(rows, BRONZE_COLUMNS)


def _row(source_id="gbfs_system_regions", last_updated=1796490151, ingest="2026-12-05 17:05:24", file="f1", regions=SEVEN):
    return (source_id, last_updated, _payload(regions, last_updated), _ts(ingest), file)


# ---- newest_gbfs_snapshot ------------------------------------------------------------------------------------

def test_newest_is_latest_feed_clock_even_when_ingest_time_ties(spark, nb_lib_common):
    # Dev on Dec 5: two files of one bronze load share _ingest_ts; the later last_updated must win.
    bronze = _bronze(spark, [
        _row(last_updated=1796467286, ingest="2026-12-05 10:43:58", file="b"),
        _row(last_updated=1796466926, ingest="2026-12-05 10:43:58", file="c"),
    ])
    picked = nb_lib_common.newest_gbfs_snapshot(bronze, "gbfs_system_regions").collect()
    assert [r["_source_file"] for r in picked] == ["b"]


def test_newest_ignores_other_sources(spark, nb_lib_common):
    bronze = _bronze(spark, [
        _row(last_updated=100, file="regions"),
        _row(source_id="gbfs_station_information", last_updated=999, file="stations"),
    ])
    picked = nb_lib_common.newest_gbfs_snapshot(bronze, "gbfs_system_regions").collect()
    assert [r["_source_file"] for r in picked] == ["regions"]


def test_newest_breaks_ties_on_ingest_time_then_file(spark, nb_lib_common):
    bronze = _bronze(spark, [
        _row(last_updated=500, ingest="2026-12-05 10:00:00", file="z"),
        _row(last_updated=500, ingest="2026-12-05 11:00:00", file="a"),
        _row(last_updated=500, ingest="2026-12-05 11:00:00", file="b"),
    ])
    picked = nb_lib_common.newest_gbfs_snapshot(bronze, "gbfs_system_regions").collect()
    assert [r["_source_file"] for r in picked] == ["b"]


def test_newest_puts_a_file_without_last_updated_last(spark, nb_lib_common):
    bronze = _bronze(spark, [
        _row(last_updated=None, ingest="2026-12-06 00:00:00", file="no-clock"),
        _row(last_updated=500, ingest="2026-12-05 00:00:00", file="clock"),
    ])
    picked = nb_lib_common.newest_gbfs_snapshot(bronze, "gbfs_system_regions").collect()
    assert [r["_source_file"] for r in picked] == ["clock"]


def test_newest_is_empty_without_a_file(spark, nb_lib_common):
    bronze = _bronze(spark, [_row(source_id="gbfs_station_information")])
    assert nb_lib_common.newest_gbfs_snapshot(bronze, "gbfs_system_regions").count() == 0


def test_newest_names_a_missing_column(spark, nb_lib_common):
    with pytest.raises(ValueError, match="feed_last_updated"):
        nb_lib_common.newest_gbfs_snapshot(spark.createDataFrame([("x",)], "source_id string"), "gbfs_system_regions")


# ---- explode_gbfs_regions -------------------------------------------------------------------------------------

def test_explode_gives_one_row_per_region_with_contract_types(spark, nb_lib_common):
    out = nb_lib_common.explode_gbfs_regions(_bronze(spark, [_row()]))
    assert [(f.name, f.dataType.simpleString()) for f in out.schema.fields] == [
        ("region_id", "string"), ("region_name", "string"),
        ("feed_last_updated_utc", "timestamp"), ("_source_file", "string"),
    ]
    rows = out.withColumn("_lu", F.date_format("feed_last_updated_utc", "yyyy-MM-dd HH:mm:ss")).collect()
    assert sorted((r["region_id"], r["region_name"]) for r in rows) == sorted(SEVEN)
    # 1796490151 = 2026-12-05 17:02:31 UTC, formatted by Spark in its session time zone (UTC, as in env_citibike),
    # not by Python, whose datetimes come back in the machine's local zone.
    assert {r["_lu"] for r in rows} == {"2026-12-05 17:02:31"}
    assert {r["_source_file"] for r in rows} == {"f1"}


def test_explode_keeps_regions_without_stations(spark, nb_lib_common):
    # Decided in T037: 8D, IC HQ, testzone and Bronx have no stations today and are still kept.
    ids = {r["region_id"] for r in nb_lib_common.explode_gbfs_regions(_bronze(spark, [_row()])).collect()}
    assert {"158", "185", "189", "190"} <= ids


def test_explode_reads_a_numeric_region_id_as_text_and_ignores_new_fields(spark, nb_lib_common):
    payload = json.dumps({"data": {"regions": [{"region_id": 70, "name": "JC District", "region_code": "JC"}]},
                          "last_updated": 1, "ttl": 60, "version": "2.3"})
    bronze = _bronze(spark, [("gbfs_system_regions", 1, payload, _ts("2026-12-05 00:00:00"), "f")])
    rows = nb_lib_common.explode_gbfs_regions(bronze).collect()
    assert [(r["region_id"], r["region_name"]) for r in rows] == [("70", "JC District")]


def test_explode_keeps_bad_and_repeated_regions_for_the_checks(spark, nb_lib_common):
    regions = [("70", "JC District"), ("70", "JC District again"), ("71", None)]
    rows = nb_lib_common.explode_gbfs_regions(_bronze(spark, [_row(regions=regions)])).collect()
    assert len(rows) == 3


@pytest.mark.parametrize("payload", ["not json", '{"data": {}}', '{"last_updated": 1}', '{"data": {"regions": []}}'])
def test_explode_gives_no_rows_without_regions(spark, nb_lib_common, payload):
    bronze = _bronze(spark, [("gbfs_system_regions", 1, payload, _ts("2026-12-05 00:00:00"), "f")])
    assert nb_lib_common.explode_gbfs_regions(bronze).count() == 0


# ---- check_region_snapshot ------------------------------------------------------------------------------------

def _results(spark, nb_lib_common, regions, last_updated=1796490151):
    snapshot = nb_lib_common.explode_gbfs_regions(_bronze(spark, [_row(regions=regions, last_updated=last_updated)]))
    return {r["rule"]: r for r in nb_lib_common.check_region_snapshot(snapshot)}


def test_check_passes_the_real_seven(spark, nb_lib_common):
    results = _results(spark, nb_lib_common, SEVEN)
    assert all(r["passed"] and r["rows_checked"] == 7 and r["rows_failed"] == 0 for r in results.values())
    assert {r["table"] for r in results.values()} == {"region"}
    nb_lib_common.raise_if_failed(list(results.values()))


def test_check_fails_a_repeated_region_id(spark, nb_lib_common):
    results = _results(spark, nb_lib_common, [*SEVEN, ("70", "JC District")])
    assert results["region_id_unique"]["rows_failed"] == 2
    assert not results["region_id_unique"]["passed"]
    with pytest.raises(nb_lib_common.DataQualityError, match="region_id_unique"):
        nb_lib_common.raise_if_failed(list(results.values()))


@pytest.mark.parametrize("name", [None, "", "   "])
def test_check_fails_a_missing_or_blank_name(spark, nb_lib_common, name):
    results = _results(spark, nb_lib_common, [*SEVEN, ("400", name)])
    assert results["region_name_present"]["rows_failed"] == 1
    with pytest.raises(nb_lib_common.DataQualityError, match="region_name_present"):
        nb_lib_common.raise_if_failed(list(results.values()))


@pytest.mark.parametrize("region_id", [None, " "])
def test_check_fails_a_missing_or_blank_region_id(spark, nb_lib_common, region_id):
    results = _results(spark, nb_lib_common, [*SEVEN, (region_id, "Somewhere")])
    assert results["region_id_present"]["rows_failed"] == 1
    assert not results["region_id_present"]["passed"]


def test_check_fails_a_file_without_last_updated(spark, nb_lib_common):
    results = _results(spark, nb_lib_common, SEVEN, last_updated=None)
    assert results["feed_last_updated_present"]["rows_failed"] == 7
    assert not results["feed_last_updated_present"]["passed"]
