# EP07 · Security and governance

**Goal.** Least-privilege access at workspace, item, row, column and file level, with items endorsed and organised.
**Done when.** The test analyst sees only their region, cannot see exact trip times or ride ids, and cannot open bronze.

## FT22 · Access model

### US025 · Least privilege, proved with a second user
As a data owner, I want analysts to see only what their job needs, so that trip data cannot be used to follow a person and regions see their own numbers.
- Every control is tested signed in as the analyst, not just configured.

#### T071 · Workspace roles and item permissions
- **Story:** US025
- **ADO:** #126
- **Owner:** Claude builds
- **Estimate:** 30 min
- **Sprint:** 5
- **Depends on:** T007, T054
- **DP-700:** 1.3
- **Status:** done
- **Read first:** docs/environments.md §1, §3; docs/decisions.md ADR-013
**Do**
1. Claude explains the four workspace roles and item sharing, and why the analyst gets item-level Read on the warehouse rather than a workspace role in dev.
2. In `ws-citibike-dev` (security is built and tested in dev, then deployed): share `wh_gold` with the analyst, permission **Read** only (no "Read all data using SQL analytics endpoint" on the lakehouses, no Build).
3. Sign in as the analyst in a private window: `wh_gold` opens; `lh_bronze` and `lh_silver` do not appear.
**Acceptance**
- [x] The analyst sees the warehouse and nothing else in the workspace; screenshot filed.
- [x] `docs/environments.md` updated to say dev holds the test grant until T080 moves it to prod.
**Result:** wh_gold shared as item Read (no extra permission, no mail) in test and prod and, for the build, in dev; signed in as the analyst the catalog lists only the three wh_gold and no lakehouse or other item; the share creates no database user; the dev grant was removed in Manage permissions after the checks (Fabric says up to 2 hours to apply)

#### T072 · GRANTs, row-level security, dynamic data masking and column-level security
- **Story:** US025
- **ADO:** #127
- **Owner:** Claude builds
- **Estimate:** 75 min
- **Sprint:** 5
- **Depends on:** T059, T071
- **DP-700:** 1.3
- **Status:** done
- **Read first:** docs/data-contracts.md §5 (sec), docs/decisions.md ADR-013
**Do**
1. Claude teaches RLS (predicate function plus security policy), DDM and column-level `DENY`, each on a 3-row example, before any statement.
2. Bharat writes, with Claude's skeleton: `sec.user_region` rows (analyst → one region); `sec.fn_region_predicate`; security policy `sec.rls_region` on `fact.trip` (`fact.station_hour` joins the policy in T060, version 1.1); `ALTER TABLE fact.trip ALTER COLUMN ride_id ADD MASKED WITH (FUNCTION = 'default()')`; `DENY SELECT ON fact.trip (started_at_utc, ended_at_utc) TO [analyst]`; `GRANT SELECT` on `rpt`, `dim` and the allowed fact columns.
3. Test as the analyst: total trips equals their region's count from Bharat's own query; `ride_id` shows masked; selecting `started_at_utc` is refused; `rpt.v_trip_daily_weather` works.
4. Claude saves the statements as `sql/security/001_security.sql`. Commit the workspace.
**Acceptance**
- [x] Each of the four analyst checks gives the expected result; screenshots filed.
- [x] Bharat's own account still sees all regions and unmasked values.
**Result:** sql/security/001 (role region_analyst, grants on dim, rpt and 13 fact.trip columns, DENY on started_at_utc and ended_at_utc, ride_id masked, policy sec.rls_region on a predicate that passes CONTROL or a mapped region) and 002 (enrol and remove procedures) in dev, test and prod; analyst checks in test: 3,740,016 trips in region 71 only, ride_id xxxx, started_at_utc refused (Msg 230), rpt.v_trip_daily_weather 3,740,016; prod region 71 only; the admin and the loads still see all rows (reload left 3,859,605); role members only where there is no Git link (ADR-038)

#### T073 · OneLake security: a folder-level role on `lh_bronze`
- **Story:** US025
- **ADO:** #128
- **Owner:** Bharat builds (Claude guides)
- **Estimate:** 30 min
- **Sprint:** 6
- **Depends on:** T071
- **DP-700:** 1.3
- **Status:** done
- **Read first:** docs/environments.md §1
**Version 1.1 (ADR-029).** Not in version 1.0; built after T080, and only if the trial still has days left.
**Do**
1. Claude checks Microsoft's current OneLake security page (status, how roles combine with workspace roles) and explains it.
2. If the feature is available in the tenant: on `lh_bronze`, create a role `seed_readers` granting Read on `Files/seed` only; add the analyst; give the analyst Read on `lh_bronze`; sign in as the analyst and confirm only `seed` is visible. Then remove the analyst's access to `lh_bronze`.
3. If it is not available: Claude writes the steps and expected behaviour into the explained notes as theory, and the Result line says so.
**Acceptance**
- [x] Either a working folder-level test with screenshots, or the theory note and the reason.
- [x] The analyst has no access to `lh_bronze` at the end.
**Result:** Dev lh_bronze (OneLake security already on, no opt-in): Grant role SeedReaders, Read on Files/seed only (card's seed_readers refused, letters and digits only); analyst with item Read and no ReadAll saw only Files/seed, read wmo_weather_codes.csv, tables would not load; share and role membership removed after, empty role kept; DataAccessRoles stays Disabled in Git so no member reaches the repo

#### T074 · Endorsement, descriptions, lineage and the audit log
- **Story:** US025
- **ADO:** #129
- **Owner:** Claude builds
- **Estimate:** 30 min
- **Sprint:** 6
- **Depends on:** T071
- **DP-700:** 1.3
- **Status:** done
- **Read first:** docs/architecture.md §4
**Version 1.1 (ADR-029).** Not in version 1.0; built after T080, and only if the trial still has days left.
**Do**
1. Mark `wh_gold` (and later `sm_citibike`) as **Promoted**; write a one-line description on every item (Claude supplies the lines).
2. Open the workspace Lineage view; screenshot it (it goes in the README).
3. Admin portal → Audit logs: see where Fabric activities are logged (Microsoft Purview); find one of today's events if the tenant has access; otherwise note what the page says.
4. Sensitivity labels: Claude explains them for the exam; the tenant has no information-protection licence, so nothing is applied (named in the Result line).
**Acceptance**
- [x] Promoted badge and descriptions visible; lineage screenshot filed.
- [x] The audit-log finding in the Result line.
**Result:** 29 Git items carry a one-line description in .platform (dev Update all 17:37 IST, synced adf8032, shown on hover; test and prod with v1.1.0; es_station_status, kqldb_citibike, the SQL endpoints and act_citibike_alerts not in Git, left without); wh_gold and sm_citibike Promoted in dev and prod (prod had none: deployment pipelines do not copy endorsement; prod model Make discoverable on); Certified and Master data greyed, no certifiers named; prod lineage in docs/img/lineage-prod.png, env, vl, nb_lib_common and the Activator unlinked; audit: Admin portal points to Purview Audit, which is not recording in this tenant (Start recording offered, not switched on), no event to find; wh_gold SQL audit logs off; sensitivity labels greyed, no Information Protection licence, none applied
