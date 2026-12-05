-- sql/gold/005_dq_usp_run_checks.sql
-- Task T062, window and empty-window guard T090 (ADR-036). Target: the warehouse wh_gold.
-- Run sql/ctl/001, sql/gold/001 to 003 first.
--
-- dq.usp_run_checks runs the gold checks for one scope, writes one ctl.dq_result row per
-- check, returns those rows, and ends with THROW when an error-severity check failed
-- (docs/data-contracts.md section 5, ADR-017's loads are what it checks).
--
-- Scope 'daily' (pass B, the weather slice):
--   * weather_hour_reconciles_with_silver (error, 0%): over the window, every silver hour
--     is in gold, and every gold hour (any hour) is in silver. The window is the one the
--     run loaded, @from_utc <= hour_utc < @to_utc, which pl_daily passes (T090); called
--     without it, the window is gold's own first to last hour, as in T062. rows_checked is
--     the silver hours in the window; rows_failed is the window's hours missing from gold
--     plus the gold hours silver does not have.
--     Empty-window guard (T090, ADR-036): when the window holds no silver hour while
--     lh_silver.dbo.weather_hourly holds rows, the check fails (passed 0 with 0 of 0 rows)
--     and the 50122 message names the window and silver's row count. Prod's first pl_daily
--     on Dec 5, 2026 copied 0 hours and passed 0 against 0, because the SQL analytics
--     endpoint did not yet serve the new silver table's rows. The same guard also fails a
--     run whose weather has stopped arriving for longer than the window.
--   * weather_hour_key_unique (error, 0%): hour_utc appears once in dim.weather_hour.
--   * date_key_unique (error, 0%): date_key appears once in dim.date.
-- Scope 'monthly' and the station checks come with T065 (pass C); the station-hour checks
-- with T060 (version 1.1).
--
-- Points to say about it:
--   * Every check is one INSERT ... SELECT into ctl.dq_result stamped with the same
--     checked_at_utc, so this call's rows are found again by run_id and that timestamp.
--     No temp table is needed.
--   * fail_pct is rows_failed / rows_checked x 100 (0 when nothing was checked); passed
--     means fail_pct <= threshold_pct, the same rule as nb_lib_common.apply_rules (T032),
--     except the empty-window case above, which fails with 0 of 0.
--   * The silver counts run through sp_executesql (ADR-033, T077): the deployment pipeline
--     builds wh_gold as a SQL project, and the build rejects a static reference to a
--     lakehouse table. They land in OUTPUT variables, and the INSERT uses those.
--   * The window parameters default to NULL, so a stage still on the T062 pipeline (two
--     parameters) keeps working until its next deploy.
--   * The rows are written before the THROW, so a failed run still leaves its evidence in
--     ctl.dq_result and rpt.v_pipeline_health counts it.
--   * Errors: 50120 @run_id missing, 50121 unknown scope, 50122 an error check failed (the
--     message lists each failed check with its counts), 50123 only one window end given,
--     50124 the window is empty or reversed.
--
-- CREATE OR ALTER must be the first statement of its batch, so this file has no
-- wrong-warehouse guard. Run it in a query tab opened from wh_gold.

CREATE OR ALTER PROCEDURE dq.usp_run_checks
    @run_id    varchar(64),
    @scope     varchar(20),
    @from_utc  datetime2(6) = NULL,
    @to_utc    datetime2(6) = NULL
AS
BEGIN
    SET NOCOUNT ON;

    IF @run_id IS NULL OR LEN(LTRIM(RTRIM(@run_id))) = 0
        THROW 50120, N'@run_id is required.', 1;
    IF @scope IS NULL OR @scope NOT IN ('daily')
        THROW 50121, N'@scope must be daily (monthly comes with T065).', 1;
    IF (@from_utc IS NULL AND @to_utc IS NOT NULL) OR (@from_utc IS NOT NULL AND @to_utc IS NULL)
        THROW 50123, N'@from_utc and @to_utc go together: give both or neither.', 1;
    IF @from_utc >= @to_utc
        THROW 50124, N'@from_utc must be before @to_utc.', 1;

    DECLARE @checked_at datetime2(6) = CAST(SYSUTCDATETIME() AS datetime2(6));
    DECLARE @window_from datetime2(6) = @from_utc;
    DECLARE @window_to   datetime2(6) = @to_utc;

    -- No window given: gold's own hours, first to last, as a half-open window.
    IF @window_from IS NULL
        SELECT @window_from = MIN(hour_utc), @window_to = DATEADD(hour, 1, MAX(hour_utc))
          FROM dim.weather_hour;

    -- Silver is counted in one dynamic batch (ADR-033): all its hours, the hours in the
    -- window, those missing from gold, and gold hours silver does not have. A NULL window
    -- (gold empty, no window given) matches no silver hour.
    DECLARE @silver_total int, @silver_in_window int, @missing_in_gold int, @extra_in_gold int;
    DECLARE @silver_counts nvarchar(max) = N'
        SELECT @silver_total = COUNT(*)
          FROM lh_silver.dbo.weather_hourly;
        SELECT @silver_in_window = COUNT(*)
          FROM lh_silver.dbo.weather_hourly AS s
         WHERE s.hour_utc >= @window_from
           AND s.hour_utc <  @window_to;
        SELECT @missing_in_gold = COUNT(*)
          FROM lh_silver.dbo.weather_hourly AS s
         WHERE s.hour_utc >= @window_from
           AND s.hour_utc <  @window_to
           AND NOT EXISTS (SELECT 1 FROM dim.weather_hour AS g
                            WHERE g.hour_utc = s.hour_utc);
        SELECT @extra_in_gold = COUNT(*)
          FROM dim.weather_hour AS g
         WHERE NOT EXISTS (SELECT 1 FROM lh_silver.dbo.weather_hourly AS s
                            WHERE s.hour_utc = g.hour_utc);';

    EXEC sp_executesql @silver_counts,
         N'@window_from datetime2(6), @window_to datetime2(6), @silver_total int OUTPUT, @silver_in_window int OUTPUT, @missing_in_gold int OUTPUT, @extra_in_gold int OUTPUT',
         @window_from = @window_from, @window_to = @window_to,
         @silver_total = @silver_total OUTPUT,
         @silver_in_window = @silver_in_window OUTPUT,
         @missing_in_gold = @missing_in_gold OUTPUT,
         @extra_in_gold = @extra_in_gold OUTPUT;

    -- ADR-036: an empty window while silver has rows proves nothing, so it fails.
    DECLARE @empty_window bit = CASE WHEN @silver_in_window = 0 AND @silver_total > 0 THEN 1 ELSE 0 END;

    -- weather_hour_reconciles_with_silver
    INSERT INTO ctl.dq_result
        (run_id, layer, table_name, rule_name, severity, rows_checked, rows_failed,
         fail_pct, threshold_pct, passed, checked_at_utc)
    SELECT @run_id, 'gold', 'dim.weather_hour', 'weather_hour_reconciles_with_silver', 'error',
           c.rows_checked, c.rows_failed,
           CASE WHEN c.rows_checked = 0 THEN 0
                ELSE CAST(100.0 * c.rows_failed / c.rows_checked AS decimal(9,4)) END,
           0,
           CASE WHEN @empty_window = 1 THEN 0
                WHEN c.rows_failed = 0 THEN 1 ELSE 0 END,
           @checked_at
      FROM (SELECT @silver_in_window                   AS rows_checked,
                   @missing_in_gold + @extra_in_gold   AS rows_failed) AS c;

    -- weather_hour_key_unique
    INSERT INTO ctl.dq_result
        (run_id, layer, table_name, rule_name, severity, rows_checked, rows_failed,
         fail_pct, threshold_pct, passed, checked_at_utc)
    SELECT @run_id, 'gold', 'dim.weather_hour', 'weather_hour_key_unique', 'error',
           c.rows_checked, c.rows_failed,
           CASE WHEN c.rows_checked = 0 THEN 0
                ELSE CAST(100.0 * c.rows_failed / c.rows_checked AS decimal(9,4)) END,
           0,
           CASE WHEN c.rows_failed = 0 THEN 1 ELSE 0 END,
           @checked_at
      FROM (SELECT COUNT(*) AS rows_checked, COUNT(*) - COUNT(DISTINCT hour_utc) AS rows_failed
              FROM dim.weather_hour) AS c;

    -- date_key_unique
    INSERT INTO ctl.dq_result
        (run_id, layer, table_name, rule_name, severity, rows_checked, rows_failed,
         fail_pct, threshold_pct, passed, checked_at_utc)
    SELECT @run_id, 'gold', 'dim.date', 'date_key_unique', 'error',
           c.rows_checked, c.rows_failed,
           CASE WHEN c.rows_checked = 0 THEN 0
                ELSE CAST(100.0 * c.rows_failed / c.rows_checked AS decimal(9,4)) END,
           0,
           CASE WHEN c.rows_failed = 0 THEN 1 ELSE 0 END,
           @checked_at
      FROM (SELECT COUNT(*) AS rows_checked, COUNT(*) - COUNT(DISTINCT date_key) AS rows_failed
              FROM dim.[date]) AS c;

    SELECT table_name, rule_name, severity, rows_checked, rows_failed, fail_pct, threshold_pct, passed
      FROM ctl.dq_result
     WHERE run_id = @run_id
       AND checked_at_utc = @checked_at
     ORDER BY table_name, rule_name;

    DECLARE @failed nvarchar(1800);
    SELECT @failed = STRING_AGG(CAST(CONCAT(table_name, '.', rule_name, ': ', rows_failed, ' of ',
                                            rows_checked, ' rows') AS nvarchar(400)), N'; ')
      FROM ctl.dq_result
     WHERE run_id = @run_id
       AND checked_at_utc = @checked_at
       AND severity = 'error'
       AND passed = 0;

    IF @failed IS NOT NULL
    BEGIN
        DECLARE @message nvarchar(2048) = CONCAT(N'data-quality check failed for run ', @run_id, N': ', @failed);
        IF @empty_window = 1
            SET @message = CONCAT(@message,
                N' (silver window ', COALESCE(CONVERT(nvarchar(19), @window_from, 126), N'none, gold is empty'),
                COALESCE(N' to ' + CONVERT(nvarchar(19), @window_to, 126), N''),
                N' UTC holds no hour while lh_silver.dbo.weather_hourly holds ', @silver_total,
                N'; the SQL analytics endpoint may not serve new rows yet, or weather stopped arriving, ADR-036)');
        THROW 50122, @message, 1;
    END;
END;
