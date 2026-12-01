# Power BI Direct Lake Semantic Model & Executive Dashboard Specification

This specification defines the **Direct Lake** semantic model and 4-page executive Power BI report built directly over `lh_policy_unified` in `ws-d365-policy-core`. No scheduled Power BI Import refreshes or duplicate data copies are required — visuals query Delta Parquet files in OneLake directly.

---

## 1. Semantic Model Tables (`sm_policy_platform_5of5`)

Create a new Direct Lake semantic model from `lh_policy_unified` including these three Delta tables:

| Table | Role | Grain | Key Columns |
|---|---|---|---|
| `gold_policies_unified` | Core Fact / Entity (5/5 Complete History) | 1 row per policy | `policy_number`, `division_code`, `status`, `effective_date`, `end_date`, `days_since_end_date`, `premium_amount`, `coverage_tier`, `lifecycle_bucket`, `storage_tier`, `in_dataverse`, `is_archived`, `archive_batch_id`, `source_modified_utc`, `last_synced_to_onelake_utc`, `sync_lag_seconds` |
| `gold_footprint_metrics` | Time-Series Telemetry | 1 row per sync / reconciliation snapshot | `snapshot_utc`, `stage_label`, `dataverse_live_count`, `onelake_total_5of5_count`, `active_ratio_pct`, `archived_count`, `avg_sync_lag_seconds` |
| `archive_audit_ledger` | Cryptographic Governance Ledger | 1 row per 90-day archive batch | `archive_batch_id`, `created_utc`, `retention_days`, `cutoff_date`, `policy_count`, `event_count`, `source_sha256`, `archive_sha256`, `delta_commit_version`, `verification_status`, `purge_status`, `purged_count`, `reconciled_utc` |

### Relationships
- `gold_policies_unified[archive_batch_id]` (Many) -> `archive_audit_ledger[archive_batch_id]` (One), single-direction filter (optional inactive or active for batch drill-through; rows with `LEGACY_INITIAL_4OF5` or `NULL` remain visible in unlinked visuals).

### Optional SQL View for D365 Virtual Table (`vw_archived_policies_readonly`)
Create this view in the `lh_policy_unified` SQL analytics endpoint to power the read-only D365 Virtual Table (see [docs/d365-virtual-table-setup.md](../../docs/d365-virtual-table-setup.md)):

```sql
CREATE OR ALTER VIEW dbo.vw_archived_policies_readonly AS
SELECT
    policy_id,
    policy_number,
    division_code,
    holder_name,
    asset_ref,
    status,
    effective_date,
    end_date,
    premium_amount,
    coverage_tier,
    archive_batch_id,
    archived_at_utc,
    notes
FROM dbo.gold_policies_unified
WHERE in_dataverse = 0;
```

---

## 2. Core DAX Measures

Add the following measures to a dedicated `_Measures` display folder (or on `gold_policies_unified`):

```dax
Total Policies (5/5 OneLake) =
COUNTROWS ( gold_policies_unified )

Operational Policies (1/5 Dataverse) =
CALCULATE (
    COUNTROWS ( gold_policies_unified ),
    gold_policies_unified[in_dataverse] = TRUE ()
)

Archived Policies (OneLake Only) =
CALCULATE (
    COUNTROWS ( gold_policies_unified ),
    gold_policies_unified[in_dataverse] = FALSE ()
)

Dataverse Footprint Ratio % =
DIVIDE (
    [Operational Policies (1/5 Dataverse)],
    [Total Policies (5/5 OneLake)],
    0
)

Dataverse Capacity Avoided % =
1 - [Dataverse Footprint Ratio %]

Total Annual Premium (5/5 Portfolio) =
SUM ( gold_policies_unified[premium_amount] )

Verified Zero-Loss Batches =
CALCULATE (
    COUNTROWS ( archive_audit_ledger ),
    archive_audit_ledger[purge_status] = "RECONCILED",
    archive_audit_ledger[source_sha256] = archive_audit_ledger[archive_sha256]
)

Average Sync Lag (Seconds) =
AVERAGEX (
    FILTER (
        gold_policies_unified,
        gold_policies_unified[in_dataverse] = TRUE ()
            && NOT ISBLANK ( gold_policies_unified[sync_lag_seconds] )
    ),
    gold_policies_unified[sync_lag_seconds]
)
```

Format strings:
- Counts: `#,##0`
- Percentages (`Dataverse Footprint Ratio %`, `Dataverse Capacity Avoided %`): `0.0%`
- Currency (`Total Annual Premium (5/5 Portfolio)`): `$#,##0.00`
- `Average Sync Lag (Seconds)`: `#,##0.0" s"`

---

## 3. 4-Page Executive Report Layout (`rpt_d365_onelake_policy_platform`)

### Page 1 — 1/5 vs 5/5 Storage Efficiency Overview
- **Top KPI Row (4 Cards)**:
  1. `Operational Policies (1/5 Dataverse)` (target: 900 post-purge / 18%)
  2. `Total Policies (5/5 OneLake)` (target: 5,000 / 100%)
  3. `Dataverse Capacity Avoided %` (target: 82.0%)
  4. `Verified Zero-Loss Batches` (target: >= 1)
- **Visual 1 (100% Stacked Bar)**: Policy count by `division_code` (`AUTO`, `FLEET`, `WARRANTY`, `SPECIALTY`) broken down by `storage_tier` (`Dataverse_And_OneLake` vs `OneLake_Archive_Only`).
- **Visual 2 (Line Chart)**: `gold_footprint_metrics[dataverse_live_count]` vs `onelake_total_5of5_count` over `snapshot_utc`, illustrating the pre-purge (1,000 -> 900) drop in Dataverse while OneLake stays flat at 5,000.

### Page 2 — Seamless Fabric Link Sync Monitor
- **Canary Highlight Table**: Filtered to `policy_number = "POL-AUTO-DEMO01"` displaying `policy_number`, `status`, `notes`, `source_modified_utc`, `last_synced_to_onelake_utc`, and `sync_lag_seconds`.
- **Recent Synced Operational Edits Table**: Top 25 `in_dataverse = TRUE` policies ordered by `source_modified_utc DESC`.
- **Info Callout**: States Fabric Link sync mode (`Low-Latency` / `Standard`) and honestly notes standard incremental sync can take up to ~60 minutes.

### Page 3 — 90-Day Archive & Purge Cryptographic Audit Trail
- **Audit Ledger Table** (`archive_audit_ledger`): `archive_batch_id`, `cutoff_date`, `policy_count`, `event_count`, `source_sha256` (truncated display + tooltip), `archive_sha256`, `verification_status`, `purge_status`, `reconciled_utc`.
- **90-Day Boundary Canary Proof Card/Table**: Filtered to `POL-AUTO-EDGE89` (`days_since_end_date = 89`, `in_dataverse = TRUE`, `lifecycle_bucket = Expired_Within_90d_Grace`) and `POL-AUTO-EDGE91` (`days_since_end_date = 91`, `in_dataverse = FALSE`, `storage_tier = OneLake_Archive_Only`).

### Page 4 — Multi-Division Unified 5/5 Analytics
- **Slicers**: `division_code`, `coverage_tier`, `lifecycle_bucket`, `YEAR(effective_date)`.
- **Clustered Column Chart**: 5-year policy issuance & annual premium trend across both active Dataverse rows and 4/5 archived OneLake rows.
- **Zero-Copy Governance Banner**: Explains that `ws-division-auto-analytics` reads this exact single physical Delta copy via OneLake shortcuts (storage billed once in `ws-d365-policy-core`; query compute billed to the consuming division capacity).

---

## 4. Direct Lake Fallback (SQL Analytics Endpoint)

If Power BI sharing or licensing is temporarily restricted in a demo tenant, execute [src/fabric/sql/footprint_kpis.sql](../fabric/sql/footprint_kpis.sql) and [src/fabric/sql/verify_baseline.sql](../fabric/sql/verify_baseline.sql) directly in the Fabric SQL analytics endpoint — they return the exact same KPIs and audit proofs live.
