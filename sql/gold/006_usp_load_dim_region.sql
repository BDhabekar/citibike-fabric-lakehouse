-- sql/gold/006_usp_load_dim_region.sql
-- Task T057. Target: the warehouse wh_gold. Run sql/gold/001 first (table dim.region).
--
-- gold.usp_load_dim_region rebuilds dim.region from silver region (docs/data-contracts.md
-- section 5): every region in the feed (ADR-037), plus the unknown member ('-1', 'Unknown').
--
-- Points to say about it:
--   * A dimension of a few rows is rebuilt whole: delete every row and insert silver plus
--     the unknown member inside one transaction (ADR-017), so a reader sees the old table
--     or the new one, never half of it, and a rerun leaves the same rows.
--   * Silver is read through sp_executesql (ADR-033): the deployment pipeline builds wh_gold
--     as a SQL project, and the build rejects a static reference to a lakehouse table.
--   * The unknown member is what fact.trip points at when a trip's start station has no
--     version (start_region_id '-1'), so a join from the fact never loses a row.
--   * Errors: 50130 silver region is empty (a dimension is never emptied by a load).
--
-- CREATE OR ALTER must be the first statement of its batch, so this file has no
-- wrong-warehouse guard. Run it in a query tab opened from wh_gold.

CREATE OR ALTER PROCEDURE gold.usp_load_dim_region
AS
BEGIN
    SET NOCOUNT ON;

    DECLARE @silver int, @rows int;
    EXEC sp_executesql N'SELECT @n = COUNT(*) FROM lh_silver.dbo.region;', N'@n int OUTPUT', @n = @silver OUTPUT;
    IF @silver = 0
        THROW 50130, N'lh_silver.dbo.region is empty; run nb_silver_region first. dim.region is left as it was.', 1;

    BEGIN TRY
        BEGIN TRAN;

        DELETE FROM dim.region;

        EXEC sp_executesql N'
        INSERT INTO dim.region (region_id, region_name)
        SELECT r.region_id, r.region_name
          FROM lh_silver.dbo.region AS r;';

        INSERT INTO dim.region (region_id, region_name) VALUES ('-1', 'Unknown');

        SELECT @rows = COUNT(*) FROM dim.region;
        COMMIT TRAN;
    END TRY
    BEGIN CATCH
        IF @@TRANCOUNT > 0
            ROLLBACK TRAN;
        THROW;
    END CATCH;

    SELECT @rows AS rows_written;
END;
