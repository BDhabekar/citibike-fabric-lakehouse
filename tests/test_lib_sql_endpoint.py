"""Tests for the SQL analytics endpoint refresh in nb_lib_common (ADR-036, T090).

Prod's first pl_daily (Dec 5, 2026) wrote a new silver table, and the warehouse read 0 of its rows through the
lakehouse's SQL analytics endpoint. nb_silver_weather_hourly now refreshes the endpoint before gold reads it.
These tests cover finding the endpoint by the lakehouse's name, reading the refresh result, and the retry, with
made-up ids and a fake REST call; the call against Fabric itself is proven in dev (T090 evidence).
"""
import sys
import types

import pytest

WS = "11111111-2222-3333-4444-555555555555"
ENDPOINT = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"


def lakehouse_row(name, endpoint_id=ENDPOINT, status="Success"):
    return {
        "id": "99999999-8888-7777-6666-555555555555",
        "displayName": name,
        "type": "Lakehouse",
        "properties": {"sqlEndpointProperties": {"id": endpoint_id, "provisioningStatus": status}},
    }


def sync_row(table, status, error=None):
    row = {"tableName": table, "status": status, "lastSuccessfulSyncDateTime": "2026-12-05T10:00:00Z"}
    if error is not None:
        row["error"] = error
    return row


# find_sql_endpoint_id

def test_endpoint_found_by_lakehouse_name(nb_lib_common):
    rows = [lakehouse_row("lh_bronze", endpoint_id="b"), lakehouse_row("lh_silver")]
    assert nb_lib_common.find_sql_endpoint_id(rows, "lh_silver") == ENDPOINT


def test_name_match_is_exact(nb_lib_common):
    with pytest.raises(ValueError, match="'LH_SILVER' is not in this workspace"):
        nb_lib_common.find_sql_endpoint_id([lakehouse_row("lh_silver")], "LH_SILVER")


def test_missing_lakehouse_is_named(nb_lib_common):
    with pytest.raises(ValueError, match="'lh_silver' is not in this workspace"):
        nb_lib_common.find_sql_endpoint_id([lakehouse_row("lh_bronze")], "lh_silver")


def test_endpoint_not_provisioned_is_refused(nb_lib_common):
    with pytest.raises(ValueError, match="no ready SQL analytics endpoint"):
        nb_lib_common.find_sql_endpoint_id([lakehouse_row("lh_silver", status="InProgress")], "lh_silver")


def test_bad_arguments(nb_lib_common):
    with pytest.raises(ValueError, match="lakehouses must be a list"):
        nb_lib_common.find_sql_endpoint_id({"value": []}, "lh_silver")
    with pytest.raises(ValueError, match="lakehouse must be a non-empty string"):
        nb_lib_common.find_sql_endpoint_id([], "")


# sql_endpoint_sync_result

@pytest.mark.parametrize("status", ["Success", "NotRun"])
def test_success_and_notrun_pass(nb_lib_common, status):
    text = nb_lib_common.sql_endpoint_sync_result({"value": [sync_row("weather_hourly", status)]}, "weather_hourly")
    assert text == f"weather_hourly {status}, last sync 2026-12-05T10:00:00Z"


def test_schema_prefix_and_brackets_are_ignored(nb_lib_common):
    response = {"value": [sync_row("[dbo].[quarantine_weather]", "Failure"), sync_row("dbo.weather_hourly", "Success")]}
    assert nb_lib_common.sql_endpoint_sync_result(response, "weather_hourly").startswith("weather_hourly Success")


def test_bare_list_of_the_preview_api_is_read(nb_lib_common):
    assert "Success" in nb_lib_common.sql_endpoint_sync_result([sync_row("weather_hourly", "Success")], "weather_hourly")


def test_failure_raises_with_the_api_error(nb_lib_common):
    response = {"value": [sync_row("weather_hourly", "Failure", {"errorCode": "SyncFailed", "message": "lock held"})]}
    with pytest.raises(RuntimeError, match="weather_hourly ended 'Failure'.*lock held"):
        nb_lib_common.sql_endpoint_sync_result(response, "weather_hourly")


def test_table_missing_from_the_response_raises(nb_lib_common):
    with pytest.raises(RuntimeError, match="did not list weather_hourly"):
        nb_lib_common.sql_endpoint_sync_result({"value": [sync_row("other", "Success")]}, "weather_hourly")


def test_response_without_a_list_raises(nb_lib_common):
    with pytest.raises(RuntimeError, match="no table list"):
        nb_lib_common.sql_endpoint_sync_result({"status": "Succeeded"}, "weather_hourly")


@pytest.mark.parametrize("other", ["weather_hourly_old", "old_weather_hourly", "dbo.old_weather_hourly"])
def test_a_similar_table_name_does_not_match(nb_lib_common, other):
    with pytest.raises(RuntimeError, match="did not list weather_hourly"):
        nb_lib_common.sql_endpoint_sync_result({"value": [sync_row(other, "Success")]}, "weather_hourly")


# refresh_sql_endpoint, with the REST call faked

@pytest.fixture
def fake_fabric(nb_lib_common, monkeypatch):
    """Fakes notebookutils and fabric_request; `answers` is the list of refresh results, one per attempt."""
    module = types.SimpleNamespace(runtime=types.SimpleNamespace(context={"currentWorkspaceId": WS}))
    monkeypatch.setitem(sys.modules, "notebookutils", module)
    state = {"calls": [], "answers": []}

    def fake_request(method, path, body=None, wait_seconds=300):
        state["calls"].append((method, path, body))
        if method == "GET":
            return {"value": [lakehouse_row("lh_silver")]}
        answer = state["answers"].pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(nb_lib_common, "fabric_request", fake_request)
    return state


def test_refresh_calls_the_endpoint_of_the_named_lakehouse(nb_lib_common, fake_fabric):
    fake_fabric["answers"] = [{"value": [sync_row("weather_hourly", "Success")]}]
    text = nb_lib_common.refresh_sql_endpoint("lh_silver", "weather_hourly", pause_seconds=0)
    assert text.startswith("weather_hourly Success")
    assert fake_fabric["calls"] == [
        ("GET", f"workspaces/{WS}/lakehouses", None),
        ("POST", f"workspaces/{WS}/sqlEndpoints/{ENDPOINT}/refreshMetadata", {}),
    ]


def test_refresh_retries_a_failed_attempt(nb_lib_common, fake_fabric, monkeypatch):
    fake_fabric["answers"] = [
        RuntimeError("POST ... returned 409: refresh conflict"),
        {"value": [sync_row("weather_hourly", "Failure", "lock")]},
        {"value": [sync_row("weather_hourly", "Success")]},
    ]
    pauses = []
    monkeypatch.setattr("time.sleep", pauses.append)
    assert nb_lib_common.refresh_sql_endpoint("lh_silver", "weather_hourly", pause_seconds=7).startswith("weather_hourly Success")
    assert len([c for c in fake_fabric["calls"] if c[0] == "POST"]) == 3
    assert pauses == [7, 7]


def test_refresh_gives_up_after_the_last_attempt(nb_lib_common, fake_fabric, monkeypatch):
    fake_fabric["answers"] = [TimeoutError("still running")] * 3
    pauses = []
    monkeypatch.setattr("time.sleep", pauses.append)
    with pytest.raises(RuntimeError, match="lh_silver not refreshed after 3 attempts: still running"):
        nb_lib_common.refresh_sql_endpoint("lh_silver", "weather_hourly", pause_seconds=5)
    assert pauses == [5, 5]  # no pause after the last attempt
