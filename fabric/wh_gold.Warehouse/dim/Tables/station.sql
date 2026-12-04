CREATE TABLE [dim].[station] (
    [station_version_key] BIGINT        NOT NULL,
    [station_id]          VARCHAR (64)  NOT NULL,
    [short_name]          VARCHAR (64)  NULL,
    [station_name]        VARCHAR (200) NOT NULL,
    [region_id]           VARCHAR (20)  NULL,
    [capacity]            INT           NULL,
    [latitude]            FLOAT (53)    NOT NULL,
    [longitude]           FLOAT (53)    NOT NULL,
    [valid_from_utc]      DATETIME2 (6) NOT NULL,
    [valid_to_utc]        DATETIME2 (6) NOT NULL,
    [is_current]          BIT           NOT NULL
);


GO

ALTER TABLE [dim].[station]
    ADD CONSTRAINT [pk_dim_station] PRIMARY KEY NONCLUSTERED ([station_version_key] ASC) NOT ENFORCED;


GO