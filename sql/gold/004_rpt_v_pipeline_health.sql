-- sql/gold/004_rpt_v_pipeline_health.sql
-- Task T061. Target: the warehouse wh_gold. Run sql/ctl/001 and sql/gold/001 first.
--
-- rpt.v_pipeline_health: one row per pipeline run, built from ctl.run_log (one row per
-- step) and ctl.dq_result (one row per check), for the report's health page and for
-- anyone asking "did last night's load work?" (docs/data-contracts.md section 5).
--
-- Points to say about it:
--   * A run is a run_id. Its steps are rolled up: first start, last end, row counts
--     summed, steps counted.
--   * run_status is failed when any step failed, open when a step started and never
--     ended (still running, or crashed before ctl.usp_run_end), otherwise succeeded.
--     duration_sec is left null while a step is open.
--   * parent_run_id is carried, so a child pipeline's run can be grouped under the
--     daily run that called it (T065).
--   * Checks come from ctl.dq_result by run_id: how many ran, how many failed, and how
--     many of the failures were error severity. A run with no checks shows 0.
--   * error_message is one failed step's message (MAX, so the same one every time),
--     enough to see what broke without opening the log.
--
-- CREATE OR ALTER must be the first statement of its batch, so each view has its own
-- file and no wrong-warehouse guard. Run it in a query tab opened from wh_gold.

CREATE OR ALTER VIEW rpt.v_pipeline_health
AS
WITH runs AS (
    SELECT run_id,
           MIN(parent_run_id)                                    AS parent_run_id,
           MIN(pipeline_name)                                    AS pipeline_name,
           MIN(environment)                                      AS environment,
           MIN(started_at_utc)                                   AS started_at_utc,
           MAX(ended_at_utc)                                     AS ended_at_utc,
           COUNT(*)                                              AS steps,
           SUM(CASE WHEN status = 'failed'  THEN 1 ELSE 0 END)   AS steps_failed,
           SUM(CASE WHEN status = 'started' THEN 1 ELSE 0 END)   AS steps_open,
           SUM(rows_read)                                        AS rows_read,
           SUM(rows_written)                                     AS rows_written,
           SUM(rows_rejected)                                    AS rows_rejected,
           MAX(CASE WHEN status = 'failed' THEN error_message END) AS error_message
      FROM ctl.run_log
     GROUP BY run_id
),
checks AS (
    SELECT run_id,
           COUNT(*)                                                         AS checks,
           SUM(CASE WHEN passed = 0 THEN 1 ELSE 0 END)                      AS checks_failed,
           SUM(CASE WHEN passed = 0 AND severity = 'error' THEN 1 ELSE 0 END) AS error_checks_failed
      FROM ctl.dq_result
     GROUP BY run_id
)
SELECT r.run_id,
       r.parent_run_id,
       r.pipeline_name,
       r.environment,
       CASE WHEN r.steps_failed > 0 THEN 'failed'
            WHEN r.steps_open   > 0 THEN 'open'
            ELSE 'succeeded' END                                      AS run_status,
       r.started_at_utc,
       r.ended_at_utc,
       CASE WHEN r.steps_open = 0
            THEN DATEDIFF(second, r.started_at_utc, r.ended_at_utc) END AS duration_sec,
       r.steps,
       r.steps_failed,
       r.rows_read,
       r.rows_written,
       r.rows_rejected,
       COALESCE(c.checks, 0)                                          AS checks,
       COALESCE(c.checks_failed, 0)                                   AS checks_failed,
       COALESCE(c.error_checks_failed, 0)                             AS error_checks_failed,
       r.error_message
  FROM runs AS r
  LEFT JOIN checks AS c
    ON c.run_id = r.run_id;
