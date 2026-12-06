-- sql/gold/007_usp_load_dim_station.sql
-- Task T057. Target: the warehouse wh_gold. Run sql/gold/001 first (table dim.station).
--
-- gold.usp_load_dim_station rebuilds dim.station from silver station_scd2 (docs/data-contracts.md
-- section 5): every version of every station, all columns but attr_hash and lineage, plus the
-- unknown member station_version_key = -1.
--
-- Points to say about it:
--   * Every version is copied, closed ones included: fact.trip looks a station up "as of" the
--     trip's start time (T059), so it needs the history, not only the current row.
--   * The keys are silver's (xxhash64(station_id, valid_from_utc), ADR-010), so a rebuild gives
--     the same keys and facts loaded earlier still point at the right version.
--   * Whole rebuild in one transaction (ADR-017); silver read through sp_executesql (ADR-033).
--   * The unknown member: station_id '-1', name 'Unknown', region '-1', valid for all time,
--     is_current 1. Coordinates 0 because the columns are NOT NULL; nothing maps it.
--   * Errors: 50131 silver station_scd2 is empty.
--
-- CREATE OR ALTER must be the first statement of its batch, so this file has no
-- wrong-warehouse guard. Run it in a query tab opened from wh_gold.

CREATE OR ALTER PROCEDURE gold.usp_load_dim_station
AS
BEGIN
    SET NOCOUNT ON;

    DECLARE @silver int, @rows int;
    EXEC sp_executesql N'SELECT @n = COUNT(*) FROM lh_silver.dbo.station_scd2;', N'@n int OUTPUT', @n = @silver OUTPUT;
    IF @silver = 0
        THROW 50131, N'lh_silver.dbo.station_scd2 is empty; run nb_silver_station_scd2 first. dim.station is left as it was.', 1;

    BEGIN TRY
        BEGIN TRAN;

        DELETE FROM dim.station;

        EXEC sp_executesql N'
        INSERT INTO dim.station
            (station_version_key, station_id, short_name, station_name, region_id, capacity,
             latitude, longitude, valid_from_utc, valid_to_utc, is_current)
        SELECT s.station_version_key, s.station_id, s.short_name, s.station_name, s.region_id, s.capacity,
               s.latitude, s.longitude, s.valid_from_utc, s.valid_to_utc,
               CAST(CASE WHEN s.is_current = 1 THEN 1 ELSE 0 END AS bit)
          FROM lh_silver.dbo.station_scd2 AS s;';

        INSERT INTO dim.station
            (station_version_key, station_id, short_name, station_name, region_id, capacity,
             latitude, longitude, valid_from_utc, valid_to_utc, is_current)
        VALUES (-1, '-1', NULL, 'Unknown', '-1', NULL, 0, 0,
                CAST('1900-01-01' AS datetime2(6)), CAST('9999-12-31' AS datetime2(6)), 1);

        SELECT @rows = COUNT(*) FROM dim.station;
        COMMIT TRAN;
    END TRY
    BEGIN CATCH
        IF @@TRANCOUNT > 0
            ROLLBACK TRAN;
        THROW;
    END CATCH;

    SELECT @rows AS rows_written;
END;
