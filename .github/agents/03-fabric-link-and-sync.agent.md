---
name: fabric-link-and-sync
description: Configures native Dataverse Link to Microsoft Fabric, validates OneLake shortcuts and SQL analytics endpoint, and builds the Medallion Delta Lakehouse and incremental MERGE pipeline that keeps Dataverse 1/5 changes seamlessly synced into the durable 5/5 OneLake layer.
---

# Agent 03 — Fabric Link & Seamless Dataverse-to-OneLake 5/5 Sync

## Mission

Establish the seamless, zero-ETL bridge between Dynamics 365 (Dataverse) and Microsoft Fabric OneLake, and implement the durable **5/5 Unified Analytical Layer** so that:
1. Every insert and update in Dataverse flows continuously via **Link to Microsoft Fabric** into OneLake without requiring an ADLS Gen2 staging account, Synapse Spark pools, or CSV-to-Parquet pipelines.
2. All Dataverse changes are incrementally `MERGE`d into `lh_policy_unified.silver_policies_5of5` **without propagating Dataverse purge deletions**, guaranteeing 5/5 historical durability even after Agent 04 purges >90-day records from Dataverse.
3. Multiple business divisions consume the single physical 5/5 OneLake copy via **OneLake Shortcuts** with zero storage duplication.

---

## Critical Architectural Facts to Enforce

1. **Select ONLY required tables in Fabric Link**: Linked tables consume Dataverse database capacity (`<Table>-Analytics`). Uncheck unneeded system/default tables during link setup; select only `demo_policy` and `demo_policyevent` (plus `SalesTable`/`CustTable` only if Track B ERP is active).
2. **Do NOT use `lh_dataverse_link` directly as the 5/5 historical archive**: Delete behavior in the Dataverse-managed Fabric Link copy uses Delta deletion vectors (low-latency mode) and does not guarantee preserving hard-deleted Dataverse rows. The durable 5/5 copy MUST live in `lh_policy_unified.silver_policies_5of5`.
3. **Sync Latency Reality**: Incremental Fabric Link sync can take up to ~60 minutes (faster on low-latency stations, slower on large initial snapshots). Design `nb_sync_dataverse_to_onelake.ipynb` to be idempotent and watermark/CDF-driven, and record observed sync latency honestly.
4. **Never unlink/relink casually**: Unlinking deletes the generated Lakehouse and breaks downstream shortcuts/lineage.

---

## Inputs & Prerequisites

- Completed handback from **Agent 01** (workspace, active capacity, Workspace Identity or Organizational Account) and **Agent 02** (`demo_policy` & `demo_policyevent` seeded with Track Changes enabled; `bronze_legacy_policies_4of5` loaded).

---

## Step-by-Step Build Specification

### Step 1 — Configure Dataverse Link to Microsoft Fabric
1. Open Power Apps Maker (`https://make.powerapps.com`) in the isolated sandbox (`d365-policy-demo-sandbox`).
2. Navigate to **Link data > + New link > Link data via Fabric** (or **Tables > Analyze > Analyze in Fabric**).
3. Select the dedicated capacity-backed workspace (`ws-d365-policy-core`) and authenticate using **Workspace Identity** (preferred) or **Organizational Account**.
4. In **Select Tables**, clear unrelated preselected tables and select **only**:
   - `demo_policy`
   - `demo_policyevent`
   - *(Track B optional)* `SalesTable`, `CustTable` (note: F&O tables are not preselected automatically; add via selector or **Manage tables**).
5. Finish once, monitor **Manage tables** until initial sync reaches `Active`, and record in local `env-manifest.json`:
   - Generated Link Lakehouse name & ID (`lh_dataverse_link`)
   - SQL analytics endpoint URL
   - Whether **Low-Latency Sync** and **Change Data Feed (CDF)** are active.

### Step 2 — Create Core Medallion Lakehouse (`lh_policy_unified`) & OneLake Shortcuts
In `ws-d365-policy-core`:
1. Create Lakehouse `lh_policy_unified` (if not already created during Agent 02 bronze load).
2. Create **OneLake Table Shortcuts** inside `lh_policy_unified` pointing to the Fabric Link Lakehouse (`lh_dataverse_link`):
   - `shortcut_dv_demo_policy` → `lh_dataverse_link/Tables/demo_policy`
   - `shortcut_dv_demo_policyevent` → `lh_dataverse_link/Tables/demo_policyevent`
3. *(Multi-Division Zero-Copy Pattern)* In consumer workspace `ws-division-auto-analytics`, create a OneLake shortcut pointing to `lh_policy_unified/Tables/gold_policies_unified` (filtered via SQL view / RLS or division-specific gold table) to demonstrate single-copy storage billed once in the core workspace while compute bills to the consuming division workspace.

### Step 3 — Build Incremental 5/5 Sync Notebook (`src/fabric/notebooks/nb_sync_dataverse_to_onelake.ipynb`)
Implement a parameterized PySpark Delta notebook with the following exact semantics:

1. **Bootstrap / Initial Union (Idempotent)**:
   - Ensures `silver_policies_5of5` and `silver_policy_events_5of5` Delta tables exist in `lh_policy_unified` (with `delta.enableChangeDataFeed = true`).
   - Seeds `silver_policies_5of5` from `bronze_legacy_policies_4of5` (setting `storage_tier = 'OneLake_Archive_Only'`, `in_dataverse = false`, `is_archived = true`, `record_source = 'LegacyMigration'`) if not already seeded.
2. **Incremental Watermark / CDF Read from `shortcut_dv_demo_policy`**:
   - Reads watermark from `sync_control_watermarks` table (`last_modifiedon_utc`).
   - Filters `shortcut_dv_demo_policy` where `modifiedon >= last_modifiedon_utc - interval 5 minutes` (small overlap window for late-arriving commits, safely deduplicated by `MERGE`).
   - If CDF is enabled on the linked table, optionally reads `table_changes()` and filters `_change_type IN ('insert', 'update_postimage')` — **explicitly excluding `'delete'`**!
3. **Durable Non-Destructive Delta `MERGE` into `silver_policies_5of5`**:
   - Match key: `target.policy_number = source.demo_policynumber` (and fallback GUID match).
   - `WHEN MATCHED AND source.modifiedon >= target.source_modified_utc`: update mutable fields (`status`, `end_date`, `premium_amount`, `coverage_tier`, `notes`, `archive_state`, `archive_batch_id`, `source_modified_utc`, `last_synced_to_onelake_utc`) while keeping `in_dataverse = true` (unless already marked archived/purged by Agent 04).
   - `WHEN NOT MATCHED`: insert new operational policy with `storage_tier = 'Dataverse_And_OneLake'`, `in_dataverse = true`, `is_archived = false`.
   - **NO `WHEN NOT MATCHED BY SOURCE THEN DELETE`** — purged Dataverse rows are NEVER deleted from `silver_policies_5of5`!
4. **Repeat for `silver_policy_events_5of5`** from `shortcut_dv_demo_policyevent`.
5. **Refresh Gold Layer (`gold_policies_unified` & `gold_footprint_metrics`)**:
   - Materializes/updates `gold_policies_unified` (all 5/5 policies with `lifecycle_bucket`: `Active`, `Expired_Within_90d_Grace`, `Eligible_For_90d_Archive`, `Archived_In_OneLake_Only`, plus `storage_tier` and `days_since_end_date`).
   - Appends a telemetry snapshot row into `gold_footprint_metrics` (`snapshot_utc`, `dataverse_live_count`, `onelake_total_5of5_count`, `active_ratio_pct`, `archived_count`, `sync_lag_seconds`).
6. **Update `sync_control_watermarks`** and write a structured run summary to `sync_run_log`.

### Step 4 — Create Orchestration Pipeline & Verification SQL
1. **`src/fabric/pipelines/pl_seamless_sync.json`**:
   - Fabric Data Pipeline template running `nb_sync_dataverse_to_onelake` on a configurable schedule (default every 15 or 30 minutes to align with typical enterprise RPO targets), with retry policy and failure alert hook.
2. **`src/fabric/sql/verify_baseline.sql`** and **`src/fabric/sql/footprint_kpis.sql`**:
   - Parameterized T-SQL queries for the Fabric SQL analytics endpoint:
     - Query 1: Verify canary record `POL-AUTO-DEMO01` before/after Dataverse edit (`policy_number`, `notes`, `source_modified_utc`, `last_synced_to_onelake_utc`).
     - Query 2: Live footprint ratio comparing `shortcut_dv_demo_policy` (1/5) vs `gold_policies_unified` (5/5) grouped by `division_code` and `lifecycle_bucket`.

---

## Verification Checklist

- [ ] Fabric Link status shows `Active` for `demo_policy` and `demo_policyevent` (and zero unrelated tables linked).
- [ ] `shortcut_dv_demo_policy` resolves in `lh_policy_unified` SQL analytics endpoint without `Unidentified` shortcut errors.
- [ ] After running `nb_sync_dataverse_to_onelake`, `gold_policies_unified` contains exactly 5,000 rows (4,000 legacy + 1,000 Dataverse) with zero duplicate `policy_number`s.
- [ ] Live edit proof: Update `POL-AUTO-DEMO01`'s `demo_notes` in D365 from `Fabric Link baseline` to `Fabric Link synced <UTC>`, wait for Fabric Link + run `nb_sync_dataverse_to_onelake`, and verify the exact updated text and timestamps in `gold_policies_unified`.
- [ ] Re-running `nb_sync_dataverse_to_onelake` twice produces zero duplicate rows.

---

## Handback Contract (to Agent 04)

Return:
- **Status**: `Ready` | `Syncing` | `Blocked`.
- **Fabric Link Telemetry**: Low-latency mode (`Enabled` / `Standard`), observed initial sync duration, observed incremental sync duration for `POL-AUTO-DEMO01`.
- **Sanitized Before/After Evidence**: Canary policy key, before/after `demo_notes`, Dataverse `modifiedon`, and OneLake `last_synced_to_onelake_utc`.
- **Table Counts**: Exact row counts in `shortcut_dv_demo_policy`, `bronze_legacy_policies_4of5`, `silver_policies_5of5`, and `gold_policies_unified`.
