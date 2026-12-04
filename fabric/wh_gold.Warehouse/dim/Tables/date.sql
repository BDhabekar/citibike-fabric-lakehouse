CREATE TABLE [dim].[date] (
    [date_key]     INT          NOT NULL,
    [date]         DATE         NOT NULL,
    [year]         SMALLINT     NOT NULL,
    [quarter]      SMALLINT     NOT NULL,
    [month]        SMALLINT     NOT NULL,
    [month_name]   VARCHAR (10) NOT NULL,
    [day_of_month] SMALLINT     NOT NULL,
    [day_of_week]  SMALLINT     NOT NULL,
    [day_name]     VARCHAR (10) NOT NULL,
    [iso_week]     SMALLINT     NOT NULL,
    [is_weekend]   BIT          NOT NULL,
    [month_start]  DATE         NOT NULL
);


GO

ALTER TABLE [dim].[date]
    ADD CONSTRAINT [pk_dim_date] PRIMARY KEY NONCLUSTERED ([date_key] ASC) NOT ENFORCED;


GO