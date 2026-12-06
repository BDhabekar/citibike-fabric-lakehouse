CREATE   FUNCTION sec.fn_region_predicate (@region_id varchar(20))
RETURNS TABLE
WITH SCHEMABINDING
AS
RETURN
    SELECT 1 AS is_allowed
     WHERE HAS_PERMS_BY_NAME(DB_NAME(), 'DATABASE', 'CONTROL') = 1
        OR EXISTS (SELECT 1
                     FROM sec.user_region AS ur
                    WHERE ur.user_principal_name = LOWER(USER_NAME())
                      AND ur.region_id = @region_id);

GO