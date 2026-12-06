CREATE   PROCEDURE sec.usp_remove_region_analyst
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

GO