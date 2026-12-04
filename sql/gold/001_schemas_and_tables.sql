-- sql/gold/001_schemas_and_tables.sql
-- Task T054. Target: the warehouse wh_gold. Run sql/ctl/001 first (schema ctl).
--
-- Creates the schemas dim, fact, rpt, dq, sec and gold, and every table in
-- docs/data-contracts.md section 5 outside ctl. Views, procedures, the row-level
-- security function and policy come with their own tasks (T055 onwards).
--
-- Safe to run again: a schema or table that exists is left alone and never dropped,
-- because a drop-and-create re-run would erase loaded rows (docs/conventions.md section 5).
-- One batch with no GO lines.
--
-- Choices the contract leaves open (decided in T054):
--   * Spark double -> float, long -> bigint, boolean -> bit, timestamp -> datetime2(6),
--     string -> varchar sized to the data (Microsoft Learn "Data types in Fabric Data
--     Warehouse": no nvarchar, datetime2 to 6 digits).
--   * One primary key per table, NONCLUSTERED NOT ENFORCED, on the contract's grain.
--     Uniqueness is proved by dq.usp_run_checks, not by the engine.
--   * NOT NULL on keys, lookups and the columns silver declares not null; measures the
--     source can miss stay nullable.
--   * dim.weather_code and fact.station_hour are version 1.1 (ADR-029): created now,
--     loaded later, so the database project holds the whole model from the start.

IF DB_NAME() <> N'wh_gold'
    THROW 50001, N'Wrong item. Run this script in the warehouse wh_gold.', 1;

IF NOT EXISTS (SELECT 1 FROM sys.schemas WHERE name = N'dim')  EXEC sp_executesql N'CREATE SCHEMA dim';
IF NOT EXISTS (SELECT 1 FROM sys.schemas WHERE name = N'fact') EXEC sp_executesql N'CREATE SCHEMA fact';
IF NOT EXISTS (SELECT 1 FROM sys.schemas WHERE name = N'rpt')  EXEC sp_executesql N'CREATE SCHEMA rpt';
IF NOT EXISTS (SELECT 1 FROM sys.schemas WHERE name = N'dq')   EXEC sp_executesql N'CREATE SCHEMA dq';
IF NOT EXISTS (SELECT 1 FROM sys.schemas WHERE name = N'sec')  EXEC sp_executesql N'CREATE SCHEMA sec';
IF NOT EXISTS (SELECT 1 FROM sys.schemas WHERE name = N'gold') EXEC sp_executesql N'CREATE SCHEMA gold';

-- One row per calendar date, 2026-01-01 to 2027-12-31 (loaded by gold.usp_load_dim_date).
IF NOT EXISTS (SELECT 1 FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_SCHEMA = N'dim' AND TABLE_NAME = N'date')
BEGIN
    CREATE TABLE dim.[date]
    (
        date_key      int          NOT NULL,  -- yyyymmdd
        [date]        date         NOT NULL,
        [year]        smallint     NOT NULL,
        [quarter]     smallint     NOT NULL,
        [month]       smallint     NOT NULL,
        month_name    varchar(10)  NOT NULL,
        day_of_month  smallint     NOT NULL,
        day_of_week   smallint     NOT NULL,  -- 1 = Monday
        day_name      varchar(10)  NOT NULL,
        iso_week      smallint     NOT NULL,
        is_weekend    bit          NOT NULL,
        month_start   date         NOT NULL
    );
    ALTER TABLE dim.[date] ADD CONSTRAINT pk_dim_date PRIMARY KEY NONCLUSTERED (date_key) NOT ENFORCED;
END;

-- One row per WMO weather code. Version 1.1 (T056, df_weather_codes).
IF NOT EXISTS (SELECT 1 FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_SCHEMA = N'dim' AND TABLE_NAME = N'weather_code')
BEGIN
    CREATE TABLE dim.weather_code
    (
        weather_code  int           NOT NULL,
        description   varchar(100)  NOT NULL,
        category      varchar(30)   NOT NULL  -- clear | cloudy | fog | drizzle | rain | snow | thunderstorm
    );
    ALTER TABLE dim.weather_code ADD CONSTRAINT pk_dim_weather_code PRIMARY KEY NONCLUSTERED (weather_code) NOT ENFORCED;
END;

-- One row per UTC hour: silver weather_hourly without lineage, plus local keys.
IF NOT EXISTS (SELECT 1 FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_SCHEMA = N'dim' AND TABLE_NAME = N'weather_hour')
BEGIN
    CREATE TABLE dim.weather_hour
    (
        hour_utc                 datetime2(6)  NOT NULL,
        hour_local               datetime2(6)  NOT NULL,  -- New York local
        temperature_c            float         NULL,
        apparent_temperature_c   float         NULL,
        relative_humidity_pct    int           NULL,
        precipitation_mm         float         NULL,
        rain_mm                  float         NULL,
        snowfall_cm              float         NULL,
        cloud_cover_pct          int           NULL,
        wind_speed_kmh           float         NULL,
        weather_code             int           NULL,
        data_kind                varchar(10)   NOT NULL,  -- archive | forecast
        source_priority          int           NOT NULL,  -- 1 archive, 2 forecast
        generated_at_utc         datetime2(6)  NOT NULL,
        date_key_local           int           NOT NULL,
        hour_of_day_local        smallint      NOT NULL,
        is_wet_hour              bit           NOT NULL   -- precipitation_mm >= 0.2
    );
    ALTER TABLE dim.weather_hour ADD CONSTRAINT pk_dim_weather_hour PRIMARY KEY NONCLUSTERED (hour_utc) NOT ENFORCED;
END;

-- One row per region, plus the unknown member ('-1', 'Unknown').
IF NOT EXISTS (SELECT 1 FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_SCHEMA = N'dim' AND TABLE_NAME = N'region')
BEGIN
    CREATE TABLE dim.region
    (
        region_id    varchar(20)   NOT NULL,
        region_name  varchar(100)  NOT NULL
    );
    ALTER TABLE dim.region ADD CONSTRAINT pk_dim_region PRIMARY KEY NONCLUSTERED (region_id) NOT ENFORCED;
END;

-- One row per station version: silver station_scd2 without attr_hash and lineage,
-- plus the unknown member station_version_key = -1.
IF NOT EXISTS (SELECT 1 FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_SCHEMA = N'dim' AND TABLE_NAME = N'station')
BEGIN
    CREATE TABLE dim.station
    (
        station_version_key  bigint        NOT NULL,  -- xxhash64(station_id, valid_from_utc), ADR-010
        station_id           varchar(64)   NOT NULL,
        short_name           varchar(64)   NULL,      -- the id trip files use
        station_name         varchar(200)  NOT NULL,
        region_id            varchar(20)   NULL,
        capacity             int           NULL,
        latitude             float         NOT NULL,
        longitude            float         NOT NULL,
        valid_from_utc       datetime2(6)  NOT NULL,  -- 1900-01-01 for a first version (ADR-028)
        valid_to_utc         datetime2(6)  NOT NULL,  -- 9999-12-31 while current
        is_current           bit           NOT NULL
    );
    ALTER TABLE dim.station ADD CONSTRAINT pk_dim_station PRIMARY KEY NONCLUSTERED (station_version_key) NOT ENFORCED;
END;

-- One row per ride.
IF NOT EXISTS (SELECT 1 FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_SCHEMA = N'fact' AND TABLE_NAME = N'trip')
BEGIN
    CREATE TABLE fact.trip
    (
        ride_id                    varchar(40)   NOT NULL,
        trip_date_key              int           NOT NULL,  -- local date
        start_hour_utc             datetime2(6)  NOT NULL,
        start_hour_local           smallint      NOT NULL,
        start_station_version_key  bigint        NOT NULL,  -- -1 when no version matches
        end_station_version_key    bigint        NOT NULL,
        start_region_id            varchar(20)   NOT NULL,
        rideable_type              varchar(20)   NOT NULL,
        member_type                varchar(10)   NOT NULL,  -- member | casual
        duration_sec               int           NOT NULL,
        is_round_trip              bit           NOT NULL,
        has_end_station            bit           NOT NULL,
        started_at_utc             datetime2(6)  NOT NULL,
        ended_at_utc               datetime2(6)  NOT NULL,
        trip_month                 char(6)       NOT NULL,  -- YYYYMM
        load_run_id                varchar(64)   NOT NULL
    );
    ALTER TABLE fact.trip ADD CONSTRAINT pk_fact_trip PRIMARY KEY NONCLUSTERED (ride_id) NOT ENFORCED;
END;

-- One row per station per UTC hour. Version 1.1 (T060).
IF NOT EXISTS (SELECT 1 FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_SCHEMA = N'fact' AND TABLE_NAME = N'station_hour')
BEGIN
    CREATE TABLE fact.station_hour
    (
        station_id           varchar(64)    NOT NULL,
        station_version_key  bigint         NOT NULL,
        region_id            varchar(20)    NOT NULL,
        hour_utc             datetime2(6)   NOT NULL,
        date_key_local       int            NOT NULL,
        hour_of_day_local    smallint       NOT NULL,
        is_weekday           bit            NOT NULL,
        samples              int            NOT NULL,
        avg_bikes_available  decimal(9,2)   NULL,
        min_bikes_available  int            NULL,
        avg_docks_available  decimal(9,2)   NULL,
        minutes_empty        int            NULL,
        minutes_full         int            NULL,
        minutes_not_renting  int            NULL,
        load_run_id          varchar(64)    NOT NULL
    );
    ALTER TABLE fact.station_hour ADD CONSTRAINT pk_fact_station_hour PRIMARY KEY NONCLUSTERED (station_id, hour_utc) NOT ENFORCED;
END;

-- Which regions each user may see (row-level security, T071 and T072).
IF NOT EXISTS (SELECT 1 FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_SCHEMA = N'sec' AND TABLE_NAME = N'user_region')
BEGIN
    CREATE TABLE sec.user_region
    (
        user_principal_name  varchar(256)  NOT NULL,
        region_id            varchar(20)   NOT NULL
    );
    ALTER TABLE sec.user_region ADD CONSTRAINT pk_sec_user_region PRIMARY KEY NONCLUSTERED (user_principal_name, region_id) NOT ENFORCED;
END;

-- Check: the eight tables and the six schemas.
SELECT s.name AS schema_name, t.name AS table_name,
       (SELECT COUNT(*) FROM sys.columns AS c WHERE c.object_id = t.object_id) AS columns
  FROM sys.tables AS t JOIN sys.schemas AS s ON s.schema_id = t.schema_id
 WHERE s.name IN (N'dim', N'fact', N'sec')
 ORDER BY s.name, t.name;
