-- sql/gold/003_usp_load_dim_weather_hour.sql
-- Task T058. Target: the warehouse wh_gold. Run sql/gold/001 first (table dim.weather_hour).
--
-- gold.usp_load_dim_weather_hour copies one window of silver weather_hourly into
-- dim.weather_hour (docs/data-contracts.md section 5): every column but lineage, plus
-- date_key_local, hour_of_day_local and is_wet_hour.
--
-- Points to say about it:
--   * The window is half open: @from_utc <= hour_utc < @to_utc. Two windows that meet,
--     such as a day and the next day, never load the same hour twice.
--   * Silver is read by its three-part name, lh_silver.dbo.weather_hourly, through the
--     lakehouse's SQL analytics endpoint (ADR-004, spike T018). The endpoint can lag the
--     Delta table by a few seconds to minutes after a silver write.
--   * That read runs through sp_executesql (ADR-033, T077): the deployment pipeline builds
--     wh_gold as a SQL project, and the build rejects a static reference to a lakehouse
--     table. A wrong silver column name now fails when the procedure runs, not at build.
--   * date_key_local and hour_of_day_local come from hour_local, the New York wall-clock
--     time silver already computed (ADR-009), so the warehouse does no time-zone math.
--   * is_wet_hour is precipitation_mm >= 0.2. An hour with no precipitation value is not
--     wet (the column is NOT NULL).
--   * The load follows ADR-017 and docs/conventions.md section 5: delete the window and
--     insert it from silver inside one transaction, so a reload of the same window
--     leaves the same rows.
--   * Errors: 50110 a parameter is missing, 50111 the window is empty or reversed.
--
-- CREATE OR ALTER must be the first statement of its batch, so this file has no
-- wrong-warehouse guard. Run it in a query tab opened from wh_gold.

CREATE OR ALTER PROCEDURE gold.usp_load_dim_weather_hour
    @from_utc  datetime2(6),
    @to_utc    datetime2(6)
AS
BEGIN
    SET NOCOUNT ON;

    IF @from_utc IS NULL OR @to_utc IS NULL
        THROW 50110, N'@from_utc and @to_utc are required.', 1;
    IF @from_utc >= @to_utc
        THROW 50111, N'@from_utc must be before @to_utc.', 1;

    DECLARE @rows int;

    BEGIN TRY
        BEGIN TRAN;

        DELETE FROM dim.weather_hour
         WHERE hour_utc >= @from_utc
           AND hour_utc <  @to_utc;

        DECLARE @load nvarchar(max) = N'
        INSERT INTO dim.weather_hour
            (hour_utc, hour_local, temperature_c, apparent_temperature_c, relative_humidity_pct,
             precipitation_mm, rain_mm, snowfall_cm, cloud_cover_pct, wind_speed_kmh, weather_code,
             data_kind, source_priority, generated_at_utc,
             date_key_local, hour_of_day_local, is_wet_hour)
        SELECT w.hour_utc,
               w.hour_local,
               w.temperature_c,
               w.apparent_temperature_c,
               w.relative_humidity_pct,
               w.precipitation_mm,
               w.rain_mm,
               w.snowfall_cm,
               w.cloud_cover_pct,
               w.wind_speed_kmh,
               w.weather_code,
               w.data_kind,
               w.source_priority,
               w.generated_at_utc,
               YEAR(w.hour_local) * 10000 + MONTH(w.hour_local) * 100 + DAY(w.hour_local),
               CAST(DATEPART(hour, w.hour_local) AS smallint),
               CAST(CASE WHEN w.precipitation_mm >= 0.2 THEN 1 ELSE 0 END AS bit)
          FROM lh_silver.dbo.weather_hourly AS w
         WHERE w.hour_utc >= @from_utc
           AND w.hour_utc <  @to_utc;
        SET @rows_out = @@ROWCOUNT;';

        EXEC sp_executesql @load,
             N'@from_utc datetime2(6), @to_utc datetime2(6), @rows_out int OUTPUT',
             @from_utc = @from_utc, @to_utc = @to_utc, @rows_out = @rows OUTPUT;

        COMMIT TRAN;
    END TRY
    BEGIN CATCH
        IF @@TRANCOUNT > 0
            ROLLBACK TRAN;
        THROW;
    END CATCH;

    SELECT @rows AS rows_written;
END;
