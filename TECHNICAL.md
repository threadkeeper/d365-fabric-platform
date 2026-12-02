# Technical Reference — D365 (Dataverse) + Link to Microsoft Fabric + OneLake Tiered Policy Platform

> Looking for the executive overview and live screenshots? See [README.md](./README.md).

This guide covers the complete technical architecture, 1-to-1 Microsoft Fabric item inventory, internal storage mechanics, reproducible CLI quickstart, verification queries, and repository map.

---

## 1. Initial Data Take-On Architecture (One-Time 1/5 vs. 4/5 Split)

![Initial Data Take-On — Splitting Legacy 5/5 History into 1/5 Operational D365 and 4/5 Direct OneLake](./docs/diagram-01-data-takeon.svg)

> **Editable Draw.io Source**: Open or customize [docs/diagram-01-data-takeon.drawio](./docs/diagram-01-data-takeon.drawio) in [diagrams.net](https://app.diagrams.net) or VS Code.

### How Initial Data Take-On Works
1. **Split Legacy 5/5 Data Before Migrating (`end_date < today - retention_cutoff`)**: Never migrate 80% historical records into expensive Dataverse transactional storage only to archive them immediately. *(The 90-day cutoff used in this demo is illustrative — production applies your organization's business retention rules.)*
2. **Route 1/5 Active + Grace Cohort → Dynamics 365 / Dataverse**: Load only the active operational cohort (`demo_policy`, `demo_policyevent` with **Track Changes enabled**) via OP2OL (CRM v9.0+) or Fabric Data Factory Dataverse Upsert.
3. **Route 4/5 Historical → OneLake Directly**: Load the 80% historical slice straight from legacy on-premises SQL into OneLake (`bronze_legacy_policies_4of5`) via **Fabric SQL Server Mirroring** (free replication compute + up to 1 TB free mirrored storage per purchased CU) or **Copy Job** — **completely bypassing Dataverse DB capacity and API limits**.
4. **Enable Link to Microsoft Fabric (D365 Internal Delta Store → OneLake Shortcuts)**: Dataverse builds an internal, compressed **Delta Parquet + `_delta_log`** replica (`<Table>-Analytics`, ~5×–8× compression) inside the Dataverse governance boundary and exposes it in Fabric (`lh_dataverse_link`) via **zero-copy OneLake Shortcuts** using secretless **Entra Workspace Identity**.
5. **Unify 4/5 + 1/5 into Durable `lh_policy_unified`**: Seed `silver_policies_5of5` from the 4/5 Bronze legacy tables, merge the 1/5 live Dataverse shortcuts, and materialize `gold_policies_unified` for **Power BI Direct Lake**, **Multi-Division Zero-Copy Shortcuts**, and optional read-only **D365 Virtual Tables**.

---

## 2. Ongoing Deltas, Internal Delta Store & Durable Archive Lifecycle

![Ongoing Deltas, D365 Internal Delta Store, OneLake Shortcuts and Durable Archive Lifecycle](./docs/diagram-02-ongoing-deltas-and-archive.svg)

> **Editable Draw.io Source**: Open or customize [docs/diagram-02-ongoing-deltas-and-archive.drawio](./docs/diagram-02-ongoing-deltas-and-archive.drawio) in [diagrams.net](https://app.diagrams.net) or VS Code.

### Understanding the Three Storage Layers Under the Hood

| Layer | Where Data Physically Lives | What It Does | Why It Matters |
|---|---|---|---|
| **1. D365 Internal Managed Delta Store** *(Zone 1)* | Inside Dataverse-managed storage (`<Table>-Analytics` DB capacity) | Low-latency Fabric Link engine writes committed OLTP edits directly to compressed **Delta Parquet + `_delta_log`** (INT64 timestamps, Delta deletion vectors, optional ~24h Change Data Feed). | Eliminates ADLS Gen2 + Synapse Spark CSV conversion. Because Dataverse stays at **1/5**, `<Table>-Analytics` stays small — and **shrinks automatically after verified purges**. |
| **2. Zero-Copy OneLake Shortcuts** *(Zone 2 — `lh_dataverse_link`)* | **Zero duplicate bytes** — virtual pointers into Zone 1 | Projects live 1/5 Dataverse Delta tables into Fabric over TLS 1.2/1.3 (Microsoft backbone) using **Entra Workspace Identity**. | **Not a permanent 5/5 archive.** Purging rows in D365 converts them into `IsDelete = 1` tombstones (`NULL` business columns) in Zone 1, CDF retains only ~24h, and unlinking deletes `lh_dataverse_link`. |
| **3. Durable Long-Term OneLake Storage** *(Zone 3 — `lh_policy_unified`)* | Customer-owned OneLake Delta Lakehouse (pay-as-you-go object storage) | **Ongoing Deltas (`pl_seamless_sync`)**: Non-destructive Delta `MERGE` (inserts & updates **only** — filters `COALESCE(IsDelete, 0) = 0`; watermark + 5-min overlap survives >24h outages).<br/>**Two-Phase Archive (`pl_90d_archive_and_purge`)**: Commits `archive_policies_cold` + SHA-256 `archive_audit_ledger` before permitting verified Dataverse Bulk Delete. | Guarantees **5/5 (100%) history forever** while reclaiming Dataverse DB capacity for aged rows. Unlocks Direct Lake BI, Division Shortcuts, D365 Virtual Tables ($0 DV DB), and open **OneLake Iceberg V2 / Fabric Copy Job → S3** multi-cloud access. |

### Self-Healing & Idempotent Recovery Mechanics
- **Outage & Pause Recovery (>24h Safe):** `nb_sync_dataverse_to_onelake` tracks its last committed timestamp in `sync_control_watermarks` and re-reads with a 5-minute overlap window using idempotent Delta `MERGE`. If a Fabric capacity pauses, a pipeline fails, or an outage exceeds Fabric Link's ~24-hour Change Data Feed window, the next run automatically reconciles all missed changes from the full Delta snapshot without creating duplicates.
- **Two-Phase Commit Archive Safety:** `nb_archive_90d_and_verify` writes eligible records to cold archive, computes deterministic SHA-256 checksums across source vs. archive, and records `VERIFIED_READY_FOR_PURGE` in `archive_audit_ledger`. `execute_verified_purge.py` refuses to delete unless checksums match and checks live Dataverse state immediately before deletion so recently reactivated policies are never purged.
- **Post-Purge Reconciliation & Point-in-Time Rollback:** `nb_reconcile_1of5_5of5` verifies 4 zero-data-loss invariants before marking a batch `RECONCILED`, while Delta Lake ACID versioning enables instant Time Travel recovery if needed.

---

## 3. 1-to-1 Inventory of What You See in Microsoft Fabric

| Workspace | Folder | Fabric Item | Tables / Shortcuts / Views / Files Inside | Data Origin & ETL Role |
|---|---|---|---|---|
| **`ws-d365-policy-core`** *(Core Platform)* | `00 - Legacy On-Prem Source` | `lh_legacy_onprem_dynamics` + `nb_00_onprem_legacy_split` | **Delta**: `onprem_dynamics_policies_5of5` (`5,000`), `onprem_dynamics_policy_events_5of5` (`14,200`) | Simulates the legacy on-prem SQL Server 5/5 store before splitting 4/5 to OneLake and 1/5 to D365. |
| **`ws-d365-policy-core`** | `01 - Data` | `lh_dataverse_link` *(Fabric Link managed)* | **Shortcuts**: `demo_policy`, `demo_policyevent` | Zero-copy pointers into D365's Internal Delta Store. Purged rows become `IsDelete=1` (`NULL`) tombstones — **read-only, not durable 5/5**. |
| **`ws-d365-policy-core`** | `01 - Data` | `lh_policy_unified` *(+ SQL Analytics Endpoint)* | **Shortcuts**: `shortcut_dv_demo_policy`, `shortcut_dv_demo_policyevent`<br/>**Bronze Delta**: `bronze_legacy_policies_4of5` (`4,000`), `bronze_legacy_events_4of5` (`12,000`)<br/>**Silver Delta (CDF)**: `silver_policies_5of5`, `silver_policy_events_5of5`<br/>**Gold Delta**: `gold_policies_unified`, `gold_footprint_metrics`<br/>**Cold Archive & Control**: `archive_policies_cold`, `archive_policy_events_cold`, `archive_audit_ledger`, `sync_control_watermarks`, `sync_run_log`<br/>**SQL View**: `dbo.vw_archived_policies_readonly` (`WHERE in_dataverse = 0`)<br/>**Files**: `Files/legacy_4of5/`, `Files/purge_manifests/`, `Files/purge_receipts/` | Single durable **5/5 source of truth** combining 4/5 legacy Bronze + 1/5 live Dataverse shortcuts via non-destructive `MERGE` (filtering `COALESCE(IsDelete,0)=0`). Powers Direct Lake BI, Division Shortcuts, and D365 Virtual Table lookups. |
| **`ws-d365-policy-core`** | `02 - Notebooks` | `nb_load_legacy_4of5`<br/>`nb_sync_dataverse_to_onelake`<br/>`nb_archive_90d_and_verify`<br/>`nb_reconcile_1of5_5of5` | Default Lakehouse: `lh_policy_unified` | PySpark ETL engine: (1) one-time 4/5 Bronze load, (2) incremental non-destructive 1/5 → 5/5 `MERGE` + `""`→`NULL` normalization, (3) cold archive + distributed SHA-256 ledger + manifest export, (4) post-purge zero-data-loss reconciliation. |
| **`ws-d365-policy-core`** | `03 - Pipelines` | `pl_seamless_sync`<br/>`pl_90d_archive_and_purge` | Fabric Data Factory orchestration pipelines | `pl_seamless_sync` runs `nb_sync_dataverse_to_onelake` every 15 min / on-demand; `pl_90d_archive_and_purge` orchestrates Two-Phase Commit archive, SHA-256 gate (`dryRun=true` default), Dataverse purge, and reconciliation. |
| **`ws-d365-policy-core`** | `04 - Reporting` | `sm_policy_platform_5of5`<br/>`rpt_d365_onelake_policy_platform` | **Direct Lake Semantic Model** (5 Delta tables + 14 DAX KPIs) & **4-Page PBIR Report** | Queries OneLake Delta Parquet directly (zero Import copy): Footprint 1/5 vs. 5/5, Live Sync & `POL-DELTA-*` Monitor, SHA-256 Audit Trail, and Multi-Division Portfolio. |
| **`ws-d365-policy-core`** | `05 - Apps and Functions` | `dataverse_on_demand_upsert.py` *(optional)* | Fabric User Data Function (Python 3.11) / ADF Copy Upsert | Optional governed write-back path from Fabric to Dataverse Web API via Entra OAuth. |
| **`ws-division-auto-analytics`** *(Consumer BU)* | `01 - Data` | `lh_division_auto` *(+ SQL Analytics Endpoint)* | **Shortcut**: `gold_policies_unified` *(→ `ws-d365-policy-core / lh_policy_unified`)* | Zero-copy multi-division consumption: storage billed **once** in Core, query compute billed to Consumer, independent OneLake RBAC per business division. |

---

## 4. Production Landing Zone Security & Network Topology

- **Two-Workspace Isolation Pattern:** Native Dataverse Link to Microsoft Fabric currently requires the ingestion workspace (`ws-d365-link`) to accept Dataverse backbone ingress rather than inbound-only Private Link. Keep `ws-d365-link` strictly isolated with **Workspace Outbound Access Protection (OAP)** allow-listing only the Dataverse Org URL and zero end-user access, while running curated Core and Business Division workspaces behind **Workspace Private Link + Private DNS Zones** and **OneLake RBAC / RLS**.
- **Scoped Table Hygiene:** Explicitly unselect unused tables in Power Apps **Link to Fabric → Manage tables** (linking only required operational tables such as `demo_policy` and `demo_policyevent`) to bound `<Table>-Analytics` Dataverse DB consumption.
- **Enterprise Hardening:** Secretless **Entra Workspace Identity**, **TLS 1.2/1.3**, **AES-256** + optional **Azure Key Vault Premium (HSM) CMK**, **Microsoft Purview** sensitivity labels & DLP, **Azure Monitor / Log Analytics** + OneLake Diagnostics, **OneLake BCDR**, and **Fabric Git Integration** (`Dev → UAT → Prod`).

---

## 5. Quickstart & Verification Commands

All core offline Python scripts and tests use the Python standard library (zero mandatory package downloads). If installing optional packages in a corporate environment, route traffic through your local gitignored proxy configuration (`.env.example`, `uv.toml.example`).

```powershell
# 1. Local preflight checks & isolated environment setup (never target default/shared environments)
.\scripts\setup-checks.ps1
Copy-Item .\config\env-manifest.example.json .\env-manifest.json

# 2. Generate deterministic 5,000-policy synthetic dataset (seed=42: 4,000 legacy 4/5 + 1,000 DV 1/5)
python .\src\data-generator\generate_policies.py --total-policies 5000 --seed 42

# 3. Deploy schema & upsert 1/5 operational slice into isolated Dataverse sandbox (dry-run default)
python .\src\dataverse\schema\deploy_schema.py --execute
python .\src\data-generator\load_dataverse.py --execute

# 4. Run verified archive purge (dry-run by default; requires SHA-256 VERIFIED_READY_FOR_PURGE manifest)
python .\src\dataverse\purge\execute_verified_purge.py --batch-manifest .\data\purge_manifest.json

# 5. Start / stop the on-demand D365 delta generator job (dry-run default; add -Execute for live D365 writes)
.\scripts\delta-job.ps1 start -IntervalSeconds 30              # Dry-run background simulation
.\scripts\delta-job.ps1 start -Execute -IntervalSeconds 60     # Live D365 deltas (all 7 types)
.\scripts\delta-job.ps1 status                                 # Inspect PID, cycle count & delta breakdown
.\scripts\delta-job.ps1 logs -Tail 20                          # View emitted POL-DELTA-* keys for SQL verification
.\scripts\delta-job.ps1 stop                                   # Graceful stop
.\scripts\delta-job.ps1 cleanup -Execute                       # Optional: remove all POL-DELTA-* test records

# 6. Run generic public-rate TCO comparison, offline unit tests & open-source sanitization gate
python .\src\tco-calculator\generic_tco_model.py --reservation --total-tb 15 --active-ratio 0.20
python -m unittest discover -s tests -p "test_*.py" -v
.\scripts\sanitize-check.ps1
```

> **What the On-Demand Delta Job Generates (Strictly Isolated `POL-DELTA-*` Records):** Every cycle emits all 7 real-world Dataverse delta patterns without touching baseline data or canaries — **(1)** new policy + `Issued` event `INSERT`, **(2)** premium/tier/notes `UPDATE` + `Endorsement` event, **(3)** child-only `ClaimOpened`/`RenewalNotice` event `INSERT`, **(4)** empty-string `""` / `NULL` toggle (Fast Fabric normalization check), **(5)** expiry inside grace window (`Expired_Within_90d_Grace`), **(6)** expiry past archive cutoff (`Eligible_For_90d_Archive`), and **(7)** hard `DELETE` of a transient `POL-DELTA-DEL-*` policy (proving Fabric Link deletion vectors vs. durable OneLake retention). Verify all 7 in Fabric using [src/fabric/sql/verify_ongoing_deltas.sql](./src/fabric/sql/verify_ongoing_deltas.sql).

---

## 6. Deep-Dive Documentation & Repository Map

| Resource | Purpose |
|---|---|
| [README.md](./README.md) | Executive overview, plain-English single-policy flow, live screenshots & security/DR summary |
| [SECURITY.md](./SECURITY.md) | Complete 6-pillar security architecture, shared responsibility matrix & realistic attack-surface assessment |
| [docs/diagram-01b-fabric-workspace-inventory.drawio](./docs/diagram-01b-fabric-workspace-inventory.drawio) / [.svg](./docs/diagram-01b-fabric-workspace-inventory.svg) | Editable Plain-English End-to-End Flow — Trace a Single Policy Change (D365 → Fabric → Dashboards & Archive) |
| [docs/diagram-01-data-takeon.drawio](./docs/diagram-01-data-takeon.drawio) / [.svg](./docs/diagram-01-data-takeon.svg) | Editable Diagram 2 — Initial 1/5 vs. 4/5 Data Take-On |
| [docs/diagram-02-ongoing-deltas-and-archive.drawio](./docs/diagram-02-ongoing-deltas-and-archive.drawio) / [.svg](./docs/diagram-02-ongoing-deltas-and-archive.svg) | Editable Diagram 3 — Ongoing Deltas, Internal Delta Store, Shortcuts & Durable Archive Lifecycle |
| [docs/architecture-decisions.md](./docs/architecture-decisions.md) | Architecture Decision Records (Fabric Link vs. Synapse, Purge vs. LTR, Shortcuts, Write-Back) |
| [docs/demo-runbook.md](./docs/demo-runbook.md) | 5-minute executive live demo walkthrough, verification queries & pre-staged fallbacks |
| [docs/d365-virtual-table-setup.md](./docs/d365-virtual-table-setup.md) | Read-only historical policy lookup inside Dynamics 365 ($0 Dataverse DB cost) |
| [docs/on-demand-writeback-patterns.md](./docs/on-demand-writeback-patterns.md) | Verified Dataverse write-back patterns (Data Factory Upsert & Python 3.11 User Data Functions) |
| [src/fabric/notebooks/](./src/fabric/notebooks/) | PySpark Medallion notebooks (`nb_load_legacy_4of5`, `nb_sync_dataverse_to_onelake`, `nb_archive_90d_and_verify`, `nb_reconcile_1of5_5of5`) |
| [src/fabric/sql/](./src/fabric/sql/) | Baseline verification (`verify_baseline.sql`), ongoing 7-delta verification (`verify_ongoing_deltas.sql`), and 1/5 vs. 5/5 KPIs (`footprint_kpis.sql`) |
| [scripts/delta-job.ps1](./scripts/delta-job.ps1) / [delta_generator_job.py](./src/data-generator/delta_generator_job.py) | On-demand start/stop D365 delta generator job emitting all 7 delta types (`POL-DELTA-*`) |
| [src/dataverse/purge/](./src/dataverse/purge/) | Dry-run-first SHA-256-gated purge runner & enterprise Bulk Delete Job specification |
| [src/tco-calculator/generic_tco_model.py](./src/tco-calculator/generic_tco_model.py) | Editable public-rate 1/3/5-year TCO comparison script |
| [src/reporting/semantic-model-spec.md](./src/reporting/semantic-model-spec.md) | Direct Lake semantic model, DAX measures & executive report spec |
| [src/udf/dataverse_on_demand_upsert.py](./src/udf/dataverse_on_demand_upsert.py) | Fabric User Data Function (Python 3.11) on-demand Dataverse Upsert template |
| [tests/test_lifecycle_logic.py](./tests/test_lifecycle_logic.py) | Offline unit tests (5/5 split, retention boundary, SHA-256 gate, dry-run, TCO) |
| [scripts/sanitize-check.ps1](./scripts/sanitize-check.ps1) | Automated pre-commit secret, GUID, tenant domain & confidential-keyword scanner |
