-- sql/security/001_security.sql
-- Task T072. Target: the warehouse wh_gold, in every stage (dev, test, prod).
--
-- The access model of ADR-013 in T-SQL: a database role for regional analysts, what that role may
-- read, row-level security by region on fact.trip and (version 1.1, T060) fact.station_hour, a mask on ride_id and a column DENY on the exact
-- trip times. Who is in the role, and for which region, is set per stage with
-- sec.usp_enrol_region_analyst (sql/security/002_sec_procedures.sql), never in this file, because
-- the repo is public and user names differ per stage.
--
-- Why a script and not the database project: Microsoft's "Source control with Warehouse" page says
-- table data and SQL security features are not part of the SQL database project, and its deployment
-- page says permissions are not promoted between stages. So this script is run in each stage after
-- a deployment (docs/runbooks/release.md), and it is safe to run again: every step checks first or
-- is a CREATE OR ALTER.
--
-- Points to say about it:
--   * Grants go to a role, not to a person. Adding or removing an analyst is one procedure call;
--     the grants never change.
--   * The predicate lets through anyone with CONTROL on the database (workspace Admin, Member,
--     Contributor; the identity the pipelines run as). Found in T072 (Dec 6, 2026): for the
--     workspace Admin IS_ROLEMEMBER('db_owner') returns 0 while HAS_PERMS_BY_NAME(..., 'CONTROL')
--     returns 1, and Microsoft's page says RLS filters db_owner too. Without that branch the
--     DELETE inside gold.usp_load_fact_trip would see no rows and a reload would double the month.
--   * Everyone else sees only the regions mapped to their user name in sec.user_region. The
--     warehouse collation is case-sensitive (docs/conventions.md section 5), so names are stored
--     and compared in lower case.
--   * Masking needs no code in the reports: a user without UNMASK gets 'xxxx' for ride_id.
--     CONTROL includes UNMASK, so the admin and the pipelines see real values.
--   * Column DENY wins over any GRANT, so the exact start and end times stay hidden even if a
--     wider grant is added later. Views in rpt still use them (ownership chaining), which is the
--     point: analysts get counts by hour and day, not seconds.
--   * Direct Lake on SQL falls back to DirectQuery for a table with RLS (Microsoft's RLS page).
--
-- Batches are separated by GO lines: CREATE OR ALTER FUNCTION must start its batch, and a function
-- bound to a security policy cannot be altered, so the policy is dropped, the function replaced and
-- the policy created again. In the query editor, run one batch at a time.
-- Errors: 50001 wrong warehouse.

IF DB_NAME() <> N'wh_gold' THROW 50001, N'Run sql/security/001_security.sql in wh_gold.', 1;

IF NOT EXISTS (SELECT 1 FROM sys.database_principals WHERE name = N'region_analyst' AND type = 'R')
    EXEC (N'CREATE ROLE region_analyst;');

-- What the role may read: the dimensions and the report views whole, the trip fact without its
-- exact times and the load run id.
GRANT SELECT ON SCHEMA::dim TO region_analyst;
GRANT SELECT ON SCHEMA::rpt TO region_analyst;
GRANT SELECT ON OBJECT::fact.trip
    (ride_id, trip_date_key, start_hour_utc, start_hour_local, start_station_version_key,
     end_station_version_key, start_region_id, rideable_type, member_type, duration_sec,
     is_round_trip, has_end_station, trip_month)
    TO region_analyst;
DENY SELECT ON OBJECT::fact.trip (started_at_utc, ended_at_utc) TO region_analyst;
-- fact.station_hour (T060, version 1.1): hourly counts, nothing that follows a person, so the whole
-- row but the load run id. Rows are filtered by region like trips.
IF OBJECT_ID(N'fact.station_hour') IS NOT NULL
    GRANT SELECT ON OBJECT::fact.station_hour
        (station_id, station_version_key, region_id, hour_utc, date_key_local, hour_of_day_local,
         is_weekday, samples, avg_bikes_available, min_bikes_available, avg_docks_available,
         minutes_empty, minutes_full, minutes_not_renting)
        TO region_analyst;

-- Mask ride_id (default() shows 'xxxx' for text).
IF NOT EXISTS (SELECT 1 FROM sys.masked_columns WHERE object_id = OBJECT_ID(N'fact.trip') AND name = N'ride_id')
    ALTER TABLE fact.trip ALTER COLUMN ride_id ADD MASKED WITH (FUNCTION = 'default()');

DROP SECURITY POLICY IF EXISTS sec.rls_region;
GO

CREATE OR ALTER FUNCTION sec.fn_region_predicate (@region_id varchar(20))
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

CREATE SECURITY POLICY sec.rls_region
    ADD FILTER PREDICATE sec.fn_region_predicate(start_region_id) ON fact.trip,
    ADD FILTER PREDICATE sec.fn_region_predicate(region_id) ON fact.station_hour
    WITH (STATE = ON);
GO

-- Check: the role, its permissions, the mask and the policy.
SELECT pr.name AS grantee, pe.state_desc, pe.permission_name, pe.class_desc,
       CASE pe.class_desc WHEN 'SCHEMA' THEN SCHEMA_NAME(pe.major_id)
                         ELSE OBJECT_SCHEMA_NAME(pe.major_id) + N'.' + OBJECT_NAME(pe.major_id) END AS securable,
       COL_NAME(pe.major_id, pe.minor_id) AS column_name
  FROM sys.database_permissions AS pe
  JOIN sys.database_principals AS pr ON pr.principal_id = pe.grantee_principal_id
 WHERE pr.name = N'region_analyst'
 ORDER BY pe.state_desc, securable, column_name;
SELECT OBJECT_SCHEMA_NAME(object_id) + N'.' + OBJECT_NAME(object_id) AS table_name, name, masking_function
  FROM sys.masked_columns;
SELECT p.name AS policy_name, p.is_enabled, OBJECT_SCHEMA_NAME(pr.target_object_id) + N'.' + OBJECT_NAME(pr.target_object_id) AS target, pr.predicate_definition
  FROM sys.security_policies AS p
  JOIN sys.security_predicates AS pr ON pr.object_id = p.object_id;
