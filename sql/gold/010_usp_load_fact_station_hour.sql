-- sql/gold/010_usp_load_fact_station_hour.sql
-- Task T060 (version 1.1, ADR-029). Target: the warehouse wh_gold. Run sql/gold/001, 002 and 007 first.
--
-- gold.usp_load_fact_station_hour copies one window of silver station_status_hourly into
-- fact.station_hour (docs/data-contracts.md section 5): one row per station per UTC hour, with the
-- station version that was current in that hour, its region, and the local date and hour keys.
--
-- Points to say about it:
--   * The window is half open, @from_utc <= hour_utc < @to_utc, like the weather load (T058), so two
--     windows that meet never load an hour twice.
--   * The "as of" lookup: a station version matches when its station_id is the silver row's and
--     hour_utc falls in [valid_from_utc, valid_to_utc). Station status speaks GBFS ids, the same ids
--     dim.station keeps in station_id; trips speak short_name instead (T059).
--   * No match gives the unknown member -1 and region '-1', so no station-hour is lost. One match at
--     most can exist, because station_scd2 never has two versions of a station open at once (T039's
--     check station_one_current_version and the non-overlap check); ROW_NUMBER still keeps one, so a
--     broken dimension cannot double a fact row.
--   * region_id is copied onto the fact, so the row-level security predicate needs no join (ADR-013).
--   * date_key_local and hour_of_day_local come from hour_local, which silver computed once (ADR-009);
--     is_weekday is NOT dim.date.is_weekend for that local date.
--   * Delete the window and insert it in one transaction (ADR-017): a reload leaves the same rows.
--   * Silver is read through sp_executesql (ADR-033): the deployment pipeline builds wh_gold as a SQL
--     project, and the build rejects a static reference to a lakehouse table.
--   * Errors: 50150 a window end is missing, 50151 the window is empty or reversed.
--
-- CREATE OR ALTER must be the first statement of its batch. Run it in a query tab opened from wh_gold.

CREATE OR ALTER PROCEDURE gold.usp_load_fact_station_hour
    @from_utc  datetime2(6),
    @to_utc    datetime2(6),
    @run_id    varchar(64) = 'manual'
AS
BEGIN
    SET NOCOUNT ON;

    IF @from_utc IS NULL OR @to_utc IS NULL
        THROW 50150, N'@from_utc and @to_utc are required.', 1;
    IF @from_utc >= @to_utc
        THROW 50151, N'@from_utc must be before @to_utc.', 1;

    DECLARE @rows int;

    BEGIN TRY
        BEGIN TRAN;

        DELETE FROM fact.station_hour
         WHERE hour_utc >= @from_utc
           AND hour_utc <  @to_utc;

        DECLARE @load nvarchar(max) = N'
        INSERT INTO fact.station_hour
            (station_id, station_version_key, region_id, hour_utc, date_key_local, hour_of_day_local,
             is_weekday, samples, avg_bikes_available, min_bikes_available, avg_docks_available,
             minutes_empty, minutes_full, minutes_not_renting, load_run_id)
        SELECT x.station_id,
               COALESCE(x.station_version_key, -1),
               COALESCE(x.region_id, ''-1''),
               x.hour_utc,
               x.date_key_local,
               x.hour_of_day_local,
               CAST(CASE WHEN d.is_weekend = 0 THEN 1 ELSE 0 END AS bit),
               x.samples,
               CAST(x.avg_bikes_available AS decimal(9,2)),
               x.min_bikes_available,
               CAST(x.avg_docks_available AS decimal(9,2)),
               x.minutes_empty,
               x.minutes_full,
               x.minutes_not_renting,
               @run_id
          FROM (
                SELECT h.station_id,
                       h.hour_utc,
                       YEAR(h.hour_local) * 10000 + MONTH(h.hour_local) * 100 + DAY(h.hour_local) AS date_key_local,
                       CAST(DATEPART(hour, h.hour_local) AS smallint) AS hour_of_day_local,
                       h.samples,
                       h.avg_bikes_available,
                       h.min_bikes_available,
                       h.avg_docks_available,
                       h.minutes_empty,
                       h.minutes_full,
                       h.minutes_not_renting,
                       s.station_version_key,
                       s.region_id,
                       ROW_NUMBER() OVER (PARTITION BY h.station_id, h.hour_utc
                                          ORDER BY s.is_current DESC, s.station_version_key) AS pick
                  FROM lh_silver.dbo.station_status_hourly AS h
                  LEFT JOIN dim.station AS s
                    ON s.station_id = h.station_id
                   AND h.hour_utc >= s.valid_from_utc
                   AND h.hour_utc <  s.valid_to_utc
                   AND s.station_version_key <> -1
                 WHERE h.hour_utc >= @from_utc
                   AND h.hour_utc <  @to_utc
               ) AS x
          JOIN dim.[date] AS d
            ON d.date_key = x.date_key_local
         WHERE x.pick = 1;
        SET @rows_out = @@ROWCOUNT;';

        EXEC sp_executesql @load,
             N'@from_utc datetime2(6), @to_utc datetime2(6), @run_id varchar(64), @rows_out int OUTPUT',
             @from_utc = @from_utc, @to_utc = @to_utc, @run_id = @run_id, @rows_out = @rows OUTPUT;

        COMMIT TRAN;
    END TRY
    BEGIN CATCH
        IF @@TRANCOUNT > 0
            ROLLBACK TRAN;
        THROW;
    END CATCH;

    SELECT @rows AS rows_written;
END;
