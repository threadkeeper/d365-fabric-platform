# On-Demand Dataverse Write-Back Patterns from Microsoft Fabric

## Verified Platform Constraint (Important)

Based on official Microsoft Learn documentation:
- **Microsoft Fabric Apps (Rayfin SDK)** currently document native connectors only for:
  - **Fabric Lakehouse** (read via SQL analytics endpoint)
  - **Fabric Warehouse / Fabric SQL Database** (read & write)
  - **Power BI Semantic Model** (query)
- **There is currently NO native Dataverse connector in Fabric Apps.** Do not design architectures assuming a built-in Fabric App -> Dataverse connector.

When an analytical workflow or user action in Fabric must write back to Dynamics 365 / Dataverse (for example: stamping `demo_archivestate = 'PurgeReady'`, flagging a renewal offer, or re-activating an archived policy), use one of the two **verified Microsoft-supported patterns** below.

---

## Pattern 1 (Recommended Production / Low-Code): Fabric Data Factory Dataverse Upsert

Best for batch stamps, scheduled enrichments, and zero-code pipeline orchestration (used in `pl_90d_archive_and_purge.json`):

- **Mechanism**: Fabric Data Factory **Copy Activity** or **Copy Job** with Dataverse as destination (`writeBehavior = Upsert`).
- **Idempotency**: Match on Dataverse alternate key (`demo_ak_policynumber` -> `demo_policynumber`) so retries never create duplicates.
- **Authentication**: **Workspace Identity** (preferred), Service Principal, or Organizational Account (also supports On-Premises / VNet Data Gateways when bridging hybrid sources).
- **Note**: Dataflow Gen2 supports Dataverse as a **source only** — always use Pipeline Copy Activity or Copy Job for Dataverse writes.

---

## Pattern 2 (Programmable / Translytical): Fabric User Data Function (Python 3.11)

Best for single-record, interactive on-demand updates invoked from **Power BI Translytical Task Flows**, **Fabric Pipelines**, **Activator**, or external REST clients.

### Verified Service Limits (Microsoft Learn)
- **Runtime**: Python 3.11 serverless function
- **Execution timeout**: 240 seconds (100 seconds via public HTTP endpoint)
- **Payload limits**: 4 MB max request / 30 MB max response
- **Authentication**: Managed Fabric connections cover only Fabric sources (SQL DB, Warehouse, Lakehouse files, Mirrored DB, Cosmos DB in Fabric). For calling the external **Dataverse Web API**, use a **Generic / Entra OAuth connection** or scoped Entra token targeting `https://<YOUR_ORG>.crm.dynamics.com/.default` (never hardcode client secrets or bearer tokens in code).
- **Billing**: Compute consumption is reported in the **Fabric Capacity Metrics App**.

### Reference Implementation
See [src/udf/dataverse_on_demand_upsert.py](../src/udf/dataverse_on_demand_upsert.py) for a clean, parameterized, open-source-safe template that:
1. Validates input fields (`policy_number`, `status`, `notes`) and rejects placeholder org URLs.
2. Enforces `dry_run=True` by default for safe testing.
3. Executes an idempotent Dataverse Web API Upsert:
   ```http
   PATCH https://<YOUR_ORG>.crm.dynamics.com/api/data/v9.2/demo_policies(demo_policynumber='POL-AUTO-DEMO01')
   Authorization: Bearer <SCOPED_ENTRA_TOKEN>
   Content-Type: application/json
   ```
4. Returns structured JSON telemetry (`policy_number`, `http_status`, `updated_utc`, `mode`) suitable for Power BI Translytical feedback banners or pipeline logging.

---

## Choosing Between Pattern 1 and Pattern 2

| Requirement | Recommended Pattern |
|---|---|
| Batch stamping `PurgeReady` on hundreds/thousands of verified rows | **Pattern 1 — Fabric Data Factory Copy Activity (Upsert)** |
| Re-activating or updating a single policy note from a Power BI button / pipeline hook | **Pattern 2 — Fabric User Data Function (Python 3.11 -> Dataverse Web API)** |
| Read-only lookup of >90-day archived policies inside Dynamics 365 | **Dataverse Virtual Table over Fabric Lakehouse** ([docs/d365-virtual-table-setup.md](./d365-virtual-table-setup.md)) |
