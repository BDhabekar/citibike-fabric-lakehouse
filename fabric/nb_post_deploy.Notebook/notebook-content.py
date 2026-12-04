# Fabric notebook source

# METADATA ********************

# META {
# META   "kernel_info": {
# META     "name": "synapse_pyspark"
# META   }
# META }

# MARKDOWN ********************

# # nb_post_deploy
# 
# **Purpose.** The workspace side of a fresh stage after every deployment (ADR-014, ADR-034). First it points every warehouse activity of this workspace's data pipelines at this workspace's own `wh_gold` (a deployment keeps the source stage's SQL endpoint). Then it creates the folders `lh_bronze` needs if they are missing, and checks that the seed file is there and readable. Run it by hand once after each deploy (Run all), then run `pl_post_deploy`, which runs it again as its first step (`docs/runbooks/release.md`).
# 
# **Inputs.** `lh_bronze`, which the first code cell makes the session's default lakehouse by name (ADR-032). The workspace's pipelines and warehouses, read by name from the Fabric REST API, so no id is stored in Git. Parameter `run_id`.
# 
# **Outputs.** Pipeline definitions updated in place where an endpoint was wrong (none in dev). The folders `Files/bronze/<source_id>` for the five sources, `Files/seed` and `Files/_checkpoints` (created only when missing; nothing is deleted or overwritten). Exit JSON per `docs/conventions.md` §6: `rows_read` = seed rows, `rows_written` = folders created, `message` = what was rebound. A missing or wrong seed file raises with the fix in the message, so `pl_post_deploy` fails before it seeds anything.
# 
# **Built in** T078.


# CELL ********************

# MAGIC %%configure
# MAGIC {"defaultLakehouse": {"name": "lh_bronze"}}

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# PARAMETERS CELL ********************

run_id = "manual"

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

%run nb_lib_common

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

import base64
import json
import time

import requests

NOTEBOOK = "nb_post_deploy"
FABRIC_API = "https://api.fabric.microsoft.com/v1"

# docs/data-contracts.md section 1: one landing folder per source, the seed folder and the checkpoints.
FOLDERS = (
    *(f"Files/bronze/{source_id}" for source_id in (*LANDING_SOURCES, "trips")),
    "Files/seed",
    "Files/_checkpoints",
)
SEED_FILE = "Files/seed/wmo_weather_codes.csv"
SEED_HEADER = "weather_code,description,category"
SEED_FIX = (
    "Upload seed/wmo_weather_codes.csv from the repo into Files/seed of this stage's lh_bronze "
    "(docs/runbooks/release.md), then run pl_post_deploy again."
)


def fabric_call(method, path, body=None):
    """Call the Fabric REST API as the signed-in user; wait for a long-running operation; return its JSON."""
    headers = {"Authorization": f"Bearer {notebookutils.credentials.getToken('pbi')}"}
    response = requests.request(method, f"{FABRIC_API}/{path}", headers=headers, json=body, timeout=60)
    if response.status_code == 202:
        location = response.headers["Location"]
        for _ in range(90):
            time.sleep(int(response.headers.get("Retry-After", 2)))
            state = requests.get(location, headers=headers, timeout=60)
            status = state.json().get("status")
            if status == "Succeeded":
                result = requests.get(f"{location}/result", headers=headers, timeout=60)
                return result.json() if result.status_code == 200 and result.content else {}
            if status in ("Failed", "Cancelled"):
                raise RuntimeError(f"{method} {path} ended {status}: {state.text[:300]}")
        raise TimeoutError(f"{method} {path} still running after 3 minutes")
    if response.status_code >= 400:
        raise RuntimeError(f"{method} {path} returned {response.status_code}: {response.text[:300]}")
    return response.json() if response.content else {}


def list_all(path):
    """Every row of a paged Fabric list call."""
    rows, page = [], fabric_call("GET", path)
    rows += page.get("value", [])
    while page.get("continuationToken"):
        page = fabric_call("GET", f"{path}{'&' if '?' in path else '?'}continuationToken={page['continuationToken']}")
        rows += page.get("value", [])
    return rows


def rebind_pipelines():
    """ADR-034: give each data pipeline of this workspace this workspace's warehouse endpoints; return what changed."""
    workspace = notebookutils.runtime.context["currentWorkspaceId"]
    endpoints = {w["id"]: w["properties"]["connectionString"] for w in list_all(f"workspaces/{workspace}/warehouses")}
    rebound = []
    for item in list_all(f"workspaces/{workspace}/items?type=DataPipeline"):
        parts = fabric_call("POST", f"workspaces/{workspace}/items/{item['id']}/getDefinition")["definition"]["parts"]
        files = {p["path"]: base64.b64decode(p["payload"]).decode("utf-8") for p in parts}
        content = json.loads(files["pipeline-content.json"])
        changed = rebind_warehouse_endpoints(content, workspace, endpoints)
        if changed:
            files["pipeline-content.json"] = json.dumps(content, indent=2)
            body = {"definition": {"parts": [
                {"path": path, "payload": base64.b64encode(text.encode("utf-8")).decode("ascii"), "payloadType": "InlineBase64"}
                for path, text in files.items()
            ]}}
            fabric_call("POST", f"workspaces/{workspace}/items/{item['id']}/updateDefinition", body)
            rebound.append(f"{item['displayName']} {changed}")
    return rebound


def ensure_folders():
    """Create each folder in FOLDERS that is missing; return the ones created. Safe to run again."""
    created = []
    for folder in FOLDERS:
        if not notebookutils.fs.exists(folder):
            notebookutils.fs.mkdirs(folder)
            created.append(folder)
    return created


def check_seed():
    """Return the seed file's data rows; raise with the fix when it is missing, has the wrong header or no rows."""
    if not notebookutils.fs.exists(SEED_FILE):
        raise FileNotFoundError(f"seed file missing: {SEED_FILE} is not in lh_bronze. {SEED_FIX}")
    lines = notebookutils.fs.head(SEED_FILE, 1024).splitlines()
    header = lines[0].lstrip("﻿").strip() if lines else ""
    if header != SEED_HEADER:
        raise ValueError(f"seed file {SEED_FILE} starts {header!r}, expected {SEED_HEADER!r}. {SEED_FIX}")
    rows = spark.read.option("header", True).csv(SEED_FILE).count()
    if rows == 0:
        raise ValueError(f"seed file {SEED_FILE} has a header and no rows. {SEED_FIX}")
    return rows


def main():
    rebound = rebind_pipelines()
    print("warehouse endpoints rebound:", ", ".join(rebound) or "none")
    created = ensure_folders()
    seed_rows = check_seed()
    message = (
        f"endpoints rebound: {', '.join(rebound) or 'none'}; "
        f"folders created {len(created)} of {len(FOLDERS)}; seed rows {seed_rows}"
    )
    return exit_payload(NOTEBOOK, run_id, seed_rows, len(created), 0, message=message)


result = main()

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }

# CELL ********************

notebookutils.notebook.exit(result)

# METADATA ********************

# META {
# META   "language": "python",
# META   "language_group": "synapse_pyspark"
# META }
