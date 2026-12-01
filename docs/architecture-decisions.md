# Architecture Decision Records (ADRs)

All decisions below are grounded in official Microsoft Learn platform behavior for Dynamics 365 (Dataverse), Link to Microsoft Fabric, and Microsoft Fabric OneLake.

---

## ADR-01: Native Link to Microsoft Fabric vs Azure Synapse Link (ADLS Gen2 + Synapse Spark)

- **Status**: Accepted
- **Context**: Legacy Dataverse analytics architectures relied on Azure Synapse Link exporting CSV files to ADLS Gen2 and running separate Azure Synapse Spark pools to convert CSV into Delta/Parquet, then copying or duplicating into BI storage.
- **Verified Platform Facts**:
  - Managed Delta/Parquet export via Synapse Link ("Link to Data lake") is **deprecated** and closed to new Dataverse organizations from **October 2026** (existing customers must migrate by December 2027).
  - Native **Link to Microsoft Fabric** maintains an optimized Delta Parquet copy in Dataverse-managed storage and exposes it directly in Fabric via **OneLake shortcuts**, Lakehouse, and SQL analytics endpoint — with cross-region and cross-geography links supported.
- **Decision**: Use **Link to Microsoft Fabric** as the sole Dataverse-to-Fabric replication bridge, eliminating ADLS Gen2 staging accounts, Synapse Spark pools, and custom CSV-to-Parquet pipelines.
- **Consequences**:
  - Linked tables consume **Dataverse database capacity** (`<Table>-Analytics`, ~5×–8× compressed vs. raw OLTP size). During initial wizard setup, Dataverse pre-selects all Track-Changes tables by default — administrators **must explicitly uncheck unneeded business tables** in *Manage tables* to keep only `demo_policy` and `demo_policyevent` linked. Note that a small set of Microsoft system/add-in tables (e.g., `workflow`, `bot`, `desktopflowmodule`, or installed add-in tables) cannot be unlinked.

---

## ADR-02: Durable OneLake Silver/Gold Delta `MERGE` vs Reading Directly from Fabric Link Lakehouse

- **Status**: Accepted
- **Context**: When policies older than 90 days are purged from Dataverse to reclaim transactional database capacity, historical records must remain permanently queryable in the 5/5 OneLake layer.
- **Verified Platform Facts**:
  - Official Microsoft Learn documentation does **not** guarantee that rows hard-deleted in Dataverse remain permanently queryable in the Dataverse-managed Fabric Link Delta copy (low-latency sync uses Delta deletion vectors, and Change Data Feed retains delete events for ~24 hours).
  - Unlinking a Fabric Link deletes the managed Fabric Link Lakehouse.
- **Decision**: Never treat `lh_dataverse_link` as the durable 5/5 archive. Maintain a separate Medallion Lakehouse (`lh_policy_unified`) populated by `nb_sync_dataverse_to_onelake.ipynb` using an incremental, **non-destructive Delta `MERGE`** (inserts & updates only — never `WHEN NOT MATCHED BY SOURCE THEN DELETE`).
- **Consequences**:
  - Purging verified >90-day rows from Dataverse reclaims Dataverse database capacity while leaving 5/5 history 100% intact in `silver_policies_5of5`, `archive_policies_cold`, and `gold_policies_unified`.

---

## ADR-03: OneLake Archive + Verified Dataverse Bulk Delete vs Dataverse Long-Term Retention (LTR)

- **Status**: Accepted
- **Context**: Enterprises need a way to keep Dataverse storage tightly bounded to ~1/5 of total historical volume while preserving 100% auditability and regulatory history.
- **Comparison Based on Verified Platform Facts**:

| Dimension | OneLake Archive + Verified Purge (Recommended Primary) | Dataverse Long-Term Retention (Optional Compliance Tier) |
|---|---|---|
| **Dataverse DB Capacity Reclaimed** | **~100%** of purged rows (true 1/5 footprint) | **~50% average compression**; retained rows still consume Dataverse DB capacity (`Table-Retained`) |
| **Environment Prerequisite** | Works in standard or Managed Dataverse environments | Requires **Managed Environment** (policies are disabled otherwise) |
| **Execution Time** | Minutes (batch archive + checksum + Bulk Delete) | **72–96 hours** per retention policy run |
| **Reversibility & Lifecycle** | Recoverable/re-ingestible from OneLake Delta; safe dry-run gate | **Irreversible** (cannot move retained rows back to live); full environment copy does not copy retained data |
| **Query & Analytics Limits** | Unlimited Direct Lake / Spark / SQL / Virtual Table reads in Fabric | Advanced Find / OData limits: 5 concurrent users, 100 queries/day, single table, no joins (bypassed via Fabric Link) |
| **Low-Latency Fabric Link Caveat** | None (durable copy is owned in `lh_policy_unified`) | Unlinking/relinking onto low-latency sync temporarily hides retained data until Microsoft migrates it |

- **Decision**: Adopt **Two-Phase Commit OneLake Archive + SHA-256 Verification Gate + Verified Dataverse Purge (or native Bulk Delete Job)** as the primary mechanism to achieve the 1/5 Dataverse footprint. Document Dataverse LTR strictly as an optional complementary pattern where native in-Dataverse retention is required for specific regulatory tables.

---

## ADR-04: Direct 4/5 Legacy Historical Ingestion Bypassing Dataverse

- **Status**: Accepted
- **Context**: Loading 4/5 historical (>90-day) records from legacy on-premises CRM/SQL into Dataverse only to archive them immediately wastes Dataverse capacity and API limits.
- **Verified Platform Facts**:
  - **Fabric SQL Server Mirroring** (SQL Server 2016–2022 CDC; SQL Server 2025 via Azure Arc) provides **free replication compute** and **free mirrored storage up to 1 TB per purchased CU** on a running capacity.
  - **Fabric Data Factory Copy Job** supports On-Premises Data Gateways with full, incremental, and merge loads directly into OneLake.
- **Decision**: Route the 4/5 historical slice straight into OneLake (`bronze_legacy_policies_4of5` -> `silver_policies_5of5`), while migrating only the 1/5 active + grace-window slice into Dataverse (via OP2OL for CRM v9.0+ or Data Factory Dataverse Upsert).

---

## ADR-05: Multi-Division Single-Copy Governance via OneLake Shortcuts

- **Status**: Accepted
- **Verified Platform Facts**: OneLake storage is billed pay-as-you-go once in the workspace where the physical Delta data resides. Reading through a OneLake shortcut incurs no duplicate storage fee; compute/transaction CUs bill to the consuming division's workspace capacity.
- **Decision**: Store the single 5/5 physical copy in `ws-d365-policy-core` (`lh_policy_unified`) and expose read-only shortcuts into division workspaces (`ws-division-auto-analytics`, `ws-division-fleet-analytics`) with workspace/OneLake RBAC.

---

## ADR-06: Historical Lookup in D365 & On-Demand Write-Back Patterns

- **Status**: Accepted
- **Verified Platform Facts**:
  - **Dataverse Virtual Tables over Fabric Lakehouse/Warehouse** are GA and **read-only**.
  - **Microsoft Fabric Apps (Rayfin SDK)** currently document connectors for Lakehouse (read), Warehouse / Fabric SQL DB (read/write), and Semantic Model (query) — **there is no native Dataverse connector**.
  - **Fabric Data Factory Dataverse Connector** supports **Upsert** (with alternate keys) using Workspace Identity, Service Principal, or Organizational Account.
  - **Fabric User Data Functions (Python 3.11)** can call external REST APIs using Entra authentication (within 240s runtime / 100s public endpoint / 4 MB request / 30 MB response limits).
- **Decision**: Use a **Dataverse Virtual Table** over `gold_policies_unified` (filtered to `in_dataverse = false`) for zero-DB-cost read-only historical lookup inside D365, and use **Data Factory Upsert** (low-code) or **User Data Functions** (programmable/translytical) for any on-demand Dataverse write-back.

---

## ADR-07: Two-Workspace Security Isolation, PII Threat Posture & Fast Fabric Normalization

- **Status**: Accepted
- **Context**: Regulated financial and mobility workloads frequently handle PII and enforce strict network segmentation, encryption, and least-privilege controls.
- **Verified Platform Facts**:
  - **Link to Microsoft Fabric Network Boundary**: The Fabric workspace directly linked to Dataverse must have **Inbound access = Allow all networks** (workspace-level inbound private links are not currently supported for Fabric Link). **Outbound Access Protection** *can* remain enabled with an explicit allow-list for the Dataverse environment URL.
  - **Encryption & Identity**: Link to Fabric supports secretless **Entra Workspace Identity**, **TLS 1.2/1.3** over Microsoft's private global backbone, **AES-256** encryption at rest, and **Workspace Customer-Managed Keys (CMK)** in Azure Key Vault.
  - **Low-Latency ("Fast Fabric") Behavior**: Preserves empty strings (`""`) rather than converting them to `NULL` (unlike earlier links), writes **INT64** timestamps (not INT96), uses Delta deletion vectors, retains Change Data Feed (CDF) for ~24 hours, and may advance `SinkModifiedOn` without changing `ModifiedOn` during cascading 1:N updates.
- **Decision**:
  1. **Separate Workspaces**: Isolate the Dataverse-linked ingestion workspace (`ws-d365-link`, configured with Entra Workspace Identity, Outbound Access Protection allow-listing only the Dataverse URL, and Workspace CMK) from curated analytics and business-division workspaces (`ws-d365-policy-core`, `ws-division-*`) governed with OneLake RBAC and Purview sensitivity labels.
  2. **PII Risk Controls**: With best-practice hardening, MitM risk is negligible (TLS 1.2/1.3 + Microsoft backbone), DDoS is platform-absorbed, and CVE surface is minimal (100% Microsoft-managed SaaS — no customer VMs or SHIR). The primary residual PII risk is over-broad IAM/RBAC or unnecessary column sync, mitigated via table-selection hygiene, column masking, and least-privilege OneLake roles.
  3. **Fast Fabric Normalization**: `nb_sync_dataverse_to_onelake.ipynb` normalizes `""` vs. `NULL`, watermarks both parent policies and child events (with safe fallback when outages exceed the 24-hour CDF window), and measures true batch lag on newly merged rows only.

---

## ADR-08: Open Multi-Cloud Interoperability & Exit Ramp (Iceberg V2 & Native S3 Copy)

- **Status**: Accepted
- **Context**: Enterprise stakeholders often ask whether standardizing on Microsoft Fabric OneLake creates vendor lock-in if a future division, partner, or analytics team operates on AWS, Snowflake, or Databricks.
- **Verified Platform Facts**:
  - **OneLake Delta-to-Iceberg V2 Virtualization**: OneLake automatically generates virtual Apache Iceberg V2 metadata over Delta Lake tables (`https://onelake.table.fabric.microsoft.com/iceberg`), allowing open Iceberg readers (Spark, Databricks, Snowflake) to read curated Gold tables without duplicating data.
  - **Native Amazon S3 Destination in Fabric Data Factory**: Unlike classic Azure Data Factory Copy Activity (which supports Amazon S3 as source-only and requires Mapping Data Flows to write to S3), **Fabric Data Factory Copy Job & Copy Activity natively support Amazon S3 as a destination (sink)** — writing Snappy-compressed Parquet files (full or incremental) over a **VNet Data Gateway** and VPN/ExpressRoute.
- **Decision**: Maintain durable 5/5 Gold tables (`gold_policies_unified`) in standard Delta Parquet inside `lh_policy_unified`. If any future downstream workload requires AWS S3 files or open Iceberg access, add a **Fabric Copy Job → Amazon S3 (Parquet)** or enable **OneLake Iceberg V2** consumption with **zero changes to Dataverse or the core 1/5 lifecycle**.
