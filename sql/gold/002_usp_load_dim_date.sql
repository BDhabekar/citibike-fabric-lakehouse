-- sql/gold/002_usp_load_dim_date.sql
-- Task T055. Target: the warehouse wh_gold. Run sql/gold/001 first (table dim.[date]).
--
-- gold.usp_load_dim_date fills dim.[date] with one row per calendar date from
-- 2026-01-01 to 2027-12-31 (docs/data-contracts.md section 5): 730 rows.
--
-- Points to say about it:
--   * The dates come from a numbers list 0 to 999, a cross join of three 0-to-9 VALUES
--     lists, because the Warehouse has no recursive CTEs (same pattern as
--     ctl.usp_weather_windows, T021). Date n is the first date plus n days; only the
--     days inside the range are kept.
--   * day_of_week is 1 for Monday whatever the session's DATEFIRST: 1900-01-01 was a
--     Monday, so the days since then, modulo 7, plus 1, count from Monday.
--   * Month and day names come from CHOOSE, not DATENAME, so they do not depend on
--     the session language.
--   * iso_week is DATEPART(iso_week, ...): weeks start on Monday and week 1 holds the
--     year's first Thursday, so 2027-01-01 (a Friday) is week 53 of 2026.
--   * The load follows ADR-017 and docs/conventions.md section 5: delete the window,
--     insert it, check the count, inside one transaction. The window here is the whole
--     table, so a second run deletes 730 rows and inserts the same 730.
--   * Error 50101: the insert did not give one row per day; the transaction is rolled
--     back and the table keeps what it had.
--
-- CREATE OR ALTER must be the first statement of its batch, so this file has no
-- wrong-warehouse guard. Run it in a query tab opened from wh_gold.

CREATE OR ALTER PROCEDURE gold.usp_load_dim_date
AS
BEGIN
    SET NOCOUNT ON;

    DECLARE @from_date date = '2026-01-01';
    DECLARE @to_date   date = '2027-12-31';
    DECLARE @expected  int  = DATEDIFF(day, @from_date, @to_date) + 1;
    DECLARE @rows      int;

    BEGIN TRY
        BEGIN TRAN;

        DELETE FROM dim.[date];

        WITH digits AS (
            SELECT d FROM (VALUES (0), (1), (2), (3), (4), (5), (6), (7), (8), (9)) AS v(d)
        ),
        numbers AS (
            SELECT ones.d + 10 * tens.d + 100 * hundreds.d AS n
              FROM digits AS ones
             CROSS JOIN digits AS tens
             CROSS JOIN digits AS hundreds
        ),
        days AS (
            SELECT DATEADD(day, n, @from_date) AS d
              FROM numbers
             WHERE n < @expected
        ),
        named AS (
            SELECT d,
                   CAST(DATEDIFF(day, CAST('19000101' AS date), d) % 7 + 1 AS smallint) AS dow
              FROM days
        )
        INSERT INTO dim.[date]
            (date_key, [date], [year], [quarter], [month], month_name, day_of_month,
             day_of_week, day_name, iso_week, is_weekend, month_start)
        SELECT YEAR(d) * 10000 + MONTH(d) * 100 + DAY(d),
               d,
               CAST(YEAR(d) AS smallint),
               CAST(DATEPART(quarter, d) AS smallint),
               CAST(MONTH(d) AS smallint),
               CHOOSE(MONTH(d), 'January', 'February', 'March', 'April', 'May', 'June',
                      'July', 'August', 'September', 'October', 'November', 'December'),
               CAST(DAY(d) AS smallint),
               dow,
               CHOOSE(dow, 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'),
               CAST(DATEPART(iso_week, d) AS smallint),
               CAST(CASE WHEN dow >= 6 THEN 1 ELSE 0 END AS bit),
               DATEFROMPARTS(YEAR(d), MONTH(d), 1)
          FROM named;

        SET @rows = @@ROWCOUNT;
        IF @rows <> @expected
            THROW 50101, N'dim.date: the insert did not give one row per day; nothing was changed.', 1;

        COMMIT TRAN;
    END TRY
    BEGIN CATCH
        IF @@TRANCOUNT > 0
            ROLLBACK TRAN;
        THROW;
    END CATCH;

    SELECT @rows AS rows_written;
END;
