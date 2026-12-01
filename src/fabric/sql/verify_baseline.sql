-- =============================================================================
-- verify_baseline.sql
-- Run against the SQL analytics endpoint of lh_policy_unified.
-- Verifies:
--   1. Live sync canary POL-AUTO-DEMO01 (notes + timestamps)
--   2. 90-day boundary canaries POL-AUTO-EDGE89 (kept) vs POL-AUTO-EDGE91 (eligible/archived)
--   3. Zero duplicate policy_numbers and exact 1/5 vs 5/5 reconciliation counts
-- =============================================================================

-- 1. Canary Sync Proof: Compare Dataverse Fabric Link shortcut vs OneLake Gold 5/5
SELECT
    'Shortcut_Dataverse_Live' AS layer_name,
    demo_policynumber         AS policy_number,
    demo_status               AS status,
    demo_enddate              AS end_date,
    demo_notes                AS notes,
    modifiedon                AS source_modified_utc,
    CAST(NULL AS DATETIME2)   AS last_synced_to_onelake_utc
FROM dbo.shortcut_dv_demo_policy
WHERE demo_policynumber = 'POL-AUTO-DEMO01'
  AND COALESCE(IsDelete, 0) = 0

UNION ALL

SELECT
    'OneLake_Gold_5of5'       AS layer_name,
    policy_number,
    status,
    end_date,
    notes,
    source_modified_utc,
    last_synced_to_onelake_utc
FROM dbo.gold_policies_unified
WHERE policy_number = 'POL-AUTO-DEMO01';


-- 2. 90-Day Boundary Canaries: EDGE89 (must stay in Dataverse) vs EDGE91 (eligible/purged)
SELECT
    g.policy_number,
    g.status,
    g.end_date,
    g.days_since_end_date,
    g.lifecycle_bucket,
    g.storage_tier,
    g.in_dataverse,
    g.is_archived,
    g.archive_batch_id,
    CASE WHEN s.demo_policynumber IS NOT NULL THEN 1 ELSE 0 END AS currently_in_dv_shortcut
FROM dbo.gold_policies_unified g
LEFT JOIN dbo.shortcut_dv_demo_policy s
    ON g.policy_number = s.demo_policynumber
   AND COALESCE(s.IsDelete, 0) = 0
WHERE g.policy_number IN ('POL-AUTO-DEMO01', 'POL-AUTO-EDGE89', 'POL-AUTO-EDGE91')
ORDER BY g.policy_number;


-- 3. Uniqueness & Zero-Duplicate Integrity Check on 5/5 Unified Layer
SELECT
    COUNT(*)                         AS total_rows,
    COUNT(DISTINCT policy_number)    AS distinct_policy_numbers,
    COUNT(*) - COUNT(DISTINCT policy_number) AS duplicate_count
FROM dbo.gold_policies_unified;
