# Dynamics 365 + Microsoft Fabric OneLake — Tiered Policy Platform

> **Executive Overview** · See **[TECHNICAL.md](./TECHNICAL.md)** for engineering internals & CLI setup, and **[SECURITY.md](./SECURITY.md)** for the complete security pillars & threat model.

- **Adapting this solution:** [Customisation guide](./Customisation.md) for table-specific lifecycle rules, migration planning, AI-assisted delivery, and QA/UAT release gates.

---

## 1. Purpose of This Project

High-volume policy and contract systems quickly accumulate years of closed records. Keeping all of that history inside Dynamics 365 inflates database storage costs and slows down day-to-day operations.

This working reference solution demonstrates how to:
- **Keep Dynamics 365 right-sized** — retaining only active and recently closed operational records (~1/5 of total volume) based on your own business retention rules.
- **Offload enterprise analytics to Microsoft Fabric in near real time** — keeping **100% (5/5)** of active and historical data in a single OneLake Lakehouse for fast reporting, cross-division sharing, and AI.
- **Eliminate legacy complexity** — removing separate ADLS Gen2 staging accounts, legacy Synapse Spark pools, and custom file-export pipelines.

*(Note: The 90-day archive cutoff shown in the demo screenshots below is purely illustrative — production retention is configured directly to your organization's business rules per product or division.)*

---

## 2. How It Works — Follow a Single Policy Change

The diagram below traces a single policy update from the moment an agent saves it in Dynamics 365 all the way to a Power BI dashboard — alongside one-time legacy history loading and automated clean-up:

![Follow a Single Policy Change: Dynamics 365 to Dashboards & Archive](./docs/diagram-01b-fabric-workspace-inventory.svg)

### Design at a Glance
- **D365 Built-In Delta Store & Link to Microsoft Fabric:** When a policy is created or updated in Dynamics 365, the platform automatically maintains an analytics-ready Delta copy and projects it straight into **Microsoft Fabric OneLake** via a native, zero-copy shortcut — with no file exports or separate staging storage.
- **Fabric Notebooks & Medallion Lakehouse:** Lightweight Fabric Python notebooks pick up only new or changed records from the live shortcut and merge them incrementally into a permanent OneLake Lakehouse (**Bronze → Silver → Gold**), combining live D365 changes (1/5) with legacy historical data (4/5) into one complete source of truth.
- **Automated Clean-Up Without Losing History:** Once closed policies age past your business retention rule, a verified archive-and-purge workflow copies them into low-cost OneLake cold storage, confirms 100% integrity, and only then removes them from Dynamics 365 to reclaim database space.
- **Read-Only History Inside D365:** Call-center staff can still look up older archived policies directly inside Dynamics 365 via Microsoft Dataverse Virtual Tables over OneLake — at **$0 Dataverse database cost**.

---

## 3. Live Platform Highlights & Features

### Near-Real-Time Sync Health (Power Apps Link to Fabric)
Built-in monitoring shows sync health, timestamps, and 7-day SLA adherence out of the box. Because only required business tables are linked, Dataverse analytical overhead stays tightly bounded.

![Live Power Apps Link to Fabric Monitoring Dashboard](./docs/images/01-fabric-link-health.png)

---

### Live Footprint Visibility (Power BI Direct Lake)
Power BI Direct Lake queries OneLake Delta tables directly — no manual data imports or duplicate copies. Executives can see at a glance how much Dynamics 365 capacity is avoided while preserving 100% history across every business division.

![Power BI Direct Lake Dashboard — 1/5 Operational vs 5/5 Unified Footprint](./docs/images/02-dashboard-footprint.png)

---

### Cryptographic Integrity & Verified Clean-Up Audit
Before any record is ever purged from Dynamics 365, the archive workflow writes the batch to OneLake cold storage and computes deterministic **SHA-256 cryptographic hashes** comparing source records against archived records. Clean-up is blocked unless the hashes match 100%, and every batch is recorded in a permanent audit ledger.

![Power BI Direct Lake Dashboard — Verified Archive and SHA-256 Audit Trail](./docs/images/03-dashboard-archive-audit.png)

---

### Built-In Resilience: Self-Healing & Self-Repair After Outages
Every step of the flow is designed to recover gracefully without manual intervention or data loss:
- **Graceful Outage Catch-Up:** Incremental sync tracks its last completed watermark and re-reads with a built-in safety overlap. If a capacity is paused, a job fails, or an outage lasts longer than 24 hours, the next run automatically reconciles every missed change without creating duplicates.
- **Two-Phase Archive Safety:** If anything interrupts an archive or clean-up run midway, nothing is lost — re-running resumes safely, never purges unverified records, and re-checks live D365 status so recently reactivated policies are never removed.
- **Instant Point-in-Time Rollback:** OneLake Delta tables keep versioned transaction history, enabling clean rollback if an upstream data issue ever needs to be reversed.

![Power BI Direct Lake Dashboard — Live Ongoing Delta Monitor](./docs/images/04-dashboard-live-deltas.png)

---

## 4. Enterprise Security, Governance & Disaster Recovery

The platform relies on out-of-the-box, Microsoft-maintained cloud security and resilience capabilities rather than custom infrastructure:

| Pillar | Microsoft-Managed Capability | What It Gives You |
|---|---|---|
| **Identity & Access** | **Microsoft Entra ID & Workspace Identity** | Secretless authentication between Dynamics 365 and Fabric — zero passwords, zero client secrets, zero storage keys. |
| **Encryption** | **TLS 1.2/1.3 & AES-256 + Key Vault Premium (CMK)** | All traffic travels encrypted over Microsoft's private backbone; data at rest is encrypted with optional Customer-Managed Keys in Azure Key Vault Premium HSM. |
| **Network Isolation** | **Two-Workspace Pattern (OAP + Private Link)** | Dedicated ingestion workspace locked down with Outbound Access Protection, cleanly separated from curated Core and Division workspaces behind Workspace Private Link and Private DNS. |
| **Data Governance** | **OneLake RBAC, RLS & Microsoft Purview** | Single physical copy of 5/5 history shared across divisions via zero-copy shortcuts, with division-level permissions and Purview sensitivity labels / DLP flowing automatically to Power BI. |
| **Platform Hardening** | **100% Managed SaaS Runtime** | Microsoft continuously patches and hardens the underlying Dataverse and Fabric compute — eliminating self-managed Spark VM maintenance and reducing vulnerability surface. |
| **Monitoring & Audit** | **Azure Monitor (Log Analytics) & OneLake Diagnostics** | Centralized activity logging, pipeline alerts, capacity telemetry, and cryptographic archive audit trails. |
| **Disaster Recovery & CI/CD** | **OneLake BCDR, Delta Time Travel & Fabric Git** | Cross-region geo-redundancy for OneLake storage, point-in-time Delta rollback, and full Dev → UAT → Prod source control via Git. |

> For the full 6-pillar security architecture, Shared Responsibility breakdown, and realistic threat/attack-surface assessment, see **[SECURITY.md](./SECURITY.md)**.

---

## 5. Want the Full Technical Deep Dive?

Everything needed for engineering teams to inspect, test, or deploy this reference architecture is documented in **[TECHNICAL.md](./TECHNICAL.md)**:
- Initial 1/5 vs. 4/5 Data Take-On & Three-Layer Storage Architecture diagrams ([/docs](./docs/))
- Complete 1-to-1 Fabric workspace, Lakehouse, table, notebook, and pipeline inventory
- Step-by-step quickstart CLI commands, live 7-delta test generator, SQL verification queries, and offline unit tests
- Editable public-rate TCO comparison calculator ([src/tco-calculator/generic_tco_model.py](./src/tco-calculator/generic_tco_model.py))

---

## Disclaimers & License

- **100% Synthetic Data:** All company names (`Contoso Policy Platform`), divisions, holders, policies, and events in this repository are synthetic.
- **Illustrative Retention & Pricing:** Any retention periods (such as 90 days) and unit rates are illustrative examples only and should be aligned to your organization's business rules and commercial pricing.
- **License:** Released under the [MIT License](./LICENSE).
