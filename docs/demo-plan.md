# Open-Source Demo Plan: D365, Fabric Link & OneLake Tiered Policy Platform (1/5 Active / 5/5 History)

## 1. Executive Objective

This repository provides a **completely generic, reusable, open-source reference implementation** demonstrating how an enterprise running high-volume contract or policy administration on **Dynamics 365 (Dataverse)** and **Microsoft Fabric OneLake** can:

1. **Keep only ~1/5 (20%) of data in Dataverse** — active policies plus recently ended policies within a configurable **90-day operational grace window** — controlling transactional database storage cost and maximizing CRM/ERP responsiveness.
2. **Maintain 5/5 (100%) of data in OneLake** — a single, unified, analytical Delta Lake copy combining migrated historical records (4/5) with continuously synced operational records (1/5), shared across multiple business-division workspaces via zero-copy **OneLake shortcuts**.
3. **Eliminate redundant infrastructure** — replacing legacy ADLS Gen2 staging accounts, deprecated Synapse Link Delta export, and separate Azure Synapse Spark pools with native **Dataverse Link to Microsoft Fabric** and **Fabric capacities**.
4. **Synchronize operational edits seamlessly** — changes made in Dynamics 365 flow via Fabric Link into a durable OneLake Silver/Gold Delta layer via incremental `MERGE` without losing historical records when rows are later purged from Dataverse.
5. **Archive and purge expired policies safely after 90 days** — using an auditable **Two-Phase Commit ("Archive → Verify Checksum → Purge → Reconcile")** workflow that reclaims Dataverse database capacity with provable zero data loss.

---

## 2. Target Architecture Overview

```text
+-----------------------------------------------------------------------------------+
|                        LEGACY / INITIAL MIGRATION (ONE-TIME)                      |
|  Legacy On-Premises CRM / SQL (5/5 Total History: e.g. 5,000 demo / 15 TB scale)  |
|        |                                                      |                   |
|        | 1/5 Active + <=90d (OP2OL / Data Factory Upsert)     | 4/5 Historical    |
|        v                                                      | (>90d) Direct via |
|  +----------------------------------+                         | SQL Mirroring or  |
|  |   Dynamics 365 / Dataverse       |                         | Copy Job          |
|  |   (Operational Hot Tier: 1/5)    |                         v                   |
|  |   - demo_policy (Track Changes)  |          +-------------------------------+  |
|  |   - demo_policy_event            |          | OneLake Bronze Legacy History |  |
|  |   - Active + 0..90d Expired      |          | (4/5 Pre-Migrated Policies)   |  |
|  +----------------+-----------------+          +---------------+---------------+  |
|                   |  ^                                         |                  |
|   Native Fabric   |  | Read-Only Virtual Table (Optional)      |                  |
|   Link (Delta     |  | lets D365 users view >90d archived      |                  |
|   Parquet + CDF)  |  | policies without Dataverse DB cost      |                  |
|                   v  |                                         |                  |
+----------------------------------------------------------------|------------------+
|                     MICROSOFT FABRIC / ONELAKE (5/5 UNIFIED)   |                  |
|                                                                |                  |
|  +-------------------------------+                             |                  |
|  | lh_dataverse_link (Managed)   |                             |                  |
|  | OneLake Shortcuts -> Live 1/5 |                             |                  |
|  +---------------+---------------+                             |                  |
|                  |                                             |                  |
|                  +--------------------+   +--------------------+                  |
|                                       v   v                                       |
|                  +---------------------------------------------+                  |
|                  |   lh_policy_unified (Medallion Lakehouse)   |                  |
|                  |   1. pl_seamless_sync -> Incremental MERGE  |                  |
|                  |      into silver_policies_5of5 (NO purge    |                  |
|                  |      delete propagation -> 5/5 durable!)    |                  |
|                  |   2. pl_90d_archive_and_purge:              |                  |
|                  |      a) Select Expired/Cancelled > 90 days  |                  |
|                  |      b) Write archive_policies_cold +       |                  |
|                  |         SHA-256 archive_audit_ledger        |                  |
|                  |      c) Trigger Verified Dataverse Purge    |                  |
|                  |      d) Reconcile 1/5 DV vs 5/5 OneLake     |                  |
|                  |   3. gold_policies_unified (Direct Lake)    |                  |
|                  +----------------------+----------------------+                  |
|                                         |                                         |
|            +----------------------------+----------------------------+            |
|            v                            v                            v            |
|  +-------------------+        +-------------------+        +-------------------+  |
|  | Division A (Auto) |        | Division B (Fleet)|        | Executive BI &    |  |
|  | Shortcut Consumer |        | Shortcut Consumer |        | Governance Report |  |
|  +-------------------+        +-------------------+        +-------------------+  |
+-----------------------------------------------------------------------------------+
```

### Why This Design Solves Every Known Platform Pitfall

1. **Why we do NOT rely solely on the Fabric Link Lakehouse for 5/5 history**:
   - Official documentation does not guarantee that records hard-deleted from Dataverse remain in the Fabric Link managed Delta copy (low-latency sync uses Delta deletion vectors).
   - Therefore, `pl_seamless_sync` incrementally `MERGE`s inserts and updates from `lh_dataverse_link` into `lh_policy_unified.silver_policies_5of5` and **ignores purge deletions**, guaranteeing 5/5 durability in OneLake.
2. **Why we use Verified OneLake Archive + Dataverse Bulk Delete instead of Dataverse Long-Term Retention (LTR) alone**:
   - Dataverse LTR compresses retained records by ~50% on average, **still consumes Dataverse database capacity**, requires a Managed Environment, takes 72–96 hours per run, is irreversible, and has relink caveats with low-latency Fabric Link.
   - Purging verified records from Dataverse after committing and checksumming them in OneLake achieves **full Dataverse capacity reclamation (true 1/5 footprint)** while keeping 5/5 analytics-ready in OneLake at low object-storage cost.
   - LTR is still documented as an optional complementary compliance pattern for organizations wanting native in-Dataverse read-only archival.
3. **Why we eliminate ADLS Gen2 + Synapse Spark**:
   - Synapse Link managed Delta export is deprecated for new Dataverse organizations (as of Oct 2026).
   - Native Fabric Link exposes Dataverse tables directly via OneLake shortcuts, and Fabric notebooks/pipelines run on the same Fabric capacity that serves analytics and Power BI — removing double storage and double compute.
4. **Why we scale down the enterprise 1/5 vs 5/5 ratio cleanly for the demo**:
   - Real-world enterprise workloads often see ~3 TB active vs ~15 TB total history (1:5 ratio).
   - The demo defaults to **5,000 synthetic policies** (configurable up to 500,000+ via CLI flag), partitioned identically in a **1/5 operational (1,000 rows)** to **5/5 total (5,000 rows)** ratio so every metric, chart, and purge reconciliation scales linearly and completes in minutes.

---

## 3. Generic Synthetic Data Model (`Contoso Policy Platform`)

All entities, divisions, and records are 100% synthetic:

### Business Divisions (Generic Multi-BU Pattern)
- `AUTO` — Personal Auto Policies
- `FLEET` — Commercial Fleet Contracts
- `WARRANTY` — Extended Asset Warranties
- `SPECIALTY` — Mobility & Value-Add Protection

### Primary Table: `demo_policy` (Dataverse Custom Table, `ChangeTrackingEnabled = true`)
| Column | Type | Purpose |
|---|---|---|
| `demo_policyid` | GUID (PK) | Dataverse primary key |
| `demo_policynumber` | String (Alternate Key) | Deterministic key, e.g., `POL-AUTO-000001` |
| `demo_divisioncode` | Choice / String | `AUTO`, `FLEET`, `WARRANTY`, `SPECIALTY` |
| `demo_holdername` | String | Synthetic name (`Policy Holder 000001`) |
| `demo_assetref` | String | Synthetic asset/vehicle reference (`AST-000001`) |
| `demo_status` | Choice | `Active`, `PendingRenewal`, `Expired`, `Cancelled` |
| `demo_effectivedate` | Date | Policy start date |
| `demo_enddate` | Date | Policy end/termination date (drives 90-day cutoff) |
| `demo_premiumamount` | Currency | Synthetic annual premium |
| `demo_coveragetier` | Choice | `Basic`, `Standard`, `Comprehensive` |
| `demo_archivestate` | Choice | `Live`, `EligibleForArchive`, `VerifiedInOneLake`, `PurgeReady` |
| `demo_archivebatchid` | String | Set during Phase 2a verification prior to purge |
| `demo_notes` | String | Editable non-financial field used during live sync demo |
| `modifiedon` | DateTime (System) | Watermark & latency audit timestamp |

### Child Table: `demo_policyevent` (`ChangeTrackingEnabled = true`)
| Column | Type | Purpose |
|---|---|---|
| `demo_policyeventid` | GUID (PK) | Dataverse primary key |
| `demo_policyid` | Lookup (`demo_policy`) | Parent policy relationship (cascade demo on archive/purge) |
| `demo_eventtype` | Choice | `Issued`, `Endorsement`, `RenewalNotice`, `ClaimOpened`, `Expired` |
| `demo_eventdate` | DateTime | Timestamp of event |
| `demo_eventamount` | Currency | Synthetic event amount |

### Initial Demo Dataset Distribution (Default: 5,000 Policies)
| Cohort | Count | Share | Initial Location | Expected Post-Archive Location |
|---|---|---|---|---|
| **Historical Legacy (> 90 days ended)** | 4,000 | 80% (4/5) | OneLake `bronze_legacy_history` only | OneLake `silver_policies_5of5` + `archive_policies_cold` |
| **Active Policies (`end_date > today`)** | 800 | 16% | Dataverse + Fabric Link → OneLake | Dataverse + OneLake (never archived) |
| **Expired Inside 90-Day Grace (`1..89d` ago)** | 100 | 2% | Dataverse + Fabric Link → OneLake | Dataverse + OneLake (protected by 90-day guard) |
| **Expired Beyond 90-Day Cutoff (`91..180d` ago)** | 100 | 2% | Dataverse (seeded for live purge proof!) | **Archived to OneLake & Purged from Dataverse** |
| **Total Post-Purge** | **900 DV / 5,000 OL** | **~1/5 DV / 5/5 OL** | — | **100% History Preserved, 0% Data Loss** |

*(Optional Track B: For organizations also using Dynamics 365 Finance & Operations, Agent 01 and Agent 03 include an optional ERP companion track linking native `SalesTable` / `CustTable` to prove F&O compatibility alongside Dataverse Customer Engagement tables.)*

---

## 4. Target Open-Source Repository Structure

```text
d365-fabric-platform/
├── AGENTS.md                                      # Master orchestrator & open-source guardrails
├── .gitignore                                     # Excludes private notes, env manifests, secrets, logs
├── README.md                                      # Public quickstart, architecture overview & license
├── LICENSE                                        # MIT License (to be added when publishing)
├── .github/
│   └── agents/
│       ├── 01-environment-preflight.agent.md      # Tenant, D365 sandbox & Fabric workspace setup
│       ├── 02-dataverse-schema-and-seed.agent.md  # Policy schema + 1/5 & 4/5 synthetic seeder
│       ├── 03-fabric-link-and-sync.agent.md       # Fabric Link + Delta MERGE 5/5 sync pipeline
│       ├── 04-archive-and-purge-90d.agent.md      # 90-day archive, checksum ledger & safe purge
│       ├── 05-demo-app-and-reporting.agent.md     # Direct Lake BI, Virtual Table, TCO calculator
│       └── 06-qa-security-and-demo-rehearsal.agent.md # E2E tests, secret scan & executive script
├── config/
│   └── env-manifest.example.json                  # Sanitized configuration template (zero real IDs)
├── docs/
│   ├── demo-plan.md                               # This master architecture & execution blueprint
│   ├── architecture-decisions.md                  # ADRs (Fabric Link vs Synapse, Purge vs LTR, etc.)
│   └── demo-runbook.md                            # 5-minute live executive demo script & fallbacks
├── scripts/
│   ├── sanitize-check.ps1                         # Pre-commit secret/PII/customer-data scanner
│   └── setup-checks.ps1                           # Local CLI & auth preflight helper
├── src/
│   ├── data-generator/
│   │   ├── generate_policies.py                   # Deterministic 5/5 synthetic dataset generator
│   │   └── load_dataverse.py                      # Throttled Dataverse Web API upsert seeder
│   ├── dataverse/
│   │   ├── schema/                                # Solution / table metadata definitions
│   │   └── purge/
│   │       └── execute_verified_purge.py          # Dry-run-first verified purge / Bulk Delete trigger
│   ├── fabric/
│   │   ├── notebooks/
│   │   │   ├── nb_load_legacy_4of5.ipynb          # Initial 4/5 historical load into Medallion Bronze
│   │   │   ├── nb_sync_dataverse_to_onelake.ipynb # Incremental Delta MERGE (1/5 -> 5/5 durable)
│   │   │   ├── nb_archive_90d_and_verify.ipynb    # 90-day selection, cold archive & SHA-256 ledger
│   │   │   └── nb_reconcile_1of5_5of5.ipynb       # Post-purge zero-data-loss reconciliation
│   │   ├── pipelines/
│   │   │   ├── pl_seamless_sync.json              # Scheduled continuous sync orchestration
│   │   │   └── pl_90d_archive_and_purge.json      # Scheduled two-phase archive & purge pipeline
│   │   └── sql/
│   │       ├── verify_baseline.sql                # SQL analytics endpoint verification queries
│   │       └── footprint_kpis.sql                 # 1/5 vs 5/5 footprint & latency KPIs
│   ├── reporting/
│   │   └── semantic-model-spec.md                 # Direct Lake model & dashboard specification
│   └── tco-calculator/
│       └── generic_tco_model.py                   # Parameterized public-rate TCO comparison script
└── tests/
    └── test_lifecycle_logic.py                    # Unit tests for 90-day cutoff, checksums & merge logic
```

---

## 5. Phased Implementation Plan

### Phase 1 — Environment Preflight & Provisioning (`Agent 01`)
- Verify Entra tenant, D365 licenses/capacity, and Fabric capacity (reuse / 60-day trial / explicit-approval F2–F8).
- Provision isolated Sandbox (`d365-policy-demo-sandbox`) and Fabric Workspace (`fabric-policy-lakehouse-demo`).
- Configure Workspace Identity (or Organizational Account fallback) and record all IDs only in local gitignored `env-manifest.json`.

### Phase 2 — Schema & Deterministic 1/5 + 4/5 Synthetic Seeding (`Agent 02`)
- Deploy `demo_policy` and `demo_policyevent` tables with **Track Changes enabled** and alternate key on `demo_policynumber`.
- Generate deterministic 5,000-row dataset (`seed=42`): 4,000 legacy historical rows (>90d) → OneLake Bronze; 1,000 operational rows (800 active, 100 in 1–89d grace window, 100 in 91–180d archive-ready window) → Dataverse.

### Phase 3 — Link to Microsoft Fabric & Seamless 5/5 Sync (`Agent 03`)
- Configure **Link to Microsoft Fabric** selecting ONLY `demo_policy` and `demo_policyevent`.
- Confirm OneLake shortcuts and SQL analytics endpoint resolution in `lh_dataverse_link`.
- Build `lh_policy_unified` with incremental Delta `MERGE` (`nb_sync_dataverse_to_onelake`) and `pl_seamless_sync` so every Dataverse create/update flows seamlessly into `silver_policies_5of5` and `gold_policies_unified`, while never deleting archived history.
- Configure a secondary division workspace (`division-a-analytics`) using **OneLake Shortcuts** to prove zero-copy multi-BU governance.

### Phase 4 — 90-Day Archive, Checksum Verification & Safe Dataverse Cleanout (`Agent 04`)
- Build `nb_archive_90d_and_verify` to identify the 100 policies expired >90 days ago, commit them to `archive_policies_cold`, compute deterministic batch SHA-256 checksums, and write `archive_audit_ledger`.
- Build `execute_verified_purge.py` (with `DRY_RUN=true` default) to purge **only** records matching a verified `archive_batch_id` via Dataverse Bulk Delete / Web API batch delete.
- Build `nb_reconcile_1of5_5of5` to prove Dataverse dropped from 1,000 → 900 (~1/5) while OneLake retained all 5,000 (5/5) with zero missing rows and zero active/grace-window policies touched.

### Phase 5 — Reporting, D365 Historical Lookup & Generic TCO (`Agent 05`)
- Build the Direct Lake Semantic Model & Executive Dashboard (1/5 vs 5/5 ratio, live sync proof, 90-day archive ledger, multi-division views).
- Configure optional **Dataverse Virtual Table** over `lh_policy_unified.gold_policies_unified` so D365 users can view >90-day archived policies read-only inside D365.
- Provide the optional on-demand write-back reference pattern (Fabric Data Factory Upsert / User Data Function) and the generic, editable-rate TCO comparison calculator.

### Phase 6 — QA Verification, Sanitization Gate, Showcase README & Demo Rehearsal (`Agent 06`)
- Execute all 5 end-to-end proof scenarios and capture sanitized before/after evidence.
- Run `scripts/sanitize-check.ps1` to enforce zero customer, personal, tenant, or secret leakage.
- Author a complete, self-contained root `README.md` providing the step-by-step live demo walkthrough (1/5 vs 5/5 baseline → live Dataverse edit & Fabric Link sync → 90-day archive & checksum gate → dry-run & verified purge → zero-loss reconciliation → multi-division shortcuts & TCO) plus teardown instructions.
- Finalize `docs/demo-runbook.md` for a crisp 5-minute live presentation (with pre-staged already-synced record to account for Fabric Link sync windows).

---

## 6. Success Criteria (Definition of Done)

- [ ] **1/5 vs 5/5 Verified**: Dataverse holds only active + <=90d policies; OneLake holds 100% (5/5) with zero storage duplication across division workspaces.
- [ ] **Seamless Sync Proven**: A live edit in Dataverse propagates via Fabric Link and appears in `gold_policies_unified` with verified before/after timestamps.
- [ ] **90-Day Boundary Enforced**: Policies ended 89 days ago remain in Dataverse; policies ended 91+ days ago are archived, checksum-verified, and purged from Dataverse.
- [ ] **Zero Data Loss Proven**: Every purged policy remains queryable in OneLake (and optionally via D365 Virtual Table) with all pre-purge edits preserved.
- [ ] **Step-by-Step Showcase `README.md` Complete**: Root `README.md` guides any open-source user through deployment, all 5 step-by-step live demo stages (with exact queries/commands and expected outputs), testing, and cost-safe teardown.
- [ ] **100% Open-Source Safe**: Automated sanitization scan passes with zero customer names, personal names, real GUIDs, tenant domains, private pricing, or credentials anywhere in tracked files.
