-- sql/gold/008_usp_load_fact_trip.sql
-- Task T059. Target: the warehouse wh_gold. Run sql/gold/001, 006 and 007 first.
--
-- gold.usp_load_fact_trip loads one month of silver trips into fact.trip (docs/data-contracts.md
-- section 5): one row per ride, with the start and end station versions looked up "as of" the
-- ride's start time.
--
-- Points to say about it:
--   * The "as of" lookup: a station version matches when its short_name is the trip's station id
--     and started_at_utc falls in [valid_from_utc, valid_to_utc). Because a station's first version
--     opens at 1900-01-01 (ADR-028), trips older than the first snapshot still find it.
--   * No match gives the unknown member -1 (and start region '-1'), so the fact never loses a ride.
--   * Two stations can carry the same short_name at once (a replaced dock); the join would then
--     double a ride. ROW_NUMBER per ride keeps one: the current version first, then the lower key,
--     so the pick is the same on every load.
--   * start_region_id comes from the start station's version and is copied onto the fact, so the
--     row-level security predicate needs no join (ADR-013).
--   * trip_date_key is the local date (yyyymmdd), the key of dim.date.
--   * Delete the month and insert it in one transaction (ADR-017): a reload leaves the same rows.
--   * Silver is read through sp_executesql (ADR-033).
--   * Errors: 50140 @trip_month is not YYYYMM, 50141 silver has no trips for the month.
--
-- CREATE OR ALTER must be the first statement of its batch. Run it in a query tab opened from wh_gold.

CREATE OR ALTER PROCEDURE gold.usp_load_fact_trip
    @trip_month  char(6),
    @run_id      varchar(64) = 'manual'
AS
BEGIN
    SET NOCOUNT ON;

    IF @trip_month IS NULL OR @trip_month NOT LIKE '[0-9][0-9][0-9][0-9][0-1][0-9]'
       OR CAST(RIGHT(@trip_month, 2) AS int) NOT BETWEEN 1 AND 12
        THROW 50140, N'@trip_month must be YYYYMM with a month 01-12.', 1;

    DECLARE @silver int, @rows int;
    EXEC sp_executesql N'SELECT @n = COUNT(*) FROM lh_silver.dbo.trips WHERE trip_month = @m;',
         N'@m char(6), @n int OUTPUT', @m = @trip_month, @n = @silver OUTPUT;
    IF @silver = 0
        THROW 50141, N'lh_silver.dbo.trips has no rows for @trip_month; run nb_silver_trips first.', 1;

    BEGIN TRY
        BEGIN TRAN;

        DELETE FROM fact.trip WHERE trip_month = @trip_month;

        DECLARE @load nvarchar(max) = N'
        INSERT INTO fact.trip
            (ride_id, trip_date_key, start_hour_utc, start_hour_local, start_station_version_key,
             end_station_version_key, start_region_id, rideable_type, member_type, duration_sec,
             is_round_trip, has_end_station, started_at_utc, ended_at_utc, trip_month, load_run_id)
        SELECT x.ride_id,
               YEAR(x.trip_date_local) * 10000 + MONTH(x.trip_date_local) * 100 + DAY(x.trip_date_local),
               x.start_hour_utc,
               CAST(x.start_hour_local AS smallint),
               COALESCE(x.start_key, -1),
               COALESCE(x.end_key, -1),
               COALESCE(x.start_region, ''-1''),
               x.rideable_type,
               x.member_type,
               x.duration_sec,
               CAST(CASE WHEN x.is_round_trip = 1 THEN 1 ELSE 0 END AS bit),
               CAST(CASE WHEN x.has_end_station = 1 THEN 1 ELSE 0 END AS bit),
               x.started_at_utc,
               x.ended_at_utc,
               x.trip_month,
               @run_id
          FROM (
                SELECT t.*,
                       ss.station_version_key AS start_key,
                       ss.region_id           AS start_region,
                       es.station_version_key AS end_key,
                       ROW_NUMBER() OVER (PARTITION BY t.ride_id
                                          ORDER BY ss.is_current DESC, ss.station_version_key,
                                                   es.is_current DESC, es.station_version_key) AS pick
                  FROM lh_silver.dbo.trips AS t
                  LEFT JOIN dim.station AS ss
                    ON ss.short_name = t.start_station_short_name
                   AND t.started_at_utc >= ss.valid_from_utc
                   AND t.started_at_utc <  ss.valid_to_utc
                   AND ss.station_version_key <> -1
                  LEFT JOIN dim.station AS es
                    ON es.short_name = t.end_station_short_name
                   AND t.started_at_utc >= es.valid_from_utc
                   AND t.started_at_utc <  es.valid_to_utc
                   AND es.station_version_key <> -1
                 WHERE t.trip_month = @m
               ) AS x
         WHERE x.pick = 1;
        SET @rows_out = @@ROWCOUNT;';

        EXEC sp_executesql @load, N'@m char(6), @run_id varchar(64), @rows_out int OUTPUT',
             @m = @trip_month, @run_id = @run_id, @rows_out = @rows OUTPUT;

        COMMIT TRAN;
    END TRY
    BEGIN CATCH
        IF @@TRANCOUNT > 0
            ROLLBACK TRAN;
        THROW;
    END CATCH;

    SELECT @rows AS rows_written;
END;
