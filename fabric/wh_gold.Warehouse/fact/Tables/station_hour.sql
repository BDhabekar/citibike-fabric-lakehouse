CREATE TABLE [fact].[station_hour] (
    [station_id]          VARCHAR (64)   NOT NULL,
    [station_version_key] BIGINT         NOT NULL,
    [region_id]           VARCHAR (20)   NOT NULL,
    [hour_utc]            DATETIME2 (6)  NOT NULL,
    [date_key_local]      INT            NOT NULL,
    [hour_of_day_local]   SMALLINT       NOT NULL,
    [is_weekday]          BIT            NOT NULL,
    [samples]             INT            NOT NULL,
    [avg_bikes_available] DECIMAL (9, 2) NULL,
    [min_bikes_available] INT            NULL,
    [avg_docks_available] DECIMAL (9, 2) NULL,
    [minutes_empty]       INT            NULL,
    [minutes_full]        INT            NULL,
    [minutes_not_renting] INT            NULL,
    [load_run_id]         VARCHAR (64)   NOT NULL
);


GO

ALTER TABLE [fact].[station_hour]
    ADD CONSTRAINT [pk_fact_station_hour] PRIMARY KEY NONCLUSTERED ([station_id] ASC, [hour_utc] ASC) NOT ENFORCED;


GO