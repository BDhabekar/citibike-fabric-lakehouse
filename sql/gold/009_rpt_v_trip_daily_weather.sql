-- sql/gold/009_rpt_v_trip_daily_weather.sql
-- Task T059 (moved from T061 by ADR-029). Target: the warehouse wh_gold.
--
-- rpt.v_trip_daily_weather: one row per local date with trips (docs/data-contracts.md section 5):
-- trips, member trips, casual trips, average duration in minutes, and that day's weather from
-- dim.weather_hour (average temperature, total precipitation, wet hours).
--
-- Points to say about it:
--   * Both sides are aggregated to the day before the join, on the local date key, so a day's
--     24 weather hours never multiply its trips.
--   * The weather side is a LEFT JOIN: a day with trips but no weather loaded yet still shows.
--   * Row-level security on fact.trip (T072) applies through the view: an analyst sees counts for
--     the regions mapped to them.
--
-- CREATE OR ALTER VIEW must start its batch (one view per file, T061).

CREATE OR ALTER VIEW rpt.v_trip_daily_weather
AS
SELECT d.[date]                                   AS trip_date_local,
       t.trip_date_key,
       t.trips,
       t.member_trips,
       t.casual_trips,
       t.avg_duration_min,
       w.avg_temperature_c,
       w.precipitation_mm,
       w.wet_hours
  FROM (SELECT trip_date_key,
               COUNT_BIG(*)                                              AS trips,
               SUM(CASE WHEN member_type = 'member' THEN 1 ELSE 0 END)   AS member_trips,
               SUM(CASE WHEN member_type = 'casual' THEN 1 ELSE 0 END)   AS casual_trips,
               CAST(AVG(CAST(duration_sec AS float)) / 60.0 AS decimal(9,2)) AS avg_duration_min
          FROM fact.trip
         GROUP BY trip_date_key) AS t
  LEFT JOIN dim.[date] AS d
    ON d.date_key = t.trip_date_key
  LEFT JOIN (SELECT date_key_local,
                    CAST(AVG(temperature_c) AS decimal(9,2))     AS avg_temperature_c,
                    CAST(SUM(precipitation_mm) AS decimal(9,2))  AS precipitation_mm,
                    SUM(CAST(is_wet_hour AS int))                AS wet_hours
               FROM dim.weather_hour
              GROUP BY date_key_local) AS w
    ON w.date_key_local = t.trip_date_key;
