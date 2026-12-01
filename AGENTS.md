# AGENTS.md — D365, Fabric Link & OneLake Tiered Policy Platform Demo

This repository contains a **generic, open-source reference architecture and repeatable demo** proving how to run a high-volume policy/contract administration workload across **Dynamics 365 (Dataverse)**, **Link to Microsoft Fabric**, and **Microsoft Fabric OneLake**:

- **1/5 Operational Footprint in Dataverse**: Only active policies and recently ended policies inside a configurable **90-day operational grace window** remain in Dataverse transactional storage.
- **5/5 Complete Historical Footprint in OneLake**: All historical and active policies live in a single, durable, versioned OneLake Delta Lakehouse (no duplicate ADLS Gen2 landing zones, no legacy Azure Synapse Spark pools, no custom CSV-to-Parquet pipelines).
- **Seamless Sync (Dataverse → OneLake)**: Native **Link to Microsoft Fabric** replicates operational changes continuously into Fabric via OneLake shortcuts; an incremental Delta `MERGE` preserves every insert and update into the unified 5/5 history layer without propagating purge deletions.
- **Safe 90-Day Archive, Verify & Purge**: A two-phase lifecycle workflow archives expired/cancelled policies older than 90 days into OneLake cold Delta storage, verifies row counts and deterministic checksums in an audit ledger, and only then purges the verified records from Dataverse to reclaim database capacity.

---

## 1. Strict Open-Source & Security Guardrails (Non-Negotiable)

Every agent operating in this repository **MUST** enforce these rules on every generated file, script, notebook, comment, diagram, and commit:

1. **Zero Customer or Organization Data**: Never include any real customer name, brand, division, partner, vendor, or commercial engagement details. Use only generic names (e.g., `Contoso Policy Platform`, `Division A — Auto`, `Division B — Fleet`, `Division C — Warranty`, `Division D — Specialty`).
2. **Zero Personal Identifiers**: Never include real people's names, email addresses, UPNs, phone numbers, or meeting notes. Use synthetic placeholders such as `admin@<TENANT_DOMAIN>` or `Synthetic Holder 0001`.
3. **Zero Live Tenant / Subscription / Environment IDs in Tracked Files**: Never commit Entra Tenant IDs, Azure Subscription IDs, Dataverse Org URLs, Fabric Workspace/Capacity/Lakehouse GUIDs, or CDX links. Store live runtime values exclusively in gitignored local files (`env-manifest.json` or `.env`) and commit only parameterized templates (`*.example.json`, `.env.example`).
4. **Zero Credentials or Secrets**: Never print, log, embed, or pass bearer tokens, passwords, client secrets, SAS tokens, or connection strings. Prefer **Workspace Identity** or interactive **Organizational Account** sign-in with MFA.
5. **Zero Negotiated Pricing**: Any cost-comparison model must use editable public retail rate inputs or clearly labeled illustrative placeholders — never customer quotes, private discounts, or contract terms.
6. **Never Modify Shared or Default Environments**: Never target a tenant's default Dataverse environment, hydrated demo environment, or shared production Fabric capacity. Always use an isolated sandbox and dedicated workspace.
7. **Approved Microsoft Package-Manager Proxy Only**: Whenever installing or restoring packages via `npm`, `pip`, `uv`, `NuGet`, or any other library/package manager in a Microsoft environment, route **all** package traffic exclusively through the **approved Microsoft package proxy / internal mirrored feed** (configured via gitignored local `.npmrc`, `uv.toml`, `pip.ini`/`pip.conf`, or environment variables from `.env.example`). Never bypass the approved proxy to pull directly from unproxied public registries (`registry.npmjs.org`, `pypi.org`), and never commit internal proxy URLs, PATs, or credentials to tracked files — commit only `*.example` templates with `<PLACEHOLDER>` tokens. Core offline Python scripts and unit tests in this repo remain Python standard-library compatible so they run with zero external package downloads by default.

---

## 2. Verified Platform Facts & Architectural Constraints

All agents must design strictly within verified Microsoft platform behavior (grounded in official Microsoft Learn documentation):

| Area | Verified Fact | Design Impact in This Demo |
|---|---|---|
| **Link to Microsoft Fabric** | Dataverse maintains a Delta Parquet analytical copy in Dataverse-managed storage and exposes it in Fabric via OneLake shortcuts (Lakehouse + SQL analytics endpoint). Cross-region and cross-geography links are supported. | Eliminates separate ADLS Gen2 + Synapse Spark + CSV ETL. Same-region is recommended for latency/residency, not a hard blocker. |
| **Synapse Link Delta Deprecation** | Managed Delta/Parquet export via Synapse Link ("Link to Data lake") is closed to new Dataverse orgs from Oct 2026 (CSV remains). | Fabric Link is the strategic primary path for new deployments. |
| **Dataverse Capacity Impact** | Fabric Link linked tables consume **Dataverse database capacity** (`<Table>-Analytics`). Keeping linked tables scoped to the 1/5 active footprint is critical. | Select **only** the required demo tables in Fabric Link; never link unneeded tables from a hydrated environment. |
| **Delete Handling in Fabric Link** | Physical delete propagation in the Fabric Link shortcut copy (using Delta deletion vectors in low-latency mode) cannot be relied upon to preserve deleted history. Change Data Feed retains changes for ~24 hours. | **Critical**: Never treat the Fabric Link Lakehouse alone as the 5/5 archive. Always run an incremental **OneLake Delta `MERGE`** into a durable OneLake Lakehouse (`lh_policy_unified`) that **retains rows after Dataverse purge**. |
| **Sync Latency** | Standard updates can take up to ~60 minutes (longer on large initial loads); low-latency sync engine is rolling out as default for new links. | Never promise sub-second sync in live demos. Pre-stage one already-synced record + timestamped evidence alongside live changes. |
| **Dataverse Long-Term Retention (LTR)** | Requires a **Managed Environment**, compresses retained data by ~50% (still consumes Dataverse DB capacity), is read-only/irreversible, takes 72–96 hours per run, and has relink caveats with low-latency Fabric Link. | Document LTR as an optional compliance tier, but use **OneLake Archive + Verified Dataverse Bulk Delete** as the primary mechanism to actually reclaim Dataverse capacity down to the 1/5 footprint. |
| **Legacy History Ingestion (4/5)** | Fabric **SQL Server Mirroring** (SQL 2016–2022 CDC, SQL 2025 via Arc) offers free replication compute and free mirrored storage up to **1 TB per purchased CU**; **Copy Job** supports on-prem gateway full/incremental loads. | Seed the 4/5 historical policies directly into OneLake without ever touching Dataverse storage. |
| **Multi-Division Sharing** | OneLake shortcuts share a single physical copy across workspaces; storage is billed once where data resides, and compute/transactions bill to the consumer workspace's capacity. | Showcase single-copy 5/5 storage shared across business-division workspaces via OneLake shortcuts and RBAC. |
| **Read-Only History in D365** | **Dataverse Virtual Tables over Fabric Lakehouse/Warehouse** are GA and read-only. | Allows D365 users to look up >90-day archived policies from OneLake without keeping them in Dataverse DB storage. |
| **On-Demand App Write-Back** | **Fabric Apps** currently have no native Dataverse connector. **Fabric Data Factory Dataverse connector** supports Upsert (pipeline Copy activity & Copy job), and **User Data Functions** (Python 3.11) can call external REST APIs with Entra auth. | Use Data Factory Upsert or a User Data Function calling the Dataverse Web API for any on-demand write-back prototype; do not assume a native Fabric App Dataverse connector. |

---

## 3. Agent Roster & Execution Sequence

Execute the specialist agents in `.github/agents/` in order. Each agent produces a verifiable handoff before the next begins:

| Order | Agent File | Responsibility | Primary Output |
|---|---|---|---|
| **1** | [01-environment-preflight.agent.md](./.github/agents/01-environment-preflight.agent.md) | Verify tenant/permissions, provision isolated D365 Sandbox & Fabric Workspace/Capacity, configure Workspace Identity. | Local `env-manifest.json` (gitignored) + `config/env-manifest.example.json` |
| **2** | [02-dataverse-schema-and-seed.agent.md](./.github/agents/02-dataverse-schema-and-seed.agent.md) | Deploy generic Policy schema with Track Changes; generate deterministic 5/5 synthetic data; load 1/5 into Dataverse and 4/5 into OneLake legacy bronze. | `src/dataverse/` schema + `src/data-generator/` seeder |
| **3** | [03-fabric-link-and-sync.agent.md](./.github/agents/03-fabric-link-and-sync.agent.md) | Configure Link to Microsoft Fabric, verify shortcuts & SQL endpoint, build `lh_policy_unified` Medallion Delta tables, incremental `MERGE` notebook, and `pl_seamless_sync` pipeline. | `src/fabric/notebooks/nb_sync_dataverse_to_onelake.ipynb` + `src/fabric/pipelines/` + `src/fabric/sql/` |
| **4** | [04-archive-and-purge-90d.agent.md](./.github/agents/04-archive-and-purge-90d.agent.md) | Build the Two-Phase 90-Day Archive, Checksum Verification Ledger, Verified Dataverse Bulk Delete / Purge automation (`DRY_RUN` safe), and Post-Purge Reconciliation. | `src/fabric/notebooks/nb_archive_90d_*.ipynb` + `src/dataverse/purge/` + `pl_90d_archive_and_purge` |
| **5** | [05-demo-app-and-reporting.agent.md](./.github/agents/05-demo-app-and-reporting.agent.md) | Build Power BI Direct Lake footprint & audit dashboard, optional D365 Virtual Table for archived policy lookup, optional on-demand write-back prototype, and generic TCO calculator. | `src/reporting/` + `src/tco-calculator/` + optional `src/udf/` |
| **6** | [06-qa-security-and-demo-rehearsal.agent.md](./.github/agents/06-qa-security-and-demo-rehearsal.agent.md) | Run the 5-scenario end-to-end verification suite, execute automated secret/PII/customer-name sanitization scan, build the step-by-step showcase `README.md`, and verify the executive rehearsal runbook. | `README.md` + `tests/` + `scripts/sanitize-check.ps1` + `docs/demo-runbook.md` |

---

## 4. Architecture Blueprint Reference

See [docs/demo-plan.md](./docs/demo-plan.md) for the complete open-source repository layout, data model, 1/5 vs 5/5 lifecycle flow, verification matrix, and presenter guide.

---

## 5. Required Pre-Commit Gate

Before any commit or publication to GitHub:
1. Run the sanitization check script (`scripts/sanitize-check.ps1` once created by Agent 06) and confirm zero matches for private keywords, GUIDs, tenant domains, or secrets.
2. Confirm `.gitignore` excludes all local manifests, logs, screenshots with tenant info, and any private source notes.
3. Confirm all code and markdown references use placeholder tokens (`<TENANT_DOMAIN>`, `<DATAVERSE_URL>`, `<WORKSPACE_ID>`, `<CAPACITY_NAME>`).
