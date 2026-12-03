CREATE TABLE [dim].[region] (
    [region_id]   VARCHAR (20)  NOT NULL,
    [region_name] VARCHAR (100) NOT NULL
);


GO

ALTER TABLE [dim].[region]
    ADD CONSTRAINT [pk_dim_region] PRIMARY KEY NONCLUSTERED ([region_id] ASC) NOT ENFORCED;


GO