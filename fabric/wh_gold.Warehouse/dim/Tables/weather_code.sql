CREATE TABLE [dim].[weather_code] (
    [weather_code] INT           NOT NULL,
    [description]  VARCHAR (100) NOT NULL,
    [category]     VARCHAR (30)  NOT NULL
);


GO

ALTER TABLE [dim].[weather_code]
    ADD CONSTRAINT [pk_dim_weather_code] PRIMARY KEY NONCLUSTERED ([weather_code] ASC) NOT ENFORCED;


GO