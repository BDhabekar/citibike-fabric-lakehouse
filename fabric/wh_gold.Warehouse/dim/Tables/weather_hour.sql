CREATE TABLE [dim].[weather_hour] (
    [hour_utc]               DATETIME2 (6) NOT NULL,
    [hour_local]             DATETIME2 (6) NOT NULL,
    [temperature_c]          FLOAT (53)    NULL,
    [apparent_temperature_c] FLOAT (53)    NULL,
    [relative_humidity_pct]  INT           NULL,
    [precipitation_mm]       FLOAT (53)    NULL,
    [rain_mm]                FLOAT (53)    NULL,
    [snowfall_cm]            FLOAT (53)    NULL,
    [cloud_cover_pct]        INT           NULL,
    [wind_speed_kmh]         FLOAT (53)    NULL,
    [weather_code]           INT           NULL,
    [data_kind]              VARCHAR (10)  NOT NULL,
    [source_priority]        INT           NOT NULL,
    [generated_at_utc]       DATETIME2 (6) NOT NULL,
    [date_key_local]         INT           NOT NULL,
    [hour_of_day_local]      SMALLINT      NOT NULL,
    [is_wet_hour]            BIT           NOT NULL
);


GO

ALTER TABLE [dim].[weather_hour]
    ADD CONSTRAINT [pk_dim_weather_hour] PRIMARY KEY NONCLUSTERED ([hour_utc] ASC) NOT ENFORCED;


GO