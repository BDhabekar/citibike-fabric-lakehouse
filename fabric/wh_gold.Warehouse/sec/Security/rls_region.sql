CREATE SECURITY POLICY [sec].[rls_region]
    ADD FILTER PREDICATE [sec].[fn_region_predicate]([start_region_id]) ON [fact].[trip]
    WITH (STATE = ON);


GO