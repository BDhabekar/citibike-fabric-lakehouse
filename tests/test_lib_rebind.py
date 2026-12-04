"""Tests for rebind_warehouse_endpoints in nb_lib_common (ADR-034, T078).

A Fabric deployment pipeline rebinds a warehouse activity's workspaceId and artifactId to the target stage but keeps
the source stage's SQL endpoint. The function gives each warehouse activity of this workspace its own warehouse's
endpoint. These tests use made-up ids and endpoints only.
"""
import copy

import pytest

TEST_WS = "11111111-2222-3333-4444-555555555555"
OTHER_WS = "99999999-8888-7777-6666-555555555555"
ZERO_WS = "00000000-0000-0000-0000-000000000000"
WH = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
SOURCE_ENDPOINT = "source-stage.datawarehouse.example"
TEST_ENDPOINT = "test-stage.datawarehouse.example"


def warehouse_activity(name, workspace_id=TEST_WS, artifact_id=WH, endpoint=SOURCE_ENDPOINT):
    return {
        "name": name,
        "type": "SqlServerStoredProcedure",
        "linkedService": {
            "name": "wh_gold",
            "properties": {
                "type": "DataWarehouse",
                "typeProperties": {"artifactId": artifact_id, "endpoint": endpoint, "workspaceId": workspace_id},
            },
        },
    }


def pipeline(*activities):
    return {"properties": {"activities": list(activities)}}


def endpoint_of(activity):
    return activity["linkedService"]["properties"]["typeProperties"]["endpoint"]


def test_deployed_activity_gets_its_own_stage_endpoint(nb_lib_common):
    content = pipeline(warehouse_activity("sp_run_start"), warehouse_activity("sp_run_end"))
    assert nb_lib_common.rebind_warehouse_endpoints(content, TEST_WS, {WH: TEST_ENDPOINT}) == 2
    assert [endpoint_of(a) for a in content["properties"]["activities"]] == [TEST_ENDPOINT, TEST_ENDPOINT]


def test_second_run_changes_nothing(nb_lib_common):
    content = pipeline(warehouse_activity("sp_run_start"))
    nb_lib_common.rebind_warehouse_endpoints(content, TEST_WS, {WH: TEST_ENDPOINT})
    before = copy.deepcopy(content)
    assert nb_lib_common.rebind_warehouse_endpoints(content, TEST_WS, {WH: TEST_ENDPOINT}) == 0
    assert content == before


def test_activity_already_right_is_not_counted(nb_lib_common):
    content = pipeline(warehouse_activity("sp_a", endpoint=TEST_ENDPOINT), warehouse_activity("sp_b"))
    assert nb_lib_common.rebind_warehouse_endpoints(content, TEST_WS, {WH: TEST_ENDPOINT}) == 1


def test_git_placeholder_workspace_counts_as_this_workspace(nb_lib_common):
    content = pipeline(warehouse_activity("sp_run_start", workspace_id=ZERO_WS))
    assert nb_lib_common.rebind_warehouse_endpoints(content, TEST_WS, {WH: TEST_ENDPOINT}) == 1


def test_activity_on_another_workspace_is_left_alone(nb_lib_common):
    content = pipeline(warehouse_activity("sp_elsewhere", workspace_id=OTHER_WS, artifact_id="unknown-id"))
    before = copy.deepcopy(content)
    assert nb_lib_common.rebind_warehouse_endpoints(content, TEST_WS, {WH: TEST_ENDPOINT}) == 0
    assert content == before


def test_ids_compare_without_case(nb_lib_common):
    content = pipeline(warehouse_activity("sp_run_start", workspace_id=TEST_WS.upper(), artifact_id=WH.upper()))
    assert nb_lib_common.rebind_warehouse_endpoints(content, TEST_WS, {WH: TEST_ENDPOINT}) == 1


def test_nested_activities_are_found(nb_lib_common):
    inner = warehouse_activity("sp_inside_foreach")
    content = pipeline({"name": "fe_months", "type": "ForEach", "typeProperties": {"activities": [inner]}})
    assert nb_lib_common.rebind_warehouse_endpoints(content, TEST_WS, {WH: TEST_ENDPOINT}) == 1
    assert endpoint_of(inner) == TEST_ENDPOINT


def test_other_linked_services_are_left_alone(nb_lib_common):
    lakehouse = {
        "name": "cp_weather_archive",
        "linkedService": {"properties": {"type": "Lakehouse", "typeProperties": {"artifactId": "lh", "workspaceId": TEST_WS}}},
    }
    content = pipeline(lakehouse)
    before = copy.deepcopy(content)
    assert nb_lib_common.rebind_warehouse_endpoints(content, TEST_WS, {WH: TEST_ENDPOINT}) == 0
    assert content == before


def test_unknown_warehouse_in_this_workspace_raises(nb_lib_common):
    content = pipeline(warehouse_activity("sp_run_start", artifact_id="ffffffff-0000-0000-0000-000000000000"))
    with pytest.raises(ValueError, match="sp_run_start"):
        nb_lib_common.rebind_warehouse_endpoints(content, TEST_WS, {WH: TEST_ENDPOINT})


@pytest.mark.parametrize(
    "args",
    [
        ("not a dict", TEST_WS, {WH: TEST_ENDPOINT}),
        ({}, "", {WH: TEST_ENDPOINT}),
        ({}, None, {WH: TEST_ENDPOINT}),
        ({}, TEST_WS, [WH]),
    ],
)
def test_bad_arguments_raise(nb_lib_common, args):
    with pytest.raises(ValueError):
        nb_lib_common.rebind_warehouse_endpoints(*args)
