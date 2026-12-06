-- sql/security/002_sec_procedures.sql
-- Task T072. Target: the warehouse wh_gold, in every stage. Run sql/security/001_security.sql first.
--
-- sec.usp_enrol_region_analyst @user_principal_name, @region_id
--     puts a user in the role region_analyst and maps them to one region (row-level security).
-- sec.usp_remove_region_analyst @user_principal_name
--     takes the user out of the role and removes every region mapping (T080 moves the analyst from
--     dev to prod with these two calls).
--
-- Points to say about it:
--   * The user name is a parameter, typed when the call is made in a stage, so no real sign-in name
--     is ever stored in the public repo (docs/environments.md section 1).
--   * Names are stored in lower case because the warehouse collation is case-sensitive and the
--     predicate compares LOWER(USER_NAME()).
--   * The region must exist in dim.region, so a typo cannot create a mapping that silently shows
--     nothing.
--   * ALTER ROLE needs a name it can quote, so it runs through sp_executesql with QUOTENAME.
--   * Both procedures can be run again: the enrol call skips what already exists, the remove call
--     removes what is there.
-- Errors: 50150 blank user name, 50151 region not in dim.region.
--
-- Two CREATE OR ALTER PROCEDURE statements, each starting its batch (GO between them). The
-- procedures are schema objects, so Fabric commits them to the warehouse's database project and
-- deployment carries them; the role, grants and policy of 001 are not carried.

CREATE OR ALTER PROCEDURE sec.usp_enrol_region_analyst
    @user_principal_name varchar(256),
    @region_id           varchar(20)
AS
BEGIN
    SET NOCOUNT ON;
    DECLARE @upn varchar(256) = LOWER(LTRIM(RTRIM(@user_principal_name)));
    DECLARE @sql nvarchar(400);

    IF @upn IS NULL OR @upn = ''
        THROW 50150, N'sec.usp_enrol_region_analyst: @user_principal_name is blank.', 1;
    IF NOT EXISTS (SELECT 1 FROM dim.region WHERE region_id = @region_id)
        THROW 50151, N'sec.usp_enrol_region_analyst: @region_id is not in dim.region.', 1;

    IF NOT EXISTS (SELECT 1
                     FROM sys.database_role_members AS rm
                     JOIN sys.database_principals AS r ON r.principal_id = rm.role_principal_id
                     JOIN sys.database_principals AS m ON m.principal_id = rm.member_principal_id
                    WHERE r.name = N'region_analyst' AND LOWER(m.name) = @upn)
    BEGIN
        SET @sql = N'ALTER ROLE region_analyst ADD MEMBER ' + QUOTENAME(@upn) + N';';
        EXEC sp_executesql @sql;
    END;

    IF NOT EXISTS (SELECT 1 FROM sec.user_region WHERE user_principal_name = @upn AND region_id = @region_id)
        INSERT INTO sec.user_region (user_principal_name, region_id) VALUES (@upn, @region_id);

    SELECT user_principal_name, region_id FROM sec.user_region WHERE user_principal_name = @upn;
END;
GO

CREATE OR ALTER PROCEDURE sec.usp_remove_region_analyst
    @user_principal_name varchar(256)
AS
BEGIN
    SET NOCOUNT ON;
    DECLARE @upn varchar(256) = LOWER(LTRIM(RTRIM(@user_principal_name)));
    DECLARE @member sysname, @sql nvarchar(400);

    IF @upn IS NULL OR @upn = ''
        THROW 50150, N'sec.usp_remove_region_analyst: @user_principal_name is blank.', 1;

    DELETE FROM sec.user_region WHERE user_principal_name = @upn;

    SELECT @member = m.name
      FROM sys.database_role_members AS rm
      JOIN sys.database_principals AS r ON r.principal_id = rm.role_principal_id
      JOIN sys.database_principals AS m ON m.principal_id = rm.member_principal_id
     WHERE r.name = N'region_analyst' AND LOWER(m.name) = @upn;

    IF @member IS NOT NULL
    BEGIN
        SET @sql = N'ALTER ROLE region_analyst DROP MEMBER ' + QUOTENAME(@member) + N';';
        EXEC sp_executesql @sql;
    END;

    SELECT COUNT(*) AS mappings_left FROM sec.user_region WHERE user_principal_name = @upn;
END;
