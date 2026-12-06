CREATE TABLE [fact].[trip] (
    [ride_id]                   VARCHAR (40) MASKED WITH (FUNCTION = 'default()') NOT NULL,
    [trip_date_key]             INT                                               NOT NULL,
    [start_hour_utc]            DATETIME2 (6)                                     NOT NULL,
    [start_hour_local]          SMALLINT                                          NOT NULL,
    [start_station_version_key] BIGINT                                            NOT NULL,
    [end_station_version_key]   BIGINT                                            NOT NULL,
    [start_region_id]           VARCHAR (20)                                      NOT NULL,
    [rideable_type]             VARCHAR (20)                                      NOT NULL,
    [member_type]               VARCHAR (10)                                      NOT NULL,
    [duration_sec]              INT                                               NOT NULL,
    [is_round_trip]             BIT                                               NOT NULL,
    [has_end_station]           BIT                                               NOT NULL,
    [started_at_utc]            DATETIME2 (6)                                     NOT NULL,
    [ended_at_utc]              DATETIME2 (6)                                     NOT NULL,
    [trip_month]                CHAR (6)                                          NOT NULL,
    [load_run_id]               VARCHAR (64)                                      NOT NULL
);


GO

ALTER TABLE [fact].[trip]
    ADD CONSTRAINT [pk_fact_trip] PRIMARY KEY NONCLUSTERED ([ride_id] ASC) NOT ENFORCED;


GO