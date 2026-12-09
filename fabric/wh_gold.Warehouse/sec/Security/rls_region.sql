CREATE SECURITY POLICY [sec].[rls_region]
    ADD FILTER PREDICATE [sec].[fn_region_predicate]([start_region_id]) ON [fact].[trip],
    ADD FILTER PREDICATE [sec].[fn_region_predicate]([region_id]) ON [fact].[station_hour]
    WITH (STATE = ON);


GO