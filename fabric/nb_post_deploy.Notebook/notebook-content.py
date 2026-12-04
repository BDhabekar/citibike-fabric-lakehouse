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
# **Purpose.** The file side of a fresh stage, run by `pl_post_deploy` after every deployment (ADR-014): create the folders `lh_bronze` needs if they are missing, then check that the seed file is there and readable. Deployment moves items but no data, so a new test or prod `lh_bronze` arrives with an empty Files area.
# 
# **Inputs.** `lh_bronze`, which the first code cell makes the session's default lakehouse by name (ADR-032). Parameter `run_id`.
# 
# **Outputs.** The folders `Files/bronze/<source_id>` for the five sources, `Files/seed` and `Files/_checkpoints` (created only when missing; nothing is deleted or overwritten). Exit JSON per `docs/conventions.md` §6: `rows_read` = seed rows, `rows_written` = folders created. A missing or wrong seed file raises with the fix in the message, so `pl_post_deploy` fails before it seeds anything.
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

NOTEBOOK = "nb_post_deploy"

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
    created = ensure_folders()
    seed_rows = check_seed()
    message = f"folders created {len(created)} of {len(FOLDERS)}; seed rows {seed_rows}"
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
