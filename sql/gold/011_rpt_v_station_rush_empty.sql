-- sql/gold/011_rpt_v_station_rush_empty.sql
-- Task T060 (version 1.1, ADR-029). Target: the warehouse wh_gold.
--
-- rpt.v_station_rush_empty: one row per station (docs/data-contracts.md section 5): the weekday
-- rush-hour minutes it sat empty over the last 14 days of data, the rush-hour minutes observed, the
-- share empty, and its rank within its region (1 = emptiest).
--
-- Points to say about it:
--   * Rush hour is the same definition as the live alert (kql/004, fn_rush_hour_empty_15m):
--     weekdays, 07:00-10:00 and 16:00-19:00 New York time, read from hour_of_day_local, which
--     silver computed once (ADR-009).
--   * "Last 14 days of data" counts back from the newest hour in fact.station_hour, not from
--     today, so the view still answers when the stream was paused (dev keeps it paused to save
--     capacity).
--   * One row per station: the name and region come from its current version in dim.station, so a
--     renamed or moved station shows under today's name and region (the fact's own region when the
--     station has no current version).
--   * Row-level security on fact.station_hour (sec.rls_region) applies through the view: an
--     analyst ranks only the stations of their region.
--
-- CREATE OR ALTER VIEW must start its batch (one view per file, T061).

CREATE OR ALTER VIEW rpt.v_station_rush_empty
AS
WITH last_hour AS (
    SELECT MAX(hour_utc) AS newest FROM fact.station_hour
),
rush AS (
    SELECT f.station_id,
           MAX(f.region_id)                     AS fact_region_id,
           SUM(CAST(f.minutes_empty AS bigint)) AS rush_minutes_empty,
           SUM(CAST(f.samples AS bigint))       AS rush_minutes_observed,
           COUNT_BIG(*)                         AS rush_hours
      FROM fact.station_hour AS f
     CROSS JOIN last_hour AS l
     WHERE f.is_weekday = 1
       AND ((f.hour_of_day_local >= 7 AND f.hour_of_day_local < 10)
         OR (f.hour_of_day_local >= 16 AND f.hour_of_day_local < 19))
       AND f.hour_utc > DATEADD(day, -14, l.newest)
     GROUP BY f.station_id
)
SELECT r.station_id,
       COALESCE(s.station_name, N'(unknown station)')                    AS station_name,
       COALESCE(s.region_id, r.fact_region_id)                           AS region_id,
       COALESCE(g.region_name, N'Unknown')                               AS region_name,
       r.rush_hours,
       r.rush_minutes_observed,
       r.rush_minutes_empty,
       CAST(100.0 * r.rush_minutes_empty / NULLIF(r.rush_minutes_observed, 0) AS decimal(5,2)) AS pct_empty,
       RANK() OVER (PARTITION BY COALESCE(s.region_id, r.fact_region_id) ORDER BY r.rush_minutes_empty DESC)              AS rank_in_region
  FROM rush AS r
  LEFT JOIN dim.station AS s
    ON s.station_id = r.station_id
   AND s.is_current = 1
   AND s.station_version_key <> -1
  LEFT JOIN dim.region AS g
    ON g.region_id = COALESCE(s.region_id, r.fact_region_id);
