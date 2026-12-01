---
name: qa-security-and-demo-rehearsal
description: Executes the 5-scenario end-to-end proof suite, builds and runs the automated open-source sanitization and secret scanner gate, and produces the 5-minute executive live demo runbook with pre-staged fallbacks.
---

# Agent 06 — End-to-End QA, Open-Source Sanitization Gate & Demo Rehearsal

## Mission

Prove that the entire **1/5 Active Dataverse + 5/5 OneLake + Seamless Sync + 90-Day Archive & Purge** demo works end-to-end, verify that **zero sensitive, customer-specific, personal, or tenant-specific data** exists anywhere in files destined for GitHub, and finalize the live presentation runbook.

---

## Inputs & Prerequisites

- Completed handbacks from **Agents 01 through 05**.
- Access to the repository workspace and the live demo sandbox/workspace for end-to-end verification.

---

## Step-by-Step Build & Verification Specification

### Step 1 — Unit & Logic Test Suite (`tests/test_lifecycle_logic.py`)
Create automated unit tests (runnable offline with `pytest` or `unittest`, zero cloud credentials required) verifying:
1. **Deterministic Generation**: `generate_policies.py --seed 42` produces exact 4/5 legacy vs 1/5 operational split and includes canaries `POL-AUTO-DEMO01`, `POL-AUTO-EDGE89`, `POL-AUTO-EDGE91`.
2. **90-Day Cutoff Boundary Logic**:
   - `Active` policy with old date → NEVER selected for archive.
   - `Expired` policy ended 89 days ago → NOT selected (`<= 90` grace window).
   - `Expired` policy ended 90 days ago → NOT selected (strictly `> 90` days).
   - `Expired` or `Cancelled` policy ended 91 days ago → SELECTED.
3. **Checksum Verification Gate**: Modifying a single field in archived data triggers SHA-256 mismatch (`FAILED_DO_NOT_PURGE`) and blocks purge execution.
4. **Dry-Run Safety Switch**: Running `execute_verified_purge.py` without `--execute` refuses to send any HTTP `DELETE` request.
5. **TCO Calculator Math**: `generic_tco_model.py` produces consistent, positive, monotonic outputs and validates input bounds.

### Step 2 — Live 5-Scenario End-to-End Proof Matrix
Execute and verify all 5 live scenarios against the isolated sandbox & Fabric workspace (storing raw live captures only in gitignored `evidence/`):

| # | Scenario | Action | Expected Proof |
|---|---|---|---|
| **S1** | **1/5 vs 5/5 Footprint Baseline** | Query Dataverse count vs OneLake `gold_policies_unified` | Dataverse = 1,000 (20% pre-purge); OneLake = 5,000 (100%); 0 duplicate policy numbers |
| **S2** | **Seamless Create/Update Sync** | Update `POL-AUTO-DEMO01` `demo_notes` in D365 → wait for Fabric Link → run `pl_seamless_sync` | Updated text and timestamps visible in `lh_dataverse_link` shortcut and `gold_policies_unified` |
| **S3** | **90-Day Boundary Protection** | Run `nb_archive_90d_and_verify` | `POL-AUTO-EDGE91` (91d) selected & checksum-verified; `POL-AUTO-EDGE89` (89d) and `POL-AUTO-DEMO01` (Active) excluded |
| **S4** | **Safe Purge & Zero Data Loss** | Run `execute_verified_purge.py --dry-run` then `--execute`, then `nb_reconcile_1of5_5of5` | Dataverse drops 1,000 → 900; `POL-AUTO-EDGE91` gone from Dataverse; OneLake still has all 5,000 rows including `POL-AUTO-EDGE91` with matching SHA-256 |
| **S5** | **Idempotency & Shortcut Isolation** | Re-run `pl_seamless_sync` and `nb_archive_90d_and_verify`; query via `ws-division-auto-analytics` shortcut | 0 duplicate rows, 0 new archive candidates, division shortcut returns live 5/5 data without storage copy |

### Step 3 — Automated Open-Source Sanitization Scanner (`scripts/sanitize-check.ps1`)
Build a PowerShell script (`scripts/sanitize-check.ps1`) that scans all tracked/publishable files (respecting `.gitignore` and explicitly checking for untracked confidential files before `git init`/`git add`) and **fails with non-zero exit code** if ANY match is found:
1. **GUIDs & Tenant/Subscription Patterns**:
   - Real Entra Tenant IDs, Azure Subscription IDs, Environment IDs, or `*.onmicrosoft.com` / `org*.crm*.dynamics.com` live URLs (ignoring explicit placeholder strings like `<ENTRA_TENANT_GUID>` or `00000000-0000-0000-0000-000000000000`).
2. **Secrets & Tokens**:
   - `eyJ` (JWT/Bearer tokens), `client_secret`, `AccountKey=`, `SharedAccessSignature`, `BEGIN PRIVATE KEY`, `password=`.
3. **Confidential & Commercial Document Markers**:
   - Classification banners (`Confidential`, `Internal Only`), customer quote / price sheet headers, private discount program codes, and internal demo-portal URLs.
4. **Protected File Check**:
   - Verifies `.gitignore` exists and explicitly ignores `AgentResearch.md`, `DemoTechnical.md`, `env-manifest.json`, `.env`, and `evidence/`.
   - Supports an optional local, gitignored `.sanitize-blocklist.local.txt` where the repo owner can add any custom engagement-specific terms to verify zero leakage without ever committing those terms to the repo!

### Step 4 — Executive 5-Minute Live Demo Runbook (`docs/demo-runbook.md`)
Write a crisp, repeatable, zero-jargon presenter runbook structured for a 5-minute live demonstration:
- **Minute 0–1 — The Problem & 1/5 vs 5/5 Architecture**: Show the Direct Lake dashboard KPI card (`1/5 Operational in Dataverse` vs `5/5 Complete History in OneLake`, single-copy shortcut sharing).
- **Minute 1–2 — Seamless Live Sync via Fabric Link**: Open `POL-AUTO-DEMO01` in D365, show the Power Apps Fabric Link table status, show the matching OneLake shortcut in `lh_dataverse_link`, and run `verify_baseline.sql` showing a pre-staged already-synced update (plus optionally make a fresh live edit while accurately noting Fabric Link sync cadence is up to ~60 minutes, never over-promising sub-second sync).
- **Minute 2–4 — 90-Day Archive, Checksum Verification & Safe Purge**: Show `archive_audit_ledger` (SHA-256 verification gate), show `POL-AUTO-EDGE89` still in Dataverse vs `POL-AUTO-EDGE91` cleanly purged from Dataverse yet 100% preserved in `gold_policies_unified` (and visible read-only inside D365 via Virtual Table if enabled).
- **Minute 4–5 — Cost & Operational Simplicity**: Show the generic TCO comparison (eliminating ADLS Gen2 + Synapse Spark + keeping Dataverse at 1/5) and multi-division workspace isolation.
- **Post-Demo Cleanup Checklist**: Steps to pause dedicated paid Fabric capacity (only after checking no other workspaces depend on it) and never unlink/delete shared resources without checking lineage.

### Step 5 — Public `README.md` (Step-by-Step Demo Showcase Guide)
Create a comprehensive, self-contained root `README.md` designed so anyone cloning this open-source repository can both **deploy the demo from scratch** and **walk an audience step by step through every capability**. The `README.md` MUST include all of the following sections in order:

1. **Overview & Architecture**:
   - Generic problem statement (1/5 hot operational footprint in Dataverse vs 5/5 complete history in OneLake) and clean ASCII/Mermaid architecture diagram.
   - Key verified design principles (why Fabric Link replaces ADLS + Synapse Spark, why OneLake Delta `MERGE` preserves 5/5 history across Dataverse purges, and why Verified Archive + Bulk Delete reclaims 100% Dataverse DB capacity vs LTR).
2. **Prerequisites & Environment Setup**:
   - Required tools (`az`, `pac`, Python 3.10+), roles (Dataverse System Administrator, Fabric Workspace Admin, Capacity Contributor/Admin), and required Fabric tenant settings.
   - Quick-start instructions to copy `config/env-manifest.example.json` → `env-manifest.json` (gitignored) and run Agents 01–05 (or run the scripts/notebooks directly).
3. **Step-by-Step Live Demo Walkthrough (Showcasing the Functionality)**:
   Provide exact numbered demo steps, commands, SQL queries, and expected outputs for each showcase stage:
   - **Demo Step 1 — Verify the 1/5 vs 5/5 Starting Footprint**: Show Dataverse holding only the operational 1/5 slice (e.g., 1,000 policies) while OneLake `gold_policies_unified` holds the full 5/5 (5,000 policies) including the 4/5 legacy migrated history (`bronze_legacy_policies_4of5`). Include the exact SQL query and expected row-count breakdown by `lifecycle_bucket` and `division_code`.
   - **Demo Step 2 — Showcase Seamless Dataverse → OneLake Sync via Fabric Link**:
     - Open canary policy `POL-AUTO-DEMO01` in Dynamics 365 / Dataverse and update `demo_notes` from `Fabric Link baseline` to `Fabric Link synced <UTC>`.
     - Show the Power Apps **Link to Microsoft Fabric** status and the matching zero-copy OneLake shortcut in `lh_dataverse_link`.
     - Run `pl_seamless_sync` / `nb_sync_dataverse_to_onelake` and run `verify_baseline.sql` on the SQL analytics endpoint to display the exact before/after values and timestamps in `gold_policies_unified` (include note on expected Fabric Link latency and pre-staged example guidance).
   - **Demo Step 3 — Showcase the 90-Day Archive, Checksum Verification & Boundary Protection**:
     - Trigger `nb_archive_90d_and_verify` (`RETENTION_DAYS = 90`).
     - Query `archive_audit_ledger` to display the `archive_batch_id`, exact candidate counts, matching `source_sha256 == archive_sha256`, and `VERIFIED_READY_FOR_PURGE` gate status.
     - Explicitly demonstrate the 90-day boundary using the two boundary canaries: `POL-AUTO-EDGE89` (ended 89 days ago — **kept** in Dataverse) vs `POL-AUTO-EDGE91` (ended 91 days ago — **selected & verified** in `archive_policies_cold`).
   - **Demo Step 4 — Showcase Safe Dataverse Cleanout (Dry-Run → Execute → Zero-Loss Reconciliation)**:
     - Run `python src/dataverse/purge/execute_verified_purge.py --batch-id <BATCH_ID>` (default `--dry-run`) to prove safety controls before deletion.
     - Run with `--execute` (or show the equivalent Dataverse Bulk Delete Job flow) to purge only the verified >90-day rows.
     - Run `nb_reconcile_1of5_5of5` and show: (a) Dataverse dropped from 1,000 → 900 (~1/5 active + grace footprint), (b) `POL-AUTO-EDGE91` is gone from Dataverse yet 100% preserved in OneLake `gold_policies_unified` with all pre-purge edits intact, and (c) `archive_audit_ledger` updated to `RECONCILED`.
   - **Demo Step 5 — Showcase Multi-Division Shortcuts, Optional D365 Historical Lookup & Generic TCO**:
     - Query `gold_policies_unified` from the secondary division workspace (`ws-division-auto-analytics`) to prove single-copy OneLake storage with workspace RBAC isolation.
     - *(Optional)* Open the Dataverse Virtual Table in D365 to show read-only access to archived >90-day policy `POL-AUTO-EDGE91` without Dataverse DB storage cost.
     - Run `python src/tco-calculator/generic_tco_model.py` with editable illustrative retail rates to compare 5/5 Dataverse vs Legacy ADLS+Synapse vs 1/5 Dataverse + OneLake.
4. **Verification & Teardown / Cost Control**:
   - How to run offline unit tests (`pytest`), run `scripts/sanitize-check.ps1`, pause dedicated demo Fabric capacities, and safely clean up sandbox resources without affecting shared tenant assets.
5. **Disclaimers & License**:
   - Clear notice that all data is 100% synthetic, all TCO rates are editable illustrative placeholders, and repository is published under the MIT License.

---

## Verification Checklist

- [ ] All offline unit tests in `tests/test_lifecycle_logic.py` pass (`pytest` exit code 0).
- [ ] All 5 live scenarios (S1–S5) verified and recorded in local gitignored `evidence/`.
- [ ] `scripts/sanitize-check.ps1` exits 0 with zero findings across all publishable files.
- [ ] `docs/demo-runbook.md` and `README.md` contain zero customer names, personal names, real tenant IDs, or private pricing.

---

## Final Handback Contract

Return a release readiness report containing:
- **Release Gate Status**: `READY_TO_PUBLISH` | `BLOCKED`
- **Test Summary**: Offline unit test results + Live S1–S5 pass/fail summary.
- **Sanitization Scan Result**: File count scanned, findings = `0`, confirmation that private source files are excluded by `.gitignore` (and reminder to move private files out of the folder before `git push` if desired).
- **Next Action for Repo Owner**: Exact `git init` / `gh repo create` commands to publish cleanly as a public open-source template repository.
