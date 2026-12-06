"""Tests for scd2_changes in nb_lib_common (T038 guards and lesson; T040 the eight rule tests of its card).

Contract under test: docs/data-contracts.md §3 (station_scd2), ADR-010 (deterministic keys), ADR-011 (SCD2 rules,
a missing station is closed) and ADR-028 (a station's first version opens at 1900-01-01). The function touches no
storage, so it runs on the local Spark session from conftest.py (session time zone UTC, as in env_citibike).
"""
from datetime import datetime, timedelta, timezone

import pytest
from pyspark.sql import functions as F

SNAPSHOT_COLUMNS = (
    "station_id string, short_name string, station_name string, region_id string, capacity int, "
    "latitude double, longitude double, _source_file string"
)
SCD2_COLUMNS = (
    "station_version_key long, station_id string, short_name string, station_name string, region_id string, "
    "capacity int, latitude double, longitude double, attr_hash string, valid_from_utc timestamp, "
    "valid_to_utc timestamp, is_current boolean, _source_file string"
)

FIRST = datetime(1900, 1, 1, tzinfo=timezone.utc)
OPEN = datetime(9999, 12, 31, tzinfo=timezone.utc)
SNAP1 = datetime(2026, 11, 20, 9, 0, tzinfo=timezone.utc)
SNAP2 = datetime(2026, 12, 2, 9, 0, tzinfo=timezone.utc)
FILE1, FILE2 = "station_information_1.json", "station_information_2.json"

# The lesson's stations (evidence/2026-12-05/T038-lesson-prediction.md in portfolio-hq).
A = ("A", "4012.07", "Mill Lane", "311", 15, 40.744444, -74.033333)
B = ("B", "6140.05", "Pier Gate", "71", 30, 40.712345, -74.012345)
B40 = ("B", "6140.05", "Pier Gate", "71", 40, 40.712345, -74.012345)
C = ("C", "5329.03", "Elm Square", "71", 20, 40.730001, -73.990002)


def _snapshot(spark, stations, source_file=FILE2):
    return spark.createDataFrame([(*s, source_file) for s in stations], SNAPSHOT_COLUMNS)


def _empty_scd2(spark):
    return spark.createDataFrame([], SCD2_COLUMNS)


def _apply(spark, history, actions):
    """What T039's MERGE does: a close updates the row with its key, an insert adds a row."""
    kept = history.join(actions.select("station_version_key"), "station_version_key", "left_anti")
    return kept.unionByName(actions.drop("action"))


def _sec(ts):
    return int(ts.timestamp())


def _key(spark, station_id, valid_from):
    df = spark.createDataFrame([(station_id, valid_from)], "station_id string, valid_from_utc timestamp")
    return df.select(F.xxhash64("station_id", "valid_from_utc")).first()[0]


def _after_snapshot_1(spark, nb_lib_common):
    actions = nb_lib_common.scd2_changes(_empty_scd2(spark), _snapshot(spark, [B, C], FILE1), SNAP1)
    return _apply(spark, _empty_scd2(spark), actions)


def _by_action(actions):
    """Actions keyed by (action, station_id); timestamps also as Unix seconds (valid_from_s, valid_to_s), so the
    test does not depend on the machine's time zone."""
    with_seconds = actions.withColumn("valid_from_s", F.expr("unix_seconds(valid_from_utc)")).withColumn(
        "valid_to_s", F.expr("unix_seconds(valid_to_utc)"))
    return sorted(((r["action"], r["station_id"]), r.asDict()) for r in with_seconds.collect())


# ---- the lesson -----------------------------------------------------------------------------------------------

def test_lesson_example_matches_prediction(spark, nb_lib_common):
    history = _after_snapshot_1(spark, nb_lib_common)
    actions = nb_lib_common.scd2_changes(history, _snapshot(spark, [A, B40]), SNAP2)
    assert tuple(actions.columns) == nb_lib_common.SCD2_ACTION_COLUMNS
    got = {k: v for k, v in _by_action(actions)}

    # Exactly the four predicted rows, and nothing else.
    assert sorted(got) == [("close", "B"), ("close_missing", "C"), ("insert_new", "A"), ("insert_version", "B")]

    expected = {
        ("insert_new", "A"): (_key(spark, "A", FIRST), 15, FIRST, OPEN, True, FILE2),
        ("close", "B"): (_key(spark, "B", FIRST), 30, FIRST, SNAP2, False, FILE1),
        ("insert_version", "B"): (_key(spark, "B", SNAP2), 40, SNAP2, OPEN, True, FILE2),
        ("close_missing", "C"): (_key(spark, "C", FIRST), 20, FIRST, SNAP2, False, FILE1),
    }
    for k, (key, capacity, valid_from, valid_to, is_current, source_file) in expected.items():
        row = got[k]
        assert row["station_version_key"] == key, k
        assert row["capacity"] == capacity, k
        assert row["valid_from_s"] == _sec(valid_from), k
        assert row["valid_to_s"] == _sec(valid_to), k
        assert row["is_current"] is is_current, k
        assert row["_source_file"] == source_file, k
        assert len(row["attr_hash"]) == 64, k

    # A close row keeps the version's own key and hash; B's new version hashes differently.
    old_b = history.filter("station_id = 'B'").select("station_version_key", "attr_hash").first()
    assert got[("close", "B")]["station_version_key"] == old_b["station_version_key"]
    assert got[("close", "B")]["attr_hash"] == old_b["attr_hash"]
    assert got[("insert_version", "B")]["attr_hash"] != old_b["attr_hash"]


# ---- guards and the cases the card is silent on ---------------------------------------------------------------

def test_station_back_after_missing_opens_at_snapshot_time(spark, nb_lib_common):
    # C closed as missing on SNAP2 comes back on SNAP3: a new version at SNAP3, not a second 1900 version
    # (that would repeat the first version's key).
    history = _after_snapshot_1(spark, nb_lib_common)
    history = _apply(spark, history, nb_lib_common.scd2_changes(history, _snapshot(spark, [A, B40]), SNAP2))
    snap3 = SNAP2 + timedelta(days=1)
    actions = nb_lib_common.scd2_changes(history, _snapshot(spark, [A, B40, C], "station_information_3.json"), snap3)
    got = _by_action(actions)
    assert [k for k, _ in got] == [("insert_version", "C")]
    row = got[0][1]
    assert row["valid_from_s"] == _sec(snap3)
    assert row["station_version_key"] == _key(spark, "C", snap3)


def test_unix_seconds_and_datetime_give_the_same_actions(spark, nb_lib_common):
    history = _after_snapshot_1(spark, nb_lib_common)
    snap = _snapshot(spark, [A, B40])
    by_dt = _by_action(nb_lib_common.scd2_changes(history, snap, SNAP2))
    by_seconds = _by_action(nb_lib_common.scd2_changes(history, snap, int(SNAP2.timestamp())))
    assert by_dt == by_seconds


def test_keys_and_fixed_dates_do_not_depend_on_session_time_zone(spark, nb_lib_common):
    history = _after_snapshot_1(spark, nb_lib_common)
    snap = _snapshot(spark, [A, B40])
    in_utc = {k: (r["station_version_key"], r["valid_from_s"], r["valid_to_s"])
              for k, r in _by_action(nb_lib_common.scd2_changes(history, snap, SNAP2))}
    spark.conf.set("spark.sql.session.timeZone", "America/New_York")
    try:
        in_ny = {k: (r["station_version_key"], r["valid_from_s"], r["valid_to_s"])
                 for k, r in _by_action(nb_lib_common.scd2_changes(history, snap, SNAP2))}
    finally:
        spark.conf.set("spark.sql.session.timeZone", "UTC")
    assert in_ny == in_utc


def test_naive_datetime_is_refused(spark, nb_lib_common):
    with pytest.raises(ValueError, match="no time zone"):
        nb_lib_common.scd2_changes(_empty_scd2(spark), _snapshot(spark, [A]), datetime(2026, 12, 2, 9))
    with pytest.raises(TypeError):
        nb_lib_common.scd2_changes(_empty_scd2(spark), _snapshot(spark, [A]), "2026-12-02 09:00:00")


def test_empty_snapshot_is_refused(spark, nb_lib_common):
    history = _after_snapshot_1(spark, nb_lib_common)
    with pytest.raises(ValueError, match="no stations"):
        nb_lib_common.scd2_changes(history, _snapshot(spark, []), SNAP2)


def test_repeated_or_blank_station_id_is_refused(spark, nb_lib_common):
    with pytest.raises(ValueError, match="repeats a station_id"):
        nb_lib_common.scd2_changes(_empty_scd2(spark), _snapshot(spark, [B, B40]), SNAP2)
    blank = (" ", *A[1:])
    with pytest.raises(ValueError, match="blank station_id"):
        nb_lib_common.scd2_changes(_empty_scd2(spark), _snapshot(spark, [A, blank]), SNAP2)


def test_snapshot_older_than_history_is_refused(spark, nb_lib_common):
    history = _after_snapshot_1(spark, nb_lib_common)
    history = _apply(spark, history, nb_lib_common.scd2_changes(history, _snapshot(spark, [A, B40]), SNAP2))
    with pytest.raises(ValueError, match="oldest first"):
        nb_lib_common.scd2_changes(history, _snapshot(spark, [A, B, C], FILE1), SNAP1)


def test_missing_columns_are_named(spark, nb_lib_common):
    with pytest.raises(ValueError, match="capacity"):
        nb_lib_common.scd2_changes(_empty_scd2(spark), _snapshot(spark, [A]).drop("capacity"), SNAP2)


# ---- T040: the eight rule tests of the card -------------------------------------------------------------------

def _actions(spark, nb_lib_common, history, stations, snapshot_ts, source_file=FILE2):
    return nb_lib_common.scd2_changes(history, _snapshot(spark, stations, source_file), snapshot_ts)


def test_new_station_is_inserted(spark, nb_lib_common):
    got = _by_action(_actions(spark, nb_lib_common, _empty_scd2(spark), [A], SNAP1))
    assert [k for k, _ in got] == [("insert_new", "A")]
    row = got[0][1]
    assert row["is_current"] is True
    assert row["valid_to_s"] == _sec(OPEN)
    assert (row["short_name"], row["station_name"], row["region_id"], row["capacity"]) == A[1:5]


def test_unchanged_station_gives_no_action(spark, nb_lib_common):
    history = _after_snapshot_1(spark, nb_lib_common)
    # Same B and C as snapshot 1, a later file and time: nothing changed, so nothing to do.
    assert _actions(spark, nb_lib_common, history, [B, C], SNAP2).count() == 0


def test_capacity_change_closes_and_inserts(spark, nb_lib_common):
    history = _after_snapshot_1(spark, nb_lib_common)
    got = dict(_by_action(_actions(spark, nb_lib_common, history, [B40, C], SNAP2)))
    assert sorted(got) == [("close", "B"), ("insert_version", "B")]
    assert got[("close", "B")]["capacity"] == 30
    assert got[("close", "B")]["valid_to_s"] == _sec(SNAP2)
    assert got[("close", "B")]["is_current"] is False
    assert got[("insert_version", "B")]["capacity"] == 40
    assert got[("insert_version", "B")]["valid_from_s"] == _sec(SNAP2)
    assert got[("insert_version", "B")]["is_current"] is True


def test_missing_station_is_closed(spark, nb_lib_common):
    history = _after_snapshot_1(spark, nb_lib_common)
    got = _by_action(_actions(spark, nb_lib_common, history, [B], SNAP2))
    assert [k for k, _ in got] == [("close_missing", "C")]
    row = got[0][1]
    assert row["valid_to_s"] == _sec(SNAP2)
    assert row["is_current"] is False
    assert row["station_version_key"] == _key(spark, "C", FIRST)


def test_same_snapshot_twice_gives_no_action(spark, nb_lib_common):
    history = _after_snapshot_1(spark, nb_lib_common)
    first = _actions(spark, nb_lib_common, history, [A, B40], SNAP2)
    assert first.count() == 4
    history = _apply(spark, history, first)
    assert _actions(spark, nb_lib_common, history, [A, B40], SNAP2).count() == 0


def test_coordinates_beyond_sixth_decimal_give_no_action(spark, nb_lib_common):
    history = _after_snapshot_1(spark, nb_lib_common)
    # 4e-7 changes the 7th decimal only; after rounding to 6 decimals the hash is the same.
    b_nudged = (*B[:5], B[5] + 4e-7, B[6] - 4e-7)
    assert b_nudged[5] != B[5]
    assert _actions(spark, nb_lib_common, history, [b_nudged, C], SNAP2).count() == 0
    # A change in the 6th decimal is a change.
    b_moved = (*B[:5], round(B[5] + 1e-6, 6), B[6])
    got = _by_action(_actions(spark, nb_lib_common, history, [b_moved, C], SNAP2))
    assert [k for k, _ in got] == [("close", "B"), ("insert_version", "B")]


def test_keys_are_stable_across_two_runs(spark, nb_lib_common):
    def run():
        history = _after_snapshot_1(spark, nb_lib_common)
        actions = _actions(spark, nb_lib_common, history, [A, B40], SNAP2)
        return sorted((r["action"], r["station_id"], r["station_version_key"], r["attr_hash"])
                      for r in actions.collect())
    assert run() == run()
    hist1 = sorted((r["station_id"], r["station_version_key"]) for r in _after_snapshot_1(spark, nb_lib_common).collect())
    hist2 = sorted((r["station_id"], r["station_version_key"]) for r in _after_snapshot_1(spark, nb_lib_common).collect())
    assert hist1 == hist2 == sorted([("B", _key(spark, "B", FIRST)), ("C", _key(spark, "C", FIRST))])


def test_first_version_opens_1900_and_next_at_snapshot_time(spark, nb_lib_common):
    history = _apply(spark, _empty_scd2(spark), _actions(spark, nb_lib_common, _empty_scd2(spark), [B], SNAP1))
    first = history.withColumn("valid_from_s", F.expr("unix_seconds(valid_from_utc)")).first()
    assert first["valid_from_s"] == _sec(FIRST)
    history = _apply(spark, history, _actions(spark, nb_lib_common, history, [B40], SNAP2))
    versions = sorted(
        (r["valid_from_s"], r["valid_to_s"], r["is_current"], r["capacity"])
        for r in history.withColumn("valid_from_s", F.expr("unix_seconds(valid_from_utc)"))
        .withColumn("valid_to_s", F.expr("unix_seconds(valid_to_utc)")).collect()
    )
    assert versions == [(_sec(FIRST), _sec(SNAP2), False, 30), (_sec(SNAP2), _sec(OPEN), True, 40)]
