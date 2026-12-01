-- =============================================================================
-- footprint_kpis.sql
-- Executive 1/5 Operational Dataverse vs 5/5 Unified OneLake KPIs.
-- Run against the SQL analytics endpoint of lh_policy_unified (or via a
-- secondary division workspace OneLake shortcut).
-- =============================================================================

-- 1. Executive Headline KPI: 1/5 Dataverse vs 5/5 OneLake Footprint Ratio
WITH counts AS (
    SELECT
        (SELECT COUNT(*) FROM dbo.shortcut_dv_demo_policy WHERE COALESCE(IsDelete, 0) = 0) AS dataverse_live_count,
        COUNT(*)                                           AS onelake_total_5of5_count,
        SUM(CASE WHEN in_dataverse = 0 THEN 1 ELSE 0 END)  AS archived_onelake_only_count
    FROM dbo.gold_policies_unified
)
SELECT
    dataverse_live_count,
    onelake_total_5of5_count,
    archived_onelake_only_count,
    CAST(ROUND(100.0 * dataverse_live_count / NULLIF(onelake_total_5of5_count, 0), 2) AS DECIMAL(5,2)) AS dataverse_footprint_pct,
    CAST(ROUND(100.0 * archived_onelake_only_count / NULLIF(onelake_total_5of5_count, 0), 2) AS DECIMAL(5,2)) AS dataverse_capacity_avoided_pct
FROM counts;


-- 2. Breakdown by Business Division & Lifecycle Bucket
SELECT
    division_code,
    lifecycle_bucket,
    storage_tier,
    COUNT(*)                        AS policy_count,
    CAST(SUM(premium_amount) AS DECIMAL(18,2)) AS total_annual_premium
FROM dbo.gold_policies_unified
GROUP BY division_code, lifecycle_bucket, storage_tier
ORDER BY division_code, lifecycle_bucket;


-- 3. Footprint Trend Over Time (Pre-Purge vs Post-Purge)
SELECT TOP (20)
    snapshot_utc,
    stage_label,
    dataverse_live_count,
    onelake_total_5of5_count,
    active_ratio_pct,
    archived_count,
    ROUND(avg_sync_lag_seconds, 1) AS avg_sync_lag_seconds
FROM dbo.gold_footprint_metrics
ORDER BY snapshot_utc DESC;


-- 4. Archive & Purge Cryptographic Audit Ledger
SELECT TOP (20)
    archive_batch_id,
    created_utc,
    retention_days,
    cutoff_date,
    policy_count,
    event_count,
    CASE WHEN source_sha256 = archive_sha256 THEN 'PASS' ELSE 'FAIL' END AS checksum_gate,
    verification_status,
    purge_status
FROM dbo.archive_audit_ledger
ORDER BY created_utc DESC;
