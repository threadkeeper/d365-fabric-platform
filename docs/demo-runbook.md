# 5-Minute Executive Live Demo Runbook

This runbook provides a crisp, zero-jargon live demonstration script for the **1/5 Operational Dataverse + 5/5 Unified OneLake Policy Platform** architecture, complete with pre-staged fallback evidence for Fabric Link sync windows.

---

## Pre-Demo Staging Checklist (15 Minutes Before Presenting)

1. Confirm your isolated Fabric capacity (`<FABRIC_CAPACITY_NAME>`) is **Active**.
2. Open four browser tabs in a dedicated profile signed into `<TENANT_DOMAIN>`:
   - **Tab 1**: Power BI Direct Lake report (`rpt_d365_onelake_policy_platform`) or `lh_policy_unified` SQL analytics endpoint with `footprint_kpis.sql` ready.
   - **Tab 2**: Dynamics 365 / Power Apps view of `demo_policy` filtered to the 3 canaries (`POL-AUTO-DEMO01`, `POL-AUTO-EDGE89`, `POL-AUTO-EDGE91`).
   - **Tab 3**: Power Apps **Link to Fabric Monitoring Dashboard** (`https://make.powerapps.com/e/<DATAVERSE_ENVIRONMENT_ID>/linkdata/fabric/<FABRIC_LINK_ID>`, via **... More → Link data → Fabric Links**) + `ws-d365-policy-core` Lakehouse (`lh_policy_unified`).
   - **Tab 4**: Local terminal in the repo root ready to show `execute_verified_purge.py --dry-run` and `generic_tco_model.py`.
3. **Pre-Stage One Already-Synced Edit** (critical because Fabric Link standard sync can take up to ~60 minutes):
   - At least 15–60 minutes before presenting, update `POL-AUTO-DEMO01`'s `demo_notes` to `Fabric Link synced <UTC>` and run `pl_seamless_sync` once so the synced timestamp is already visible in `gold_policies_unified`.

---

## Live Presentation Script (5 Minutes)

### Minute 0–1: The Problem & 1/5 vs 5/5 Footprint Architecture
- **Show**: Tab 1 — Direct Lake Page 1 (or `footprint_kpis.sql` Query 1).
- **Say**:
  > *"High-volume policy platforms often accumulate years of expired contracts that inflate Dataverse database storage and slow down CRM operations. Here, Dynamics 365 holds only the **1/5 operational footprint** (active policies + a 90-day grace window), while **Microsoft Fabric OneLake** holds **5/5 (100%)** of history in a single physical Delta Lake copy — with zero ADLS Gen2 staging accounts and zero separate Synapse Spark clusters."*
- **Point out**:
  - `Operational Policies (1/5 Dataverse)` = **900** (post-purge) / **1,000** (pre-purge)
  - `Total Policies (5/5 OneLake)` = **5,000** (100% intact across all 4 divisions: `AUTO`, `FLEET`, `WARRANTY`, `SPECIALTY`)

### Minute 1–2: Seamless Dataverse -> OneLake Sync via Native Fabric Link
- **Show**: Tab 2 (`POL-AUTO-DEMO01` in D365) -> Tab 3 (Power Apps Fabric Link `Active` status for `demo_policy` and `demo_policyevent` only) -> Tab 1 (`verify_baseline.sql` Query 1).
- **Say**:
  > *"Native **Link to Microsoft Fabric** replicates only the two selected operational tables directly into OneLake shortcuts. Our incremental `MERGE` pipeline merges inserts and updates into `gold_policies_unified` without ever propagating purge deletions — so OneLake remains permanently durable."*
- **Sync Cadence Honesty Note**: Point to the pre-staged synced edit on `POL-AUTO-DEMO01` (`source_modified_utc` vs `last_synced_to_onelake_utc`), optionally make a fresh note edit live, and state transparently that Fabric Link runs continuously with sync latency up to ~60 minutes in standard mode (faster on low-latency stations).

### Minute 2–4: 90-Day Archive, Cryptographic Checksum Gate & Safe Dataverse Purge
- **Show**: Tab 1 (`archive_audit_ledger` & `verify_baseline.sql` Query 2) + Tab 4 (`execute_verified_purge.py` dry-run output).
- **Say**:
  > *"Before a single row is ever deleted from Dataverse, our Two-Phase Commit pipeline archives policies ended more than 90 days ago into `archive_policies_cold`, re-reads the committed Delta snapshot, and verifies a byte-identical **SHA-256 checksum** in `archive_audit_ledger`. Only batches marked `VERIFIED_READY_FOR_PURGE` are eligible, and our purge runner defaults to `--dry-run`."*
- **Highlight the Two Boundary Canaries**:
  - **`POL-AUTO-EDGE89`** (expired **89 days** ago): Still inside the 90-day operational grace window -> **protected and retained in Dataverse**.
  - **`POL-AUTO-EDGE91`** (expired **91 days** ago): Archived to OneLake, checksum-verified, and **purged from Dataverse** -> Dataverse drops from 1,000 to 900 while OneLake stays at **5,000 (0% data loss)**.
- **Optional Bonus (30 sec)**: Switch to the D365 **Archived Policy (OneLake)** Virtual Table and look up `POL-AUTO-EDGE91` read-only inside D365 at **$0 Dataverse DB cost**.

### Minute 4–5: Multi-Division Zero-Copy Governance & Generic TCO
- **Show**: Secondary division workspace (`ws-division-auto-analytics`) shortcut + Tab 4 `generic_tco_model.py` output.
- **Say**:
  > *"Business divisions consume the same physical 5/5 OneLake copy via zero-copy OneLake shortcuts — storage is billed once where data lives, and compute bills to each division's own workspace capacity. Eliminating 4/5 of Dataverse DB storage plus legacy ADLS Gen2 and Synapse Spark delivers dramatic TCO savings alongside a much simpler architecture."*

---

## Executive Q&A Cheat Sheet (Verified Platform Facts)

| Common Question | Grounded Answer |
|---|---|
| *Why not rely on Dataverse Long-Term Retention (LTR) alone?* | LTR compresses data by ~50% on average (still consumes Dataverse DB capacity), requires a Managed Environment, takes 72–96 hours per run, and is irreversible. OneLake Archive + Verified Purge reclaims ~100% of Dataverse DB capacity for archived rows while keeping 5/5 analytics-ready. |
| *Can D365 users still look up archived >90-day policies?* | Yes — via GA **Dataverse Virtual Tables over Fabric Lakehouse** (read-only, zero Dataverse DB storage cost). |
| *Do Dataverse and Fabric have to be in the same Azure region?* | No — cross-region and cross-geography Fabric Links are supported (same region is still recommended for latency and data residency). |
| *How do we handle on-demand write-back from Fabric to Dataverse?* | Fabric Apps have no native Dataverse connector today. Use **Fabric Data Factory Dataverse Copy Activity (Upsert)** for batch/low-code writes or **Fabric User Data Functions (Python 3.11)** calling the Dataverse Web API for interactive/translytical updates. |
| *How do we migrate the initial 4/5 legacy history without hitting Dataverse?* | Use **Fabric SQL Server Mirroring** (free replication compute + free mirrored storage up to 1 TB per purchased CU) or **Copy Job** over an On-Premises Data Gateway directly into OneLake. |

---

## Post-Demo Cost Control & Cleanup Checklist

1. **Pause Dedicated Paid Fabric Capacity**: Before pausing `<FABRIC_CAPACITY_NAME>`, verify no other active workspaces depend on it. Note: OneLake storage continues to bill pay-as-you-go while paused, whereas CU compute billing stops.
2. **Never Unlink Casually**: Remember that unlinking Dataverse Link to Microsoft Fabric deletes the managed `lh_dataverse_link` Lakehouse and breaks downstream shortcuts.
3. **Never Modify Shared Environments**: Tear down only the dedicated sandbox (`d365-policy-demo-sandbox`) and demo workspaces (`ws-d365-policy-core`, `ws-division-*`) once the demo series concludes.
