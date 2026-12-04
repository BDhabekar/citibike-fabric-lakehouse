"""Tests for the data-quality functions of nb_lib_common (T032).

`apply_rules`, `quarantine_frame` and `raise_if_failed` run on a local Spark session and touch no
storage. `write_quarantine` writes to OneLake, so here it is tested only up to the point where it
would ask Fabric for a path: argument checks, and the call it makes to `table_path`. The real write
is the scratch run in the dev workspace (card T032, second acceptance line).

Contracts under test: docs/conventions.md §6 (the "dq" list of the exit payload) and
docs/data-contracts.md §3 (quarantine tables).
"""
import json
import sys
import types
from datetime import datetime, timezone

import pytest

WEATHER_RULES = [
    {
        "name": "temperature_in_range",
        "severity": "error",
        "condition": "temperature_c IS NULL OR temperature_c BETWEEN -40 AND 50",
        "threshold_pct": 25.0,
        "reason": "temperature_c outside -40 to 50",
    },
    {
        "name": "precipitation_not_negative",
        "severity": "error",
        "condition": "precipitation_mm >= 0",
        "threshold_pct": 25.0,
    },
    {
        "name": "weather_code_present",
        "severity": "warn",
        "condition": "weather_code IS NOT NULL",
        "threshold_pct": 50.0,
    },
]

SCHEMA = "hour_utc timestamp, temperature_c double, precipitation_mm double, weather_code int"


def _hour(h):
    # Time-zone aware, so the test means the same on a laptop in IST and on a UTC runner.
    return datetime(2026, 4, 1, h, tzinfo=timezone.utc)


@pytest.fixture
def weather_df(spark):
    """Ten made-up hours: row 3 too hot, row 7 negative rain, row 8 both, row 5 no weather code."""
    rows = [
        (_hour(0), 4.2, 0.0, 1),
        (_hour(1), 3.9, 0.1, 3),
        (_hour(2), 3.5, 0.0, 3),
        (_hour(3), 61.0, 0.0, 2),  # error: temperature
        (_hour(4), None, 0.0, 2),  # temperature missing is allowed
        (_hour(5), 2.8, 0.0, None),  # warn only
        (_hour(6), 2.5, 0.4, 61),
        (_hour(7), 2.4, -0.2, 61),  # error: precipitation
        (_hour(8), -55.0, -1.0, 0),  # fails both; the first error rule in the list names it
        (_hour(9), 2.0, None, 3),  # precipitation null: a null answer counts as a failure
    ]
    return spark.createDataFrame(rows, SCHEMA)


def _by_rule(results):
    return {row["rule"]: row for row in results}


# --------------------------------------------------------------------------- apply_rules


def test_apply_rules_routes_bad_rows_with_the_first_error_rule(nb_lib_common, weather_df):
    good, bad, _ = nb_lib_common.apply_rules(weather_df, WEATHER_RULES, table="weather")
    got = {(r["hour_utc"].astimezone(timezone.utc).hour, r["dq_rule"], r["dq_reason"]) for r in bad.collect()}
    assert got == {
        (3, "temperature_in_range", "temperature_c outside -40 to 50"),
        (7, "precipitation_not_negative", "not true: precipitation_mm >= 0"),
        (8, "temperature_in_range", "temperature_c outside -40 to 50"),
        (9, "precipitation_not_negative", "not true: precipitation_mm >= 0"),
    }
    assert sorted(r["hour_utc"].astimezone(timezone.utc).hour for r in good.collect()) == [0, 1, 2, 4, 5, 6]


def test_good_df_keeps_the_input_columns_and_bad_df_adds_two(nb_lib_common, weather_df):
    good, bad, _ = nb_lib_common.apply_rules(weather_df, WEATHER_RULES)
    assert good.columns == weather_df.columns
    assert bad.columns == [*weather_df.columns, "dq_rule", "dq_reason"]


def test_results_count_every_rule_and_follow_the_exit_contract(nb_lib_common, weather_df):
    _, _, results = nb_lib_common.apply_rules(weather_df, WEATHER_RULES, table="weather")
    assert [row["rule"] for row in results] == [r["name"] for r in WEATHER_RULES]
    assert all(tuple(row) == nb_lib_common.DQ_RESULT_KEYS for row in results)
    by_rule = _by_rule(results)
    assert by_rule["temperature_in_range"]["rows_failed"] == 2
    assert by_rule["precipitation_not_negative"]["rows_failed"] == 3  # rows 7, 8 and the null in 9
    assert by_rule["weather_code_present"]["rows_failed"] == 1
    assert all(row["rows_checked"] == 10 and row["table"] == "weather" for row in results)
    # 30% failed against a 25% threshold; 20% passes; the warn rule at 10% passes.
    assert [row["passed"] for row in results] == [True, False, True]
    payload = json.loads(nb_lib_common.exit_payload("nb_x", "run-1", 10, 6, 4, dq=results))
    assert payload["dq"] == results


def test_warn_rule_counts_but_never_moves_a_row(nb_lib_common, weather_df):
    rules = [{**WEATHER_RULES[2], "threshold_pct": 0}]
    good, bad, results = nb_lib_common.apply_rules(weather_df, rules)
    assert good.count() == 10
    assert bad.count() == 0
    assert bad.columns == [*weather_df.columns, "dq_rule", "dq_reason"]
    assert results[0]["rows_failed"] == 1 and results[0]["passed"] is False


def test_threshold_is_inclusive(nb_lib_common, weather_df):
    rules = [{**WEATHER_RULES[0], "threshold_pct": 20}]  # exactly 2 of 10 fail
    _, _, results = nb_lib_common.apply_rules(weather_df, rules)
    assert results[0]["passed"] is True
    assert results[0]["threshold_pct"] == 20.0


def test_empty_frame_passes_with_zero_counts(nb_lib_common, spark):
    empty = spark.createDataFrame([], SCHEMA)
    good, bad, results = nb_lib_common.apply_rules(empty, WEATHER_RULES)
    assert good.count() == 0 and bad.count() == 0
    assert all(row["rows_checked"] == 0 and row["rows_failed"] == 0 and row["passed"] for row in results)


def test_apply_rules_does_not_change_the_input(nb_lib_common, weather_df):
    before = weather_df.collect()
    nb_lib_common.apply_rules(weather_df, WEATHER_RULES)
    assert weather_df.collect() == before
    assert "dq_rule" not in weather_df.columns


@pytest.mark.parametrize(
    ("rules", "message"),
    [
        ([], "non-empty list"),
        ("temperature_c > 0", "non-empty list"),
        ([{"name": "a", "severity": "error", "condition": "true"}], "missing threshold_pct"),
        ([{**WEATHER_RULES[0], "colour": "red"}], "unknown keys colour"),
        ([{**WEATHER_RULES[0], "name": "Bad Name"}], "name must be"),
        ([WEATHER_RULES[0], WEATHER_RULES[0]], "appears twice"),
        ([{**WEATHER_RULES[0], "severity": "fatal"}], "severity must be"),
        ([{**WEATHER_RULES[0], "condition": "  "}], "condition must be"),
        ([{**WEATHER_RULES[0], "threshold_pct": 101}], "threshold_pct must be"),
        ([{**WEATHER_RULES[0], "threshold_pct": True}], "threshold_pct must be"),
        ([{**WEATHER_RULES[0], "threshold_pct": float("nan")}], "threshold_pct must be"),
        ([{**WEATHER_RULES[0], "reason": ""}], "reason, when given"),
    ],
)
def test_bad_rules_are_refused_before_spark_runs(nb_lib_common, weather_df, rules, message):
    with pytest.raises(ValueError, match=message):
        nb_lib_common.apply_rules(weather_df, rules)


@pytest.mark.parametrize(
    ("condition", "message"),
    [
        ("no_such_column > 0", "does not work on df"),
        ("temperature_c >", "does not work on df"),
        ("temperature_c + 1", "not boolean"),
    ],
)
def test_conditions_that_cannot_run_are_refused(nb_lib_common, weather_df, condition, message):
    rules = [{**WEATHER_RULES[0], "condition": condition}]
    with pytest.raises(ValueError, match=message):
        nb_lib_common.apply_rules(weather_df, rules)


def test_apply_rules_refuses_a_frame_that_already_has_dq_columns(nb_lib_common, weather_df):
    with pytest.raises(ValueError, match="already has dq_rule"):
        nb_lib_common.apply_rules(weather_df.withColumn("dq_rule", weather_df["weather_code"]), WEATHER_RULES)


def test_apply_rules_refuses_a_bad_table_name(nb_lib_common, weather_df):
    with pytest.raises(ValueError, match="table must be"):
        nb_lib_common.apply_rules(weather_df, WEATHER_RULES, table="Weather Hourly")


# --------------------------------------------------------------------------- quarantine_frame


def test_quarantine_frame_matches_the_contract(nb_lib_common, weather_df):
    _, bad, _ = nb_lib_common.apply_rules(weather_df, WEATHER_RULES)
    frame = nb_lib_common.quarantine_frame(bad, "run-1")
    assert frame.columns == [*weather_df.columns, "dq_rule", "dq_reason", "_run_id", "_quarantined_ts"]
    types_ = dict(frame.dtypes)
    assert all(types_[c] == "string" for c in frame.columns if c != "_quarantined_ts")
    assert types_["_quarantined_ts"] == "timestamp"
    row = frame.filter("dq_rule = 'temperature_in_range' AND temperature_c = '61.0'").first()
    assert row["hour_utc"] == "2026-04-01 03:00:00"  # session time zone is UTC
    assert row["_run_id"] == "run-1"


def test_quarantine_frame_keeps_an_arriving_run_id_and_writes_nested_values_as_json(nb_lib_common, spark):
    df = spark.createDataFrame(
        [("r1", "bronze-run-7", {"a": 1}, [1, 2])],
        "ride_id string, _run_id string, extra map<string,int>, ids array<int>",
    )
    rules = [{"name": "ride_id_present", "severity": "error", "condition": "ride_id = 'x'", "threshold_pct": 100}]
    _, bad, _ = nb_lib_common.apply_rules(df, rules, table="trips")
    row = nb_lib_common.quarantine_frame(bad, "silver-run-1").first()
    assert row["_source_run_id"] == "bronze-run-7"
    assert row["_run_id"] == "silver-run-1"
    assert json.loads(row["extra"]) == {"a": 1}
    assert json.loads(row["ids"]) == [1, 2]


@pytest.mark.parametrize("run_id", ["", None, "has space", "../x"])
def test_quarantine_frame_refuses_a_bad_run_id(nb_lib_common, weather_df, run_id):
    _, bad, _ = nb_lib_common.apply_rules(weather_df, WEATHER_RULES)
    with pytest.raises(ValueError, match="run_id"):
        nb_lib_common.quarantine_frame(bad, run_id)


def test_quarantine_frame_needs_the_dq_columns(nb_lib_common, weather_df):
    with pytest.raises(ValueError, match="pass the bad_df that apply_rules returned"):
        nb_lib_common.quarantine_frame(weather_df, "run-1")


# --------------------------------------------------------------------------- write_quarantine


@pytest.fixture
def fake_notebookutils(monkeypatch):
    module = types.ModuleType("notebookutils")
    module.runtime = types.SimpleNamespace(context={"currentWorkspaceName": "ws-citibike-dev"})
    monkeypatch.setitem(sys.modules, "notebookutils", module)
    return module


def test_write_quarantine_writes_nothing_when_there_are_no_bad_rows(nb_lib_common, weather_df, fake_notebookutils):
    rules = [{**WEATHER_RULES[1], "condition": "true"}]
    _, bad, _ = nb_lib_common.apply_rules(weather_df, rules)
    # With no rows, the function returns before any write, so no Delta library is needed here.
    assert nb_lib_common.write_quarantine(bad, "weather", "run-1") == 0


@pytest.mark.parametrize("table", ["", "Weather", "quarantine weather", None])
def test_write_quarantine_refuses_a_bad_table_name(nb_lib_common, weather_df, table):
    _, bad, _ = nb_lib_common.apply_rules(weather_df, WEATHER_RULES)
    with pytest.raises(ValueError, match="table must be"):
        nb_lib_common.write_quarantine(bad, table, "run-1")


def test_write_quarantine_asks_for_the_lh_silver_path(nb_lib_common, weather_df, monkeypatch):
    seen = {}

    def fake_table_path(lakehouse, table):
        seen["args"] = (lakehouse, table)
        raise RuntimeError("stop before writing")

    monkeypatch.setattr(nb_lib_common, "table_path", fake_table_path)
    _, bad, _ = nb_lib_common.apply_rules(weather_df, WEATHER_RULES)
    with pytest.raises(RuntimeError, match="stop before writing"):
        nb_lib_common.write_quarantine(bad, "weather", "run-1")
    assert seen["args"] == ("lh_silver", "quarantine_weather")


# --------------------------------------------------------------------------- raise_if_failed


def test_raise_if_failed_names_each_failed_error_rule(nb_lib_common, weather_df):
    _, _, results = nb_lib_common.apply_rules(weather_df, WEATHER_RULES, table="weather")
    with pytest.raises(nb_lib_common.DataQualityError) as caught:
        nb_lib_common.raise_if_failed(results)
    text = str(caught.value)
    assert "weather.precipitation_not_negative: 3 of 10 rows (30.00%) over the 25% threshold" in text
    assert "temperature_in_range" not in text


def test_raise_if_failed_ignores_warn_rules_and_passing_errors(nb_lib_common, weather_df):
    rules = [WEATHER_RULES[0], {**WEATHER_RULES[2], "threshold_pct": 0}]
    _, _, results = nb_lib_common.apply_rules(weather_df, rules)
    assert results[1]["passed"] is False
    assert nb_lib_common.raise_if_failed(results) is None


def test_data_quality_error_is_a_runtime_error(nb_lib_common):
    assert issubclass(nb_lib_common.DataQualityError, RuntimeError)


@pytest.mark.parametrize("results", [None, "x", [1], [{"rule": "a"}]])
def test_raise_if_failed_refuses_what_apply_rules_did_not_make(nb_lib_common, results):
    with pytest.raises(ValueError):
        nb_lib_common.raise_if_failed(results)


# --------------------------------------------------------------------------- T033: card cases the tests above leave open
# Card T033 lists six cases. Covered above already: warn rule counted, not quarantined
# (test_warn_rule_counts_but_never_moves_a_row); threshold exceeded raises
# (test_raise_if_failed_names_each_failed_error_rule); nulls count as failures (row 9 in
# test_apply_rules_routes_bad_rows_with_the_first_error_rule). The tests below add a clean frame
# end to end, one error rule on its own, the first-rule-wins case in both list orders, and the
# threshold edge taken through raise_if_failed.


def test_a_clean_frame_passes_end_to_end(nb_lib_common, weather_df):
    clean = weather_df.filter("hour_utc < '2026-04-01 03:00:00'")  # hours 0-2 break no rule
    good, bad, results = nb_lib_common.apply_rules(clean, WEATHER_RULES, table="weather")
    assert sorted(good.collect()) == sorted(clean.collect())
    assert bad.count() == 0
    assert all(row["rows_checked"] == 3 and row["rows_failed"] == 0 and row["passed"] for row in results)
    assert nb_lib_common.raise_if_failed(results) is None


def test_one_error_rule_moves_only_its_own_failures(nb_lib_common, weather_df):
    good, bad, results = nb_lib_common.apply_rules(weather_df, [WEATHER_RULES[0]], table="weather")
    got = {(r["hour_utc"].astimezone(timezone.utc).hour, r["dq_rule"]) for r in bad.collect()}
    assert got == {(3, "temperature_in_range"), (8, "temperature_in_range")}
    # Rows 7 and 9 break the precipitation rule, which is not in the list, so they stay good.
    assert sorted(r["hour_utc"].astimezone(timezone.utc).hour for r in good.collect()) == [0, 1, 2, 4, 5, 6, 7, 9]
    assert good.count() + bad.count() == weather_df.count()
    assert results[0]["rows_failed"] == 2 and results[0]["passed"] is True


@pytest.mark.parametrize(
    ("order", "winner"),
    [
        ((0, 1), "temperature_in_range"),
        ((1, 0), "precipitation_not_negative"),
    ],
)
def test_first_error_rule_in_list_order_names_a_row_that_fails_two(nb_lib_common, weather_df, order, winner):
    rules = [WEATHER_RULES[i] for i in order]
    _, bad, results = nb_lib_common.apply_rules(weather_df, rules)
    row8 = bad.filter("temperature_c = -55.0").collect()
    assert len(row8) == 1  # quarantined once, not once per rule
    assert row8[0]["dq_rule"] == winner
    # Both rules still count row 8 in their own results.
    assert _by_rule(results)["temperature_in_range"]["rows_failed"] == 2
    assert _by_rule(results)["precipitation_not_negative"]["rows_failed"] == 3


@pytest.mark.parametrize(("threshold_pct", "raises"), [(20, False), (19.99, True)])
def test_raise_if_failed_at_the_threshold_edge(nb_lib_common, weather_df, threshold_pct, raises):
    rules = [{**WEATHER_RULES[0], "threshold_pct": threshold_pct}]  # 2 of 10 rows fail: 20%
    _, _, results = nb_lib_common.apply_rules(weather_df, rules, table="weather")
    if raises:
        with pytest.raises(nb_lib_common.DataQualityError, match="2 of 10 rows"):
            nb_lib_common.raise_if_failed(results)
    else:
        assert nb_lib_common.raise_if_failed(results) is None
