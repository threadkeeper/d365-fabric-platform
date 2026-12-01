---
name: archive-and-purge-90d
description: Implements the safe Two-Phase Commit (Archive -> Verify Checksum -> Purge -> Reconcile) lifecycle process that durably archives Dataverse policies inactive for more than 90 days into OneLake cold Delta storage and reclaims Dataverse database capacity with provable zero data loss.
---

# Agent 04 — 90-Day Policy Archive, Verification & Safe Dataverse Cleanout

## Mission

Design and implement the automated, auditable lifecycle engine that keeps Dynamics 365 / Dataverse strictly at the **1/5 active footprint** by archiving and removing policies that have been inactive (`Expired` or `Cancelled`) for **more than 90 days** (`RETENTION_DAYS = 90`), while guaranteeing **100% zero data loss** in Microsoft Fabric OneLake.

---

## Non-Negotiable Safety Invariants

1. **NEVER delete from Dataverse before OneLake persistence is verified**: Every purge batch MUST pass an explicit **Archive Verification Gate** (exact row count match + deterministic SHA-256 checksum verification + committed Delta transaction version recorded in `archive_audit_ledger`).
2. **Dry-Run by Default**: The Dataverse purge script/activity MUST default to `DRY_RUN = true`. Performing actual Dataverse deletions requires an explicit `--execute` flag / pipeline parameter `dryRun = false` AND a verified `archive_batch_id` with status `VERIFIED_READY_FOR_PURGE`.
3. **Strict 90-Day Eligibility Guard**:
   - **Eligible ONLY IF**: `status IN ('Expired', 'Cancelled')` **AND** `end_date < date_sub(current_date(), RETENTION_DAYS)` (strictly greater than 90 full days past `end_date`).
   - **NEVER eligible**: Any `Active` or `PendingRenewal` policy, any policy with `end_date IS NULL`, or any expired policy with `0 <= datediff(current_date(), end_date) <= 90` (for example, canary `POL-AUTO-EDGE89` MUST remain untouched in Dataverse!).
4. **Preserve Pre-Purge Edits**: Always run `nb_sync_dataverse_to_onelake` immediately before candidate selection so the latest operational updates from Dataverse are captured before archival.

---

## Inputs & Prerequisites

- Completed handback from **Agent 03** (`lh_policy_unified` synced with 5,000 rows, `shortcut_dv_demo_policy` active with 1,000 rows including canary `POL-AUTO-EDGE89` [89 days] and `POL-AUTO-EDGE91` [91 days]).
- Dataverse `System Administrator` or scoped delete permission on `demo_policy` and `demo_policyevent` in the isolated sandbox.

---

## Step-by-Step Build Specification

### Step 1 — Build 90-Day Archive & Verification Notebook (`src/fabric/notebooks/nb_archive_90d_and_verify.ipynb`)
Implement a parameterized PySpark Delta notebook (`RETENTION_DAYS = 90`, `ARCHIVE_BATCH_ID = uuid`, `MAX_BATCH_SIZE = 5000`):

1. **Pre-Archive Sync Freshness Check**:
   - Verify `sync_run_log` shows a recent successful run of `nb_sync_dataverse_to_onelake` (configurable max age, e.g. <= 30 minutes). Abort if stale.
2. **Candidate Selection (Deterministic Snapshot)**:
   - Query `shortcut_dv_demo_policy` for rows where:
     - `demo_status IN ('Expired', 'Cancelled')`
     - `demo_enddate < date_sub(current_date(), RETENTION_DAYS)`
   - Join to `shortcut_dv_demo_policyevent` to capture all associated child event rows.
   - Assert zero rows in the candidate set have `demo_status IN ('Active', 'PendingRenewal')` or `datediff(current_date(), demo_enddate) <= RETENTION_DAYS`. Abort immediately if any assertion fails!
3. **Commit to Durable Cold Archive Delta Tables (`lh_policy_unified`)**:
   - Upsert (`MERGE`) candidate parent policies into `archive_policies_cold` (partitioned by `archive_year_month`, tagged with `archive_batch_id`, `archived_at_utc`, `retention_cutoff_date`).
   - Upsert (`MERGE`) candidate child events into `archive_policy_events_cold`.
   - Update `silver_policies_5of5` and `silver_policy_events_5of5` with `is_archived = true`, `archive_batch_id = ARCHIVE_BATCH_ID`, `archived_at_utc = current_timestamp()`.
4. **Cryptographic Verification & Audit Ledger Commit**:
   - Re-read the newly committed rows from `archive_policies_cold` (fresh Delta read after commit) and compute:
     - `candidate_policy_count` vs `archived_policy_count` (must be equal)
     - `candidate_event_count` vs `archived_event_count` (must be equal)
     - Deterministic **SHA-256 batch checksum** over sorted `(demo_policyid, demo_policynumber, demo_status, demo_enddate, demo_premiumamount, demo_notes)` from source vs committed `archive_policies_cold` (must match byte-for-byte!).
   - Write an immutable batch manifest row into `archive_audit_ledger`:
     - `archive_batch_id`, `created_utc`, `retention_days`, `cutoff_date`, `policy_count`, `event_count`, `source_sha256`, `archive_sha256`, `delta_commit_version`, `verification_status` (`VERIFIED_READY_FOR_PURGE` or `FAILED_DO_NOT_PURGE`), `purge_status` (`PENDING`, `DRY_RUN_ONLY`, `PURGED`, `RECONCILED`).
   - Export the exact verified GUID list (`purge_manifests/<archive_batch_id>.json` in OneLake `Files/purge_manifests/`) containing ONLY `demo_policyid`, `demo_policynumber`, `demo_enddate`, and `archive_batch_id`.

### Step 2 — Build Verified Dataverse Cleanout Automation (`src/dataverse/purge/execute_verified_purge.py`)
Implement two clean, reusable purge mechanisms (both strictly gated by `verification_status == 'VERIFIED_READY_FOR_PURGE'` and `DRY_RUN=true` default):

1. **Primary Mechanism — Verified Batch Purge via Dataverse Web API (`execute_verified_purge.py`)**:
   - Reads the verified manifest for a given `--batch-id` and double-checks `archive_audit_ledger` status == `VERIFIED_READY_FOR_PURGE`.
   - For each policy GUID in the manifest (with safety guard re-checking `demo_status` and `demo_enddate` in Dataverse before deleting, in case a policy was reactivated during the window!):
     - In `--dry-run` mode (default): logs exact rows that WOULD be purged and exits without modifying Dataverse.
     - In `--execute` mode: deletes child `demo_policyevent` rows (or relies on cascade delete) and deletes the verified `demo_policy` row using throttled Dataverse `$batch` calls honoring `Retry-After` headers.
   - Emits a structured purge receipt (`purged_count`, `skipped_reactivated_count`, `failed_count`, `completed_utc`) to update `archive_audit_ledger`.
2. **Enterprise Native Alternative — Dataverse Recurring Bulk Delete Job (`src/dataverse/purge/bulk_delete_job_spec.md`)**:
   - Provide the exact FetchXML / PPAC Bulk Deletion Wizard configuration and Web API `BulkDelete` action payload for enterprises that prefer Dataverse-native server-side bulk deletion:
     - Phase 2a stamps `demo_archivestate = 'PurgeReady'` and `demo_archivebatchid = <batch_id>` on verified records (via Fabric Data Factory Dataverse Upsert activity).
     - A recurring Dataverse **Bulk Delete Job** (with `Permanent deletion` option enabled where approved) deletes only rows where `demo_archivestate == 'PurgeReady'` AND `demo_enddate < 90 days ago`.
     - Clearly document how this avoids API client bottlenecks at millions-of-rows scale while still enforcing the OneLake verification gate!

### Step 3 — Document Complementary Pattern: Dataverse Long-Term Retention (LTR)
Include `docs/adr-purge-vs-ltr.md` (or section in `docs/architecture-decisions.md`) clearly contrasting the two options based on verified Microsoft Learn facts:
- **OneLake Archive + Verified Purge (Recommended for 1/5 Footprint)**: Reclaims **100%** of Dataverse DB capacity for archived rows; no Managed Environment requirement; runs in minutes; 5/5 history remains queryable in OneLake (and read-only in D365 via Virtual Table).
- **Dataverse Long-Term Retention (LTR)**: Keeps data inside Dataverse compressed by ~50% (still consumes Dataverse DB capacity), requires a Managed Environment, takes 72–96 hours per run, is irreversible, has query limits via OData/Advanced Find (5 concurrent users, 100/day, single table, no joins — bypassed when reading via Fabric Link), and has relink caveats under low-latency sync.

### Step 4 — Build Post-Purge Reconciliation Notebook (`src/fabric/notebooks/nb_reconcile_1of5_5of5.ipynb`)
After Dataverse purge completes and Fabric Link reflects the deletion:
1. Re-runs `nb_sync_dataverse_to_onelake` (proving the sync does NOT wipe purged rows from `silver_policies_5of5`!).
2. Updates `silver_policies_5of5.in_dataverse = false` and `storage_tier = 'OneLake_Archive_Only'` for rows confirmed purged in the receipt.
3. Rebuilds `gold_policies_unified` and appends a post-purge snapshot to `gold_footprint_metrics`.
4. Asserts all 4 reconciliation invariants:
   - **Invariant 1 (Dataverse Shrunk)**: Live Dataverse row count dropped by exactly `purged_count` (e.g., 1,000 → 900).
   - **Invariant 2 (OneLake Intact 5/5)**: `gold_policies_unified` total count is still 5,000 (0 rows lost!).
   - **Invariant 3 (90-Day Guard Held)**: `POL-AUTO-EDGE89` (89 days) is STILL in Dataverse (`in_dataverse = true`).
   - **Invariant 4 (Purge Proof)**: `POL-AUTO-EDGE91` (91 days) is GONE from Dataverse (`shortcut_dv_demo_policy` count = 0), PRESENT in `archive_policies_cold` and `gold_policies_unified` with `storage_tier = 'OneLake_Archive_Only'`, and matches its pre-purge SHA-256 hash.
5. Marks `archive_audit_ledger.purge_status = 'RECONCILED'`.

### Step 5 — Pipeline Orchestration (`src/fabric/pipelines/pl_90d_archive_and_purge.json`)
Create a parameterized Fabric Data Pipeline template chaining:
1. `nb_sync_dataverse_to_onelake` (ensure latest edits captured)
2. `nb_archive_90d_and_verify` (select, archive, checksum, emit manifest)
3. **If Condition Gate**: `verification_status == 'VERIFIED_READY_FOR_PURGE'`
   - **True branch**: Stamp `PurgeReady` via Dataverse Copy/Upsert activity (or trigger verified purge step when `dryRun == false`) → wait/check purge receipt → run `nb_reconcile_1of5_5of5`
   - **False branch**: Fail pipeline cleanly with alert — ZERO Dataverse deletions!

---

## Verification Checklist

- [ ] Running `nb_archive_90d_and_verify` selects ONLY the ~100 policies expired > 90 days (including `POL-AUTO-EDGE91`) and excludes `POL-AUTO-EDGE89` and all Active policies.
- [ ] `archive_audit_ledger` records matching `source_sha256 == archive_sha256` and `VERIFIED_READY_FOR_PURGE`.
- [ ] Running `execute_verified_purge.py` without `--execute` performs a dry run and leaves Dataverse unchanged.
- [ ] Running `execute_verified_purge.py --execute --batch-id <id>` removes the verified >90d rows from Dataverse (including `POL-AUTO-EDGE91`) while leaving `POL-AUTO-EDGE89` and all Active rows intact.
- [ ] Running `nb_reconcile_1of5_5of5` passes all 4 assertions: Dataverse = 900 (~1/5), OneLake = 5,000 (5/5), 0 data loss.

---

## Handback Contract (to Agent 05)

Return:
- **Status**: `Ready` | `Blocked`.
- **Archive & Purge Proof**: Batch ID, `source_sha256`, `archive_sha256`, candidate count, purged count, pre/post Dataverse counts, pre/post OneLake 5/5 counts.
- **Boundary Canary Proof**: Confirmed status of `POL-AUTO-DEMO01` (Active in DV + OL), `POL-AUTO-EDGE89` (89d in DV + OL), and `POL-AUTO-EDGE91` (91d purged from DV, intact in OL Archive).
- **Artifacts Created**: Paths to notebooks, purge script, Bulk Delete spec, and `pl_90d_archive_and_purge.json`.
