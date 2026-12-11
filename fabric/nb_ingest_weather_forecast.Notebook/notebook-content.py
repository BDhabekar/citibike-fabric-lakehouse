# Fabric notebook source

# METADATA ********************

# META {
# META   "kernel_info": {
# META     "name": "synapse_pyspark"
# META   }
# META }

# MARKDOWN ********************

# # nb_ingest_weather_forecast
# 
# **Purpose.** Land one Open-Meteo forecast response for Central Park in bronze, as received: 3 past days and 2 future days, 120 hours. The forecast fills the days the archive has not reached yet; silver lets an archive hour always win (ADR-018).
# 
# **Inputs.** The forecast URL, coordinates and hourly variables from `vl_citibike` through `get_config()`, so no URL or coordinate is typed here. Parameter `run_id` (the pipeline passes `@pipeline().RunId`; a hand run gets `manual-<yyyyMMddHHmmss>`).
# 
# **Outputs.** `Files/bronze/weather_forecast/ingest_date=YYYY-MM-DD/run_id=<run_id>/weather_forecast_<yyyyMMddHHmmss>.json` in `lh_bronze` (`docs/data-contracts.md` §1), never overwritten. `nb_bronze_load_json` loads it into `bronze_weather`. Exit JSON per `docs/conventions.md` §6: `rows_written` = hours in the response, `message` = attempts used.
# 
# **Built in** T027 (version 1.1, ADR-029).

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

from datetime import datetime, timezone

import requests

NOTEBOOK = "nb_ingest_weather_forecast"
SOURCE_ID = "weather_forecast"
PAST_DAYS = 3
FORECAST_DAYS = 2
EXPECTED_HOURS = (PAST_DAYS + FORECAST_DAYS) * 24


def forecast_params(config):
    """The request of docs/sources.md §2: the archive's location, variables and GMT, plus the day window."""
    return {
        "latitude": config["weather_latitude"],
        "longitude": config["weather_longitude"],
        "hourly": config["weather_hourly_vars"],
        "timezone": "GMT",
        "past_days": PAST_DAYS,
        "forecast_days": FORECAST_DAYS,
    }


def main(run_id):
    now = datetime.now(timezone.utc)
    stamp = now.strftime("%Y%m%d%H%M%S")
    if run_id == "manual":
        run_id = f"manual-{stamp}"
    config = get_config()
    with requests.Session() as session:
        data, attempts, text = http_get_json(session, config["weather_forecast_url"], forecast_params(config))
    hours = open_meteo_hours(data)
    if hours != EXPECTED_HOURS:
        raise ValueError(f"forecast returned {hours} hours, expected {EXPECTED_HOURS}")
    path = f"{landing_dir(SOURCE_ID, now.strftime('%Y-%m-%d'), run_id)}/{SOURCE_ID}_{stamp}.json"
    if not notebookutils.fs.put(path, text, False):
        raise RuntimeError(f"could not write {path}")
    last_hour = data["hourly"]["time"][-1]
    return exit_payload(NOTEBOOK, run_id, hours, hours, 0, watermark=last_hour,
                        message=f"attempts={attempts}; {path}")


result = main(run_id)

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
