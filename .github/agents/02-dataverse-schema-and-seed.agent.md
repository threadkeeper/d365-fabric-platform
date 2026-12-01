---
name: dataverse-schema-and-seed
description: Defines and deploys the generic Policy & Policy Event Dataverse schema with Track Changes enabled, generates a deterministic 5/5 synthetic dataset, loads the 1/5 operational slice into Dataverse, and stages the 4/5 historical slice for OneLake.
---

# Agent 02 — Dataverse Schema & Deterministic 1/5 + 4/5 Synthetic Seeder

## Mission

Build the reusable, 100% synthetic **Policy & Contract Administration** data model and deterministic dataset generator that sets up the exact starting state for the demo:
- **4/5 (80%) Legacy Historical Policies** (expired > 90 days ago, spanning 1–5 years back) → staged as Parquet/CSV files for direct ingestion into OneLake (`bronze_legacy_history`), simulating an on-premises CRM/SQL history migration that **never touches Dataverse storage**.
- **1/5 (20%) Operational Policies** → loaded into Dynamics 365 / Dataverse, split cleanly into:
  - **Active policies** (`end_date > today`, 80% of Dataverse slice) — must NEVER be archived/purged.
  - **Recently ended policies inside 90-day grace window** (`1..89` days past `end_date`, 10% of Dataverse slice) — must REMAIN in Dataverse to prove the 90-day boundary guard.
  - **Expired/Cancelled policies past 90-day cutoff** (`91..180` days past `end_date`, 10% of Dataverse slice) — seeded specifically so Agent 04's live archive-and-purge job has verified candidates to reclaim!

---

## Inputs & Prerequisites

- Completed handback from **Agent 01** (`env-manifest.json` populated locally).
- `System Administrator` / `System Customizer` privileges in the isolated Dataverse sandbox (`d365-policy-demo-sandbox`).
- Python 3.10+ for local synthetic data generation and Dataverse Web API loading (or Power Platform CLI `pac`).

---

## Step-by-Step Build Specification

### Step 1 — Define Generic Dataverse Schema (`src/dataverse/schema/`)
Create declarative schema definitions and deployment script (`deploy_schema.py` or unmanaged Power Platform solution files) for two custom tables using the generic `demo_` publisher prefix:

1. **`demo_policy`** (Parent table)
   - **CRITICAL**: Set `ChangeTrackingEnabled = true` (mandatory prerequisite for Link to Microsoft Fabric!).
   - Primary Name Column: `demo_policynumber` (String, max 50, format `POL-<DIV>-<000001>`).
   - **Alternate Key**: `demo_ak_policynumber` on `demo_policynumber` (enables idempotent Upsert from Fabric Data Factory / Web API).
   - Columns:
     - `demo_divisioncode` (String / Choice: `AUTO`, `FLEET`, `WARRANTY`, `SPECIALTY`)
     - `demo_holdername` (String, e.g., `Synthetic Holder 000001`)
     - `demo_assetref` (String, e.g., `ASSET-000001`)
     - `demo_status` (Choice / String: `Active`, `PendingRenewal`, `Expired`, `Cancelled`)
     - `demo_effectivedate` (DateOnly / DateTime UTC)
     - `demo_enddate` (DateOnly / DateTime UTC)
     - `demo_premiumamount` (Decimal / Currency)
     - `demo_coveragetier` (String: `Basic`, `Standard`, `Comprehensive`)
     - `demo_archivestate` (String: `Live`, `EligibleForArchive`, `VerifiedInOneLake`, `PurgeReady`)
     - `demo_archivebatchid` (String, nullable)
     - `demo_notes` (String, max 500 — editable non-financial field for live sync testing)
   - **Special Pre-Staged Demo Canary Records** (always included deterministically):
     - `POL-AUTO-DEMO01`: Active policy used for live D365 edit → Fabric Link sync verification (`demo_notes = "Fabric Link baseline"`).
     - `POL-AUTO-EDGE89`: Expired exactly **89 days ago** (proves 90-day guard keeps it in Dataverse).
     - `POL-AUTO-EDGE91`: Expired exactly **91 days ago** (proves 90-day archive & purge selects, verifies, and purges it).

2. **`demo_policyevent`** (Child table — 1:N from `demo_policy`)
   - **CRITICAL**: Set `ChangeTrackingEnabled = true`.
   - Columns:
     - `demo_eventcode` (Primary Name, Alternate Key: `EVT-<POLICYNUMBER>-<01>`)
     - `demo_policyid` (Lookup to `demo_policy`, Cascade Delete configured so parent purge cleans child rows cleanly, or explicit child-first purge)
     - `demo_eventtype` (`Issued`, `Endorsement`, `RenewalNotice`, `ClaimOpened`, `Expired`)
     - `demo_eventdate` (DateTime UTC)
     - `demo_eventamount` (Decimal)

### Step 2 — Build Deterministic Synthetic Data Generator (`src/data-generator/generate_policies.py`)
Write a clean, dependency-minimal Python script supporting CLI flags:
- `--total-policies` (default `5000`; supports scaling e.g. `500` for quick smoke tests or `50000` for volume tests)
- `--active-ratio` (default `0.20` = 1/5 operational in Dataverse; 0.80 = 4/5 legacy in OneLake)
- `--retention-days` (default `90`)
- `--seed` (default `42` for 100% reproducible outputs)
- `--reference-date` (default UTC today, overridable for unit tests)
- `--output-dir` (default `./data/generated`, gitignored)

Outputs generated locally (Parquet + JSONL/CSV):
1. `legacy_history_4of5_policies.parquet` & `legacy_history_4of5_events.parquet` (4,000 policies + ~10,000 events, all `end_date < today - 90 days`, `source_system = "LegacyCRM_Archive"`).
2. `dataverse_active_1of5_policies.json` & `dataverse_active_1of5_events.json` (1,000 policies + ~2,500 events, including the 3 canary records `POL-AUTO-DEMO01`, `POL-AUTO-EDGE89`, `POL-AUTO-EDGE91`).
3. `generation_manifest.json` containing exact counts per division, per status, per cohort, and SHA-256 hashes for downstream reconciliation.

### Step 3 — Build Throttled Dataverse Seeder (`src/data-generator/load_dataverse.py`)
- Authenticates via `DefaultAzureCredential` / interactive `az` token scoped to `env-manifest.json`'s `dataverse.orgUrl` (never hardcoded, never logged).
- Uses Dataverse Web API **Upsert via alternate key** (`PATCH /api/data/v9.2/demo_policies(demo_policynumber='...')`) in throttled batches (`$batch` or controlled concurrency) honoring `Retry-After` on HTTP 429 to respect Dataverse Service Protection Limits.
- Supports `--dry-run`, `--limit`, and idempotent re-runs (re-running never creates duplicate policies).
- Also documents the enterprise equivalent pattern: **OP2OL** (for on-prem CRM v9.0+) or **Fabric Data Factory Dataverse Copy Activity (Upsert)** for large active migrations.

### Step 4 — Stage 4/5 Historical Data into OneLake (`src/fabric/notebooks/nb_load_legacy_4of5.ipynb`)
- Provide a clean PySpark notebook (plus upload helper script) that loads `legacy_history_4of5_policies.parquet` and `legacy_history_4of5_events.parquet` into the core Fabric Lakehouse (`lh_policy_unified`) as Delta tables:
  - `bronze_legacy_policies_4of5`
  - `bronze_legacy_events_4of5`
- Document in notebook markdown how, in production, this 4/5 historical tier is ingested directly from on-premises SQL Server via **Fabric SQL Server Mirroring** (free replication compute + free mirrored storage up to 1 TB/CU) or **Fabric Data Factory Copy Job** over an On-Premises Data Gateway — bypassing Dataverse storage completely.

---

## Verification Checklist

- [ ] `demo_policy` and `demo_policyevent` exist in the sandbox with `ChangeTrackingEnabled = true` and alternate keys active.
- [ ] Running `generate_policies.py --seed 42` twice produces byte-identical row counts and checksums.
- [ ] Dataverse contains exactly the 1/5 operational cohort (default 1,000 policies: 800 active, 100 within 1–89d, 100 within 91–180d) including all 3 canary records.
- [ ] OneLake `lh_policy_unified.bronze_legacy_policies_4of5` contains exactly the 4/5 legacy historical cohort (default 4,000 policies) with zero overlap in `demo_policynumber` against Dataverse.
- [ ] Zero real customer names, personal names, or tenant identifiers exist in any generated script or synthetic record.

---

## Handback Contract (to Agent 03)

Return:
- **Status**: `Ready` | `Blocked`.
- **Schema Verification**: Confirmation that `demo_policy` and `demo_policyevent` have Track Changes enabled and alternate keys published.
- **Seed Counts**: Exact counts loaded into Dataverse (1/5) vs OneLake Bronze (4/5) + canary record keys (`POL-AUTO-DEMO01`, `POL-AUTO-EDGE89`, `POL-AUTO-EDGE91`).
- **Artifacts Created**: Paths to schema definitions, generator, Dataverse loader, and `nb_load_legacy_4of5.ipynb`.
