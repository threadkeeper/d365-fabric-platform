-- =============================================================================
-- verify_ongoing_deltas.sql
-- Run against the SQL analytics endpoint of lh_policy_unified while (or after)
-- running `scripts/delta-job.ps1 start -Execute`.
--
-- Proves all 7 ongoing Dataverse delta types flowing through:
--   D365 Live OLTP -> D365 Internal Delta Store -> OneLake Shortcut -> Durable 5/5 Gold
-- =============================================================================

-- 1. Side-by-Side Overview of All Generated POL-DELTA-* Records (Live Shortcut vs Durable 5/5)
SELECT
    g.policy_number,
    g.division_code,
    g.status,
    g.end_date,
    g.premium_amount,
    g.coverage_tier,
    g.lifecycle_bucket,
    g.notes,
    g.source_modified_utc,
    g.last_synced_to_onelake_utc,
    CASE WHEN s.demo_policynumber IS NOT NULL THEN 1 ELSE 0 END AS present_in_d365_shortcut,
    CASE
        WHEN g.policy_number LIKE 'POL-DELTA-DEL-%' AND s.demo_policynumber IS NULL
            THEN 'HARD_DELETED_IN_D365_BUT_RETAINED_IN_ONELAKE'
        WHEN g.lifecycle_bucket = 'Eligible_For_90d_Archive'
            THEN 'NEW_90D_ARCHIVE_CANDIDATE'
        WHEN g.lifecycle_bucket = 'Expired_Within_90d_Grace'
            THEN 'EXPIRED_PROTECTED_IN_90D_GRACE'
        WHEN g.notes IS NULL
            THEN 'FAST_FABRIC_EMPTY_OR_NULL_NORMALIZED'
        ELSE 'ACTIVE_INSERT_OR_UPDATE_SYNCED'
    END AS delta_proof_category
FROM dbo.gold_policies_unified g
LEFT JOIN dbo.shortcut_dv_demo_policy s
    ON g.policy_number = s.demo_policynumber
   AND COALESCE(s.IsDelete, 0) = 0
WHERE g.policy_number LIKE 'POL-DELTA-%'
ORDER BY g.last_synced_to_onelake_utc DESC, g.policy_number DESC;


-- 2. Summary Count by Proof Category (Instant Executive View)
SELECT
    CASE
        WHEN g.policy_number LIKE 'POL-DELTA-DEL-%' AND s.demo_policynumber IS NULL
            THEN '1_HardDeleted_In_D365_Retained_In_OneLake'
        WHEN g.lifecycle_bucket = 'Eligible_For_90d_Archive'
            THEN '2_Expired_Over_90d_Archive_Candidate'
        WHEN g.lifecycle_bucket = 'Expired_Within_90d_Grace'
            THEN '3_Expired_Within_90d_Grace_Protected'
        WHEN g.notes IS NULL
            THEN '4_EmptyString_Or_Null_Normalized'
        ELSE '5_Active_Insert_Or_Endorsement_Updated'
    END AS proof_category,
    COUNT(*) AS policy_count
FROM dbo.gold_policies_unified g
LEFT JOIN dbo.shortcut_dv_demo_policy s
    ON g.policy_number = s.demo_policynumber
   AND COALESCE(s.IsDelete, 0) = 0
WHERE g.policy_number LIKE 'POL-DELTA-%'
GROUP BY
    CASE
        WHEN g.policy_number LIKE 'POL-DELTA-DEL-%' AND s.demo_policynumber IS NULL
            THEN '1_HardDeleted_In_D365_Retained_In_OneLake'
        WHEN g.lifecycle_bucket = 'Eligible_For_90d_Archive'
            THEN '2_Expired_Over_90d_Archive_Candidate'
        WHEN g.lifecycle_bucket = 'Expired_Within_90d_Grace'
            THEN '3_Expired_Within_90d_Grace_Protected'
        WHEN g.notes IS NULL
            THEN '4_EmptyString_Or_Null_Normalized'
        ELSE '5_Active_Insert_Or_Endorsement_Updated'
    END
ORDER BY proof_category;


-- 3. Ongoing Child Event Deltas (Issued, Endorsement, ClaimOpened, RenewalNotice, Expired)
SELECT TOP (50)
    event_code,
    event_type,
    event_date,
    event_amount,
    last_synced_to_onelake_utc
FROM dbo.silver_policy_events_5of5
WHERE event_code LIKE 'EVT-POL-DELTA-%'
ORDER BY last_synced_to_onelake_utc DESC, event_code DESC;
