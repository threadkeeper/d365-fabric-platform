# Security, Governance & Resilience Architecture

This document explains all security controls employed in the **Dynamics 365 (Dataverse) + Link to Microsoft Fabric + OneLake** reference architecture, how each pillar minimizes the attack surface for regulated/PII workloads, and why the platform requires **minimal ongoing security management** from the customer.

> **Related Docs:** [Executive Overview (README.md)](./README.md) · [Technical Deep Dive (TECHNICAL.md)](./TECHNICAL.md) · [Architecture Decisions (docs/architecture-decisions.md)](./docs/architecture-decisions.md)

---

## 1. Why the Attack Surface & Operational Overhead Stay Minimal

Traditional D365-to-analytics designs introduce multiple self-managed components — Azure Data Lake Gen2 landing zones, storage account keys or SAS tokens, Azure Synapse Spark clusters, custom ETL bridge services, and CSV-to-Parquet staging folders. Every extra hop multiplies the endpoints, credentials, patches, and data copies a customer must secure.

This architecture eliminates those layers by running **100% on Microsoft-managed SaaS runtimes** with **zero intermediate staging**:

| Responsibility Area | Managed Automatically by Microsoft (Zero Customer Ops) | Customer Configure-Once (Set & Forget) |
|---|---|---|
| **Infrastructure & OS Patching** | Dataverse, Fabric Spark, OneLake, Direct Lake, and Data Factory runtimes continuously patched and hardened by Microsoft | None — zero VMs, zero clusters, zero OS patching |
| **Transport & Backbone Encryption** | Mandatory TLS 1.2/1.3 over Microsoft's private global backbone | None — enforced natively |
| **Data-at-Rest Encryption** | AES-256 encryption enabled by default across Dataverse and OneLake | Optional: attach **Azure Key Vault Premium (CMK)** with automated key rotation |
| **Service-to-Service Auth** | Secretless **Microsoft Entra Workspace Identity** token minting & rotation | Grant scoped Dataverse App User role once during setup |
| **Network Isolation** | Built-in DDoS protection, Workspace Private Link, and Outbound Access Protection enforcement | Enable Two-Workspace topology & Private Endpoints once in Landing Zone |
| **Data Governance & DLP** | Automatic sensitivity label inheritance from OneLake → Semantic Model → Power BI / Excel exports | Define **Microsoft Purview** labels, Entra groups & OneLake RBAC roles |
| **Disaster Recovery & Rollback** | Geo-redundant OneLake BCDR replication & Delta ACID transaction logs | Enable OneLake BCDR toggle & Git CI/CD branches (`Dev → UAT → Prod`) |

---

## 2. Security Pillars

### Pillar 1 — Identity & Access Management (Zero Secrets)
- **Secretless Authentication Everywhere:** Dynamics 365 ↔ Fabric Link and Fabric internal pipelines authenticate using **Microsoft Entra Workspace Identity** (managed identity). There are **zero static passwords, zero client secrets, zero SAS tokens, and zero storage account keys** to rotate or leak.
- **Least-Privilege Separation of Duties:**
  - **Ingestion Workspace (`ws-d365-link`):** Restricted strictly to the platform identity and platform administrators — **zero business or analyst users**.
  - **Core Platform Workspace (`ws-d365-policy-core`):** Governed by platform engineering roles via Entra Security Groups.
  - **Business Division Workspaces (`ws-division-*`):** Analysts consume only their division's slice via zero-copy **OneLake Shortcuts**, **OneLake Data Access Roles (RBAC)**, and **Row-Level Security (RLS) / Object-Level Security (OLS)**.
- **Privileged Access Governance:** Enforce **Microsoft Entra Privileged Identity Management (PIM)** for just-in-time admin elevation and **Conditional Access + phishing-resistant MFA** for all human access.

---

### Pillar 2 — Network Security & Perimeter Isolation (Two-Workspace Pattern)
> **Verified Platform Fact:** Native **Dataverse Link to Microsoft Fabric** requires Microsoft's Dataverse service to reach the linked ingestion workspace over the Microsoft backbone and does **not** currently support blocking all inbound public traffic via Private Link directly on that linked workspace.

To achieve enterprise-grade perimeter isolation **without breaking native Fabric Link**, this architecture enforces a **Two-Workspace Isolation Pattern**:

1. **Tier 1 — Isolated Ingestion Workspace (`ws-d365-link`):**
   - Hosts **only** the Microsoft-managed Fabric Link shortcuts (`lh_dataverse_link`) — no dashboards, no notebooks, no end users.
   - **Inbound:** Encrypted TLS 1.2/1.3 over the Microsoft backbone (Dataverse governance boundary).
   - **Outbound:** Locked down with **Fabric Workspace Outbound Access Protection (OAP)**, explicitly allow-listing **only** the organization's Dataverse Org URL and internal OneLake shortcuts — blocking data exfiltration to arbitrary external endpoints.
2. **Tier 2 — Curated Core & Business Division Workspaces (`ws-d365-policy-core`, `ws-division-*`):**
   - **Inbound Private Ingress:** Locked behind **Workspace-Level Private Link + Private DNS Zones** into the customer's Azure Landing Zone spoke VNet (reachable only via corporate ExpressRoute / VPN / private hub).
   - **Outbound Private Egress:** Uses **Managed Private Endpoints** for private Azure resources (Key Vault, Log Analytics) and a **Fabric VNet Data Gateway** over ExpressRoute/VPN for any one-time on-premises legacy SQL take-on.

---

### Pillar 3 — Data Protection, Encryption & Information Governance
- **Encryption in Transit:** TLS 1.2/1.3 enforced on all Dataverse Web API, Fabric Link, OneLake, SQL Analytics Endpoint, and Power BI traffic.
- **Encryption at Rest & Customer-Managed Keys (CMK):** All OneLake Delta Parquet files and Dataverse stores are encrypted at rest with **AES-256**. Organizations requiring cryptographic control add **Azure Key Vault Premium (FIPS 140-2 Level 2/3 HSM)** for **Fabric Workspace CMK** — providing automated key rotation and instant revocation control.
- **End-to-End Microsoft Purview Protection:**
  - Sensitivity labels (e.g., `Confidential — Internal`) applied on OneLake Lakehouses propagate automatically downstream to **Direct Lake Semantic Models**, **Power BI reports**, and exported Excel/PDF files.
  - **Purview Data Loss Prevention (DLP)** policies detect PII patterns and alert or block unauthorized external sharing.
- **Scoped Table Minimization:** Power Apps **Link to Fabric → Manage tables** is explicitly scoped to only required operational tables (never linking unused system or HR/sensitive tables), shrinking both the PII exposure surface and Dataverse `<Table>-Analytics` capacity.

---

### Pillar 4 — Data Integrity, Verified Clean-Up & Anti-Tampering
Because this architecture removes aged records from Dynamics 365 while keeping 100% history in OneLake, **data integrity is treated as a first-class security control**:

- **Two-Phase Commit Archive with SHA-256 Verification Gate:**
  - *Phase 1 (Archive & Verify):* Eligible records past the business retention cutoff are committed to OneLake archive tables and cryptographically compared against source records using deterministic **SHA-256 hashes** recorded in `archive_audit_ledger`.
  - *Phase 2 (Verified Clean-Up):* Dataverse clean-up refuses to execute unless the batch status is `VERIFIED_READY_FOR_PURGE` and source-vs-archive SHA-256 hashes match 100%.
- **Safe-by-Default Execution (`--dry-run`):** Clean-up scripts default to non-destructive preview mode (`--execute` is explicitly required) and re-verify each record's live status in Dataverse immediately before deletion so recently reactivated policies are never purged.
- **Non-Destructive Incremental Sync:** Native Fabric Link converts purged Dataverse records into `IsDelete = 1` tombstones (`NULL` business fields). Our incremental Delta `MERGE` explicitly filters out deletions so the durable 5/5 OneLake Lakehouse never loses historical data.

---

### Pillar 5 — Monitoring, Threat Detection & Auditability
- **Centralized Security Telemetry:** Stream **OneLake Diagnostics**, **Fabric Activity Logs**, **Key Vault audit logs**, and **Dataverse audit logs** into **Azure Monitor / Log Analytics** (and Microsoft Sentinel if deployed).
- **Operational & Integrity Alerting:**
  - Power Apps **Link to Fabric Monitoring Dashboard** tracks `<60 min` SLA health and 7-day history out of the box.
  - Fabric Data Factory pipeline alerts trigger immediately on any `pl_seamless_sync` or archive/reconciliation failure.
  - `archive_audit_ledger` provides an immutable, queryable record of every archive batch, row count, SHA-256 hash, Delta commit version, and reconciliation timestamp.

---

### Pillar 6 — Business Continuity, Disaster Recovery (BCDR) & Self-Healing
- **OneLake BCDR Geo-Redundancy:** Cross-region replication protects the durable 5/5 OneLake Lakehouse against regional outages with zero manual backup jobs.
- **Delta Lake ACID Time Travel:** Every write to Bronze, Silver, Gold, and Archive tables is versioned in the Delta transaction log, enabling instant point-in-time rollback if an upstream data issue ever needs reversal.
- **Graceful Self-Healing After Outages:** Incremental sync tracks its committed watermark in `sync_control_watermarks` and re-reads with a 5-minute safety overlap using idempotent Delta `MERGE`. After a capacity pause, failed pipeline, or >24-hour outage, the next run automatically reconciles every missed change with **zero duplicates and zero manual repair**.
- **Code & Configuration Resilience:** **Fabric Git Integration** (Azure DevOps / GitHub) versions notebooks, pipelines, semantic models, and reports across `Dev → UAT → Prod` with pull-request approval gates.

---

## 3. Realistic Threat & Attack Surface Assessment (PII-Aware)

When deployed following the controls in this document, here is the realistic threat profile for sensitive/PII policy data:

| Threat Vector | Residual Risk | Primary Built-In Mitigations |
|---|---|---|
| **Credential Theft / Leaked Secrets** | **Very Low** | Secretless Entra Workspace Identity; zero SAS tokens, client secrets, or storage keys in pipelines or code; MFA + PIM for admins. |
| **OS / Cluster CVE Exploitation** | **Very Low** | 100% Microsoft-managed SaaS (Dataverse + Fabric); zero customer-managed VMs, Spark nodes, or self-hosted integration bridges to patch. |
| **Man-in-the-Middle (MitM)** | **Very Low** | Enforced TLS 1.2/1.3 over Microsoft's private backbone + Workspace Private Link / Private DNS on all curated and consumer workspaces. |
| **DDoS Attacks** | **Very Low** | Absorbed by Microsoft Azure / Power Platform global edge DDoS protection; curated analytics workspaces are private-only. |
| **Data Exfiltration (EXFIL)** | **Low** | Outbound Access Protection on the ingestion workspace; Workspace Private Link + OneLake RBAC/RLS on curated workspaces; Purview sensitivity labels & DLP on exports. *(Residual risk is primarily compromised insider accounts — mitigated via Conditional Access, PIM, and Sentinel alerting.)* |
| **Accidental or Malicious Mass Deletion** | **Very Low** | Non-destructive Delta `MERGE` blocks delete propagation from D365; `--dry-run` default + SHA-256 verification gate; Delta Time Travel rollback + OneLake BCDR. |
| **Cross-Division Data Leakage** | **Very Low** | Single physical 5/5 copy governed by isolated division workspaces, OneLake Data Access Roles (RBAC), and Direct Lake RLS. |

---

## 4. Repository & Software Supply-Chain Hygiene

This open-source repository enforces automated security checks before every commit:
- **Automated Secret, GUID & PII Scanner:** [`scripts/sanitize-check.ps1`](./scripts/sanitize-check.ps1) scans all tracked files and blocks any commit containing bearer tokens, secrets, real tenant/subscription/workspace GUIDs, live org URLs, or confidential markers.
- **Strict Local Exclusion (`.gitignore`):** Live environment manifests (`env-manifest.json`), `.env`, local logs, generated synthetic data, and private notes are excluded from version control. Only parameterized `*.example` templates are committed.
- **Zero-Dependency Core Scripts:** Core Python scripts and offline unit tests use only the Python standard library by default, minimizing third-party dependency risk. Enterprise proxy templates (`.npmrc.example`, `uv.toml.example`) are provided for environments routing optional packages through approved internal feeds.

---

## 5. Reporting a Security Issue

If you discover a security concern or potential vulnerability in this reference implementation:
1. **Do not** open a public GitHub issue with sensitive details, credentials, or live tenant identifiers.
2. Report it privately using **GitHub Security Advisories** on this repository (`Security → Advisories → Report a vulnerability`).
3. Include a clear description of the issue and steps to reproduce using synthetic data only.
