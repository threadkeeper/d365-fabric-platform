# Optional D365 Read-Only Archived Policy Lookup (Dataverse Virtual Table over Fabric)

## Business Value

A common objection to purging >90-day expired policies out of Dynamics 365 / Dataverse is:
> *"If we remove older policies from Dataverse, how do customer-service agents look up a 3-year-old policy when a customer calls?"*

Microsoft's GA **Build apps with insights from Fabric (Dataverse Virtual Tables)** feature solves this cleanly:
- Exposes `lh_policy_unified.dbo.vw_archived_policies_readonly` (or `gold_policies_unified`) directly inside Dynamics 365 model-driven apps and Power Apps as a **read-only Virtual Table**.
- **Zero Dataverse Database Capacity Cost**: Archived >90-day rows stay physically in OneLake and consume **$0** of Dataverse DB capacity.
- **No Data Duplication**: Queries run live against the Fabric Lakehouse SQL analytics endpoint.

---

## Prerequisites

1. `lh_policy_unified` contains `gold_policies_unified` and view `dbo.vw_archived_policies_readonly` (defined in [src/reporting/semantic-model-spec.md](../src/reporting/semantic-model-spec.md)):
   ```sql
   CREATE OR ALTER VIEW dbo.vw_archived_policies_readonly AS
   SELECT
       policy_id,
       policy_number,
       division_code,
       holder_name,
       asset_ref,
       status,
       effective_date,
       end_date,
       premium_amount,
       coverage_tier,
       archive_batch_id,
       archived_at_utc,
       notes
   FROM dbo.gold_policies_unified
   WHERE in_dataverse = 0;
   ```
2. Your user account has **System Administrator** / **System Customizer** in `d365-policy-demo-sandbox` and **Viewer** (or higher) on `ws-d365-policy-core`.
3. The Fabric capacity backing `ws-d365-policy-core` is **Active** (resumed).

---

## Step-by-Step Setup in Power Apps Maker (`https://make.powerapps.com`)

1. Switch to the isolated sandbox environment (`d365-policy-demo-sandbox`).
2. Go to **Tables** -> **+ New table** -> **Create a virtual table** (or **New table from external data**).
3. Select the **Microsoft Fabric** connection (authenticate using your Organizational Account).
4. Choose:
   - **Workspace**: `ws-d365-policy-core`
   - **Lakehouse / SQL endpoint**: `lh_policy_unified`
   - **Object**: `dbo.vw_archived_policies_readonly`
5. Configure the Virtual Table metadata:
   - **Display Name**: `Archived Policy (OneLake)`
   - **Primary Key**: `policy_id` (unique deterministic GUID)
   - **Primary Field**: `policy_number`
6. Click **Finish** to generate the read-only Virtual Table.
7. Add `Archived Policy (OneLake)` to your Dynamics 365 Model-Driven App sitemap under a dedicated **Historical Archive (OneLake)** area.

---

## Verification Proof (During Live Demo)

1. Open **Policies** (`demo_policy` — native Dataverse 1/5 operational table) and search for `POL-AUTO-EDGE91`.
   - **Expected**: **0 results** (proving it was safely purged from Dataverse to reclaim DB capacity).
2. Open **Archived Policy (OneLake)** (Dataverse Virtual Table backed by OneLake) and search for `POL-AUTO-EDGE91`.
   - **Expected**: **1 result** showing full policy details, `archive_batch_id`, `archived_at_utc`, and pre-purge `notes` — served directly from OneLake at **$0 Dataverse DB storage cost**.
3. Confirm the record form is **read-only** (consistent with GA Fabric Virtual Table behavior). If a business workflow ever needs to re-activate or amend an archived policy back into Dataverse, see [docs/on-demand-writeback-patterns.md](./on-demand-writeback-patterns.md).
