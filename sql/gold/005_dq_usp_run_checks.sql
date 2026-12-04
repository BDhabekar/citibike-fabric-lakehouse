-- sql/gold/005_dq_usp_run_checks.sql
-- Task T062. Target: the warehouse wh_gold. Run sql/ctl/001, sql/gold/001 to 003 first.
--
-- dq.usp_run_checks runs the gold checks for one scope, writes one ctl.dq_result row per
-- check, returns those rows, and ends with THROW when an error-severity check failed
-- (docs/data-contracts.md section 5, ADR-017's loads are what it checks).
--
-- Scope 'daily' (pass B, the weather slice):
--   * weather_hour_reconciles_with_silver (error, 0%): over the hours dim.weather_hour
--     holds (its first to its last hour_utc), every silver hour is in gold and every gold
--     hour is in silver. rows_checked is the silver hours in that range; rows_failed is
--     the hours missing from gold plus the gold hours silver does not have.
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
--     means fail_pct <= threshold_pct, the same rule as nb_lib_common.apply_rules (T032).
--   * The silver counts run through sp_executesql (ADR-033, T077): the deployment pipeline
--     builds wh_gold as a SQL project, and the build rejects a static reference to a
--     lakehouse table. They land in three variables, and the INSERT uses those.
--   * The rows are written before the THROW, so a failed run still leaves its evidence in
--     ctl.dq_result and rpt.v_pipeline_health counts it.
--   * Errors: 50120 @run_id missing, 50121 unknown scope, 50122 an error check failed; the
--     50122 message lists each failed check with its counts.
--
-- CREATE OR ALTER must be the first statement of its batch, so this file has no
-- wrong-warehouse guard. Run it in a query tab opened from wh_gold.

CREATE OR ALTER PROCEDURE dq.usp_run_checks
    @run_id  varchar(64),
    @scope   varchar(20)
AS
BEGIN
    SET NOCOUNT ON;

    IF @run_id IS NULL OR LEN(LTRIM(RTRIM(@run_id))) = 0
        THROW 50120, N'@run_id is required.', 1;
    IF @scope IS NULL OR @scope NOT IN ('daily')
        THROW 50121, N'@scope must be daily (monthly comes with T065).', 1;

    DECLARE @checked_at datetime2(6) = CAST(SYSUTCDATETIME() AS datetime2(6));
    DECLARE @first_hour datetime2(6);
    DECLARE @last_hour  datetime2(6);

    SELECT @first_hour = MIN(hour_utc), @last_hour = MAX(hour_utc)
      FROM dim.weather_hour;

    -- Silver is counted in one dynamic batch (ADR-033): hours in gold's range, those hours
    -- missing from gold, and gold hours silver does not have.
    DECLARE @silver_in_range int, @missing_in_gold int, @extra_in_gold int;
    DECLARE @silver_counts nvarchar(max) = N'
        SELECT @silver_in_range = COUNT(*)
          FROM lh_silver.dbo.weather_hourly AS s
         WHERE s.hour_utc BETWEEN @first_hour AND @last_hour;
        SELECT @missing_in_gold = COUNT(*)
          FROM lh_silver.dbo.weather_hourly AS s
         WHERE s.hour_utc BETWEEN @first_hour AND @last_hour
           AND NOT EXISTS (SELECT 1 FROM dim.weather_hour AS g
                            WHERE g.hour_utc = s.hour_utc);
        SELECT @extra_in_gold = COUNT(*)
          FROM dim.weather_hour AS g
         WHERE NOT EXISTS (SELECT 1 FROM lh_silver.dbo.weather_hourly AS s
                            WHERE s.hour_utc = g.hour_utc);';

    EXEC sp_executesql @silver_counts,
         N'@first_hour datetime2(6), @last_hour datetime2(6), @silver_in_range int OUTPUT, @missing_in_gold int OUTPUT, @extra_in_gold int OUTPUT',
         @first_hour = @first_hour, @last_hour = @last_hour,
         @silver_in_range = @silver_in_range OUTPUT,
         @missing_in_gold = @missing_in_gold OUTPUT,
         @extra_in_gold = @extra_in_gold OUTPUT;

    -- weather_hour_reconciles_with_silver
    INSERT INTO ctl.dq_result
        (run_id, layer, table_name, rule_name, severity, rows_checked, rows_failed,
         fail_pct, threshold_pct, passed, checked_at_utc)
    SELECT @run_id, 'gold', 'dim.weather_hour', 'weather_hour_reconciles_with_silver', 'error',
           c.rows_checked, c.rows_failed,
           CASE WHEN c.rows_checked = 0 THEN 0
                ELSE CAST(100.0 * c.rows_failed / c.rows_checked AS decimal(9,4)) END,
           0,
           CASE WHEN c.rows_failed = 0 THEN 1 ELSE 0 END,
           @checked_at
      FROM (SELECT @silver_in_range                    AS rows_checked,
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
        THROW 50122, @message, 1;
    END;
END;
