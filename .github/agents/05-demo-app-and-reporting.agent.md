---
name: demo-app-and-reporting
description: Builds the executive Power BI Direct Lake dashboard, optional D365 Virtual Table for read-only historical lookup in OneLake, optional on-demand Dataverse write-back prototype, and a generic public-rate TCO comparison calculator.
---

# Agent 05 — Executive Reporting, Historical Lookup & Generic TCO Model

## Mission

Build the presentation and business-value layer that makes the **1/5 Active Dataverse + 5/5 OneLake** architecture immediately tangible for technical and executive stakeholders:
1. **Direct Lake Semantic Model & Executive Dashboard** proving the 1/5 vs 5/5 ratio, live Fabric Link sync latency, 90-day archive audit ledger, and multi-division workspace isolation.
2. **Seamless Read-Only Historical Lookup inside D365** using a **Dataverse Virtual Table over Fabric Lakehouse** (GA) so service agents can view >90-day archived policies without paying Dataverse DB storage for them.
3. **Optional On-Demand Interaction Prototype** accurately implementing verified Microsoft patterns (Fabric Data Factory Dataverse Upsert or Fabric User Data Function calling Dataverse Web API — never claiming a nonexistent native Dataverse connector in Fabric Apps).
4. **Generic Public-Rate TCO & Sizing Calculator** (`src/tco-calculator/generic_tco_model.py`) comparing 3 architectures using editable public/placeholder inputs (zero customer pricing or negotiated discounts).

---

## Inputs & Prerequisites

- Completed handback from **Agent 03** (`gold_policies_unified`, `gold_footprint_metrics`) and **Agent 04** (`archive_audit_ledger`, `archive_policies_cold`).
- Power BI / Fabric licensing verified in Agent 01. Keep working SQL analytics endpoint queries as a guaranteed fallback even if Power BI sharing is restricted.

---

## Step-by-Step Build Specification

### Step 1 — Direct Lake Semantic Model & Executive Report Spec (`src/reporting/`)
Create `src/reporting/semantic-model-spec.md` and supporting SQL views/measures (or PBIP/TMDL definition if authoring locally) over `lh_policy_unified`:

**Core Tables in Semantic Model**:
- `gold_policies_unified` (5/5 complete history across all divisions)
- `gold_footprint_metrics` (time-series snapshots before & after 90-day purge)
- `archive_audit_ledger` (checksum-verified archive batches)

**Key DAX Measures**:
- `Total Policies (5/5 OneLake)` = `COUNTROWS(gold_policies_unified)`
- `Operational Policies (1/5 Dataverse)` = `CALCULATE(COUNTROWS(gold_policies_unified), gold_policies_unified[in_dataverse] = TRUE())`
- `Archived Policies (OneLake Only)` = `CALCULATE(COUNTROWS(gold_policies_unified), gold_policies_unified[in_dataverse] = FALSE())`
- `Dataverse Footprint Ratio %` = `DIVIDE([Operational Policies (1/5 Dataverse)], [Total Policies (5/5 OneLake)])`
- `Verified Zero-Loss Batches` = `CALCULATE(COUNTROWS(archive_audit_ledger), archive_audit_ledger[purge_status] = "RECONCILED")`

**4-Page Executive Report Layout**:
1. **Page 1 — 1/5 vs 5/5 Storage Efficiency Overview**: KPI cards (`1/5 Operational`, `5/5 Complete History`, `Dataverse Capacity Avoided %`), stacked bar by Business Division (`AUTO`, `FLEET`, `WARRANTY`, `SPECIALTY`), before/after purge trend line.
2. **Page 2 — Seamless Fabric Link Sync Monitor**: Recent synced edits table (highlighting `POL-AUTO-DEMO01`), `source_modified_utc` vs `last_synced_to_onelake_utc` latency distribution, Fabric Link mode indicator.
3. **Page 3 — 90-Day Archive & Purge Audit Trail**: `archive_audit_ledger` table showing Batch ID, Cutoff Date, Policy Count, Event Count, SHA-256 Match status (`PASS`), and Purge Status (`RECONCILED`), plus canary check (`POL-AUTO-EDGE89` retained vs `POL-AUTO-EDGE91` archived).
4. **Page 4 — Multi-Division Unified Analytics**: Cross-division policy portfolio analytics over full 5-year history (5/5) proving zero-copy OneLake shortcut consumption.

### Step 2 — Optional D365 Read-Only Archived Policy Lookup (Dataverse Virtual Table)
Create `docs/d365-virtual-table-setup.md` with step-by-step instructions to expose `lh_policy_unified.gold_policies_unified` (filtered to `in_dataverse = false`, i.e., archived >90d policies) back into Dynamics 365 as a **read-only Dataverse Virtual Table**:
- Uses Microsoft's GA **Build apps with insights from Fabric (Virtual Tables)** capability.
- Proves to business users that purging >90-day policies from Dataverse does **NOT** blind CRM agents — they can still search and view historical policies inside D365 on demand while paying **$0 in Dataverse database capacity** for those historical rows!

### Step 3 — Optional On-Demand Update Prototype (`src/udf/` & `docs/on-demand-writeback-patterns.md`)
Document and optionally scaffold the verified patterns for triggering an on-demand read/update against Dataverse from Fabric:
- **Verified Platform Fact**: Microsoft Fabric Apps (Rayfin SDK) currently document connectors for Lakehouse (read), Warehouse / Fabric SQL DB (read/write), and Semantic Model (query) — **no native Dataverse connector exists today**.
- **Supported Pattern 1 (Recommended Low-Code / Production)**: **Fabric Data Factory Pipeline with Dataverse Copy Activity (Upsert)** using alternate key `demo_policynumber` and Workspace Identity auth.
- **Supported Pattern 2 (Programmable / Translytical)**: **Fabric User Data Function (Python 3.11)** obtaining a scoped Entra token to invoke the Dataverse Web API (`PATCH /api/data/v9.2/demo_policies(demo_policynumber='...')`), callable from pipelines, Power BI Translytical Task Flows, or REST clients (respecting UDF limits: 240s runtime / 100s public endpoint, 4 MB request, 30 MB response).
- Include a clean, parameterized sample Python UDF template (`src/udf/dataverse_on_demand_upsert.py`) using placeholder endpoints and zero hardcoded credentials.

### Step 4 — Generic Editable-Rate TCO Comparison Calculator (`src/tco-calculator/generic_tco_model.py`)
Build a self-contained Python CLI + Markdown report generator that compares **3 architectural options** over 1, 3, and 5 years using **user-supplied / illustrative public retail rate parameters** (NEVER any customer-specific pricing, private discounts, or deal numbers!):

- **Option 1 — Baseline (All 5/5 in Dataverse)**: Stores 100% of active + historical data in Dataverse DB capacity.
- **Option 2 — Legacy Split (1/5 Dataverse + ADLS Gen2 + Synapse Spark + Separate Fabric)**: Pays for duplicate ADLS + OneLake storage and separate Synapse Spark pools + Fabric capacity.
- **Option 3 — Recommended (1/5 Dataverse + Fabric Link + Single-Copy OneLake)**: Consolidates Spark & BI onto Fabric capacity (with optional Pay-As-You-Go vs 1-Year Reservation comparison toggle), eliminates duplicate ADLS landing zone, and uses single-copy OneLake hot/cold storage shared via shortcuts.

All inputs (total TB, active ratio default `0.20`, annual growth %, daily change %, public Dataverse GB rate, public Fabric CU rate, public OneLake GB rate, reservation discount %, contingency %) MUST be passed via CLI flags or an editable `config/tco-assumptions.example.json` file with clearly labeled *"Illustrative public list-price placeholder — replace with your Azure Pricing Calculator / Volume Licensing rates"* disclaimers.

---

## Verification Checklist

- [ ] Direct Lake semantic model or SQL reporting views return accurate 1/5 vs 5/5 KPIs matching Agent 04 reconciliation numbers.
- [ ] Optional Virtual Table guide accurately reflects GA read-only behavior.
- [ ] Optional on-demand write-back docs accurately reflect Microsoft Learn facts (no native Fabric App Dataverse connector).
- [ ] `generic_tco_model.py` runs cleanly with default illustrative inputs and produces a Markdown comparison table with zero customer names or confidential pricing.

---

## Handback Contract (to Agent 06)

Return:
- **Status**: `Ready` | `Blocked`.
- **Reporting Artifacts**: Links/paths to semantic model spec, SQL KPI queries, Virtual Table guide, UDF template, and TCO calculator output.
- **Verified KPI Snapshot**: Operational count (1/5), Total OneLake count (5/5), Archive ratio %, Reconciled batch count.
