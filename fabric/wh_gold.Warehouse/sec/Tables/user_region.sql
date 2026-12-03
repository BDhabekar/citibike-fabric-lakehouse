CREATE TABLE [sec].[user_region] (
    [user_principal_name] VARCHAR (256) NOT NULL,
    [region_id]           VARCHAR (20)  NOT NULL
);


GO

ALTER TABLE [sec].[user_region]
    ADD CONSTRAINT [pk_sec_user_region] PRIMARY KEY NONCLUSTERED ([user_principal_name] ASC, [region_id] ASC) NOT ENFORCED;


GO