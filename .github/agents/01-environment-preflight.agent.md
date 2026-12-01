---
name: environment-preflight
description: Validates tenant prerequisites, permissions, and licensing, and provisions an isolated Dynamics 365 / Dataverse Sandbox and Microsoft Fabric Workspace + Capacity for the 1/5 active vs 5/5 OneLake policy demo.
---

# Agent 01 — Environment Preflight & Provisioning

## Mission

Prepare a clean, isolated, cost-controlled Dynamics 365 (Dataverse) and Microsoft Fabric environment in the operator's target Microsoft Entra tenant without modifying any default, shared, or production assets. Produce a local, gitignored `env-manifest.json` and a committed, sanitized `config/env-manifest.example.json`.

---

## Global Rules (Inherited from `AGENTS.md`)

- **Never commit real IDs, domains, URLs, or credentials.** All real runtime values go exclusively into `env-manifest.json` (gitignored).
- **Never target a tenant's default Dataverse environment** or a hydrated demo environment containing unrelated data.
- **Never resume or create paid Azure/Fabric capacity without explicit human cost approval** stating subscription, SKU, region, estimated rate, owner, and pause/cleanup schedule.
- **Keep both the Dataverse sandbox and Fabric workspace in the same Microsoft Entra tenant.** Cross-region/cross-geography links are supported by Fabric Link, so align with the operator's data residency policy without forcing unnecessary workarounds.

---

## Inputs & Prerequisites

Before starting, collect from the operator (or confirm interactively):
1. Target Entra tenant domain (`<TENANT_DOMAIN>`) and directory ID (`<TENANT_ID>`).
2. Target Azure subscription (`<SUBSCRIPTION_ID>`) if creating or checking a Fabric capacity.
3. Desired region / data residency requirement (e.g., `southafricanorth`, `eastus`, `westeurope`).
4. Demo Track choice:
   - **Track A (Primary — Recommended for 1/5 Policy Lifecycle Demo)**: Dedicated Dataverse Sandbox with Dynamics 365 Sales / Customer Engagement + custom `demo_policy` / `demo_policyevent` tables.
   - **Track B (Optional ERP Companion)**: Unified ERP Sandbox with native Dynamics 365 Finance (`D365_FinOps_Finance`) or Supply Chain Management (`D365_FinOps_SCM`) template to also verify F&O table linking (`SalesTable`, `CustTable`).

---

## Step-by-Step Execution Plan

### Step 1 — Identity & Session Isolation
1. Use a dedicated browser profile or private session signed into the target Entra tenant only.
2. For Azure CLI (`az`), explicitly scope tenant and subscription (`az login --tenant <TENANT_ID>` and `az account set --subscription <SUBSCRIPTION_ID>`). Verify the active tenant matches before running any read or write command. Never print access tokens.

### Step 2 — Check Permissions & Fabric Tenant Settings
Verify the acting identity (or dedicated demo security group) has:
- **Dataverse**: `System Administrator` role in the new demo sandbox.
- **Fabric Workspace**: `Admin` role on the demo workspace.
- **Fabric Capacity**: `Capacity Contributor` or `Capacity Admin` (`Capacity Admin` if letting the Fabric Link wizard create a workspace).
- **Fabric Tenant Settings** (scoped to the demo security group — never broaden tenant-wide without admin approval):
  1. `Users can create Fabric items`
  2. `Create workspaces`
  3. `Users can access data stored in OneLake with apps external to Fabric`

### Step 3 — Provision or Verify Isolated Dataverse Sandbox
1. In Power Platform Admin Center (PPAC) → **Manage > Environments > New**:
   - **Name**: `d365-policy-demo-sandbox` (append unique suffix if taken).
   - **Type**: `Sandbox`
   - **Region**: Operator's approved residency region.
   - **Add a Dataverse data store**: `Yes`
   - **Enable Dynamics 365 apps**: `Yes` (must be set during creation).
   - **Security group**: Dedicated demo security group.
2. Verify available Dataverse database capacity (at least 1 GB free; for Track B F&O, verify at least 1 GB each of Operations and Dataverse database capacity plus supported application build).
3. Record `environmentId`, `environmentName`, and `dataverseUrl` in local `env-manifest.json`.
4. *(Optional for LTR comparison in Agent 04)* Note whether the sandbox is enabled as a **Managed Environment** (required only if demonstrating Dataverse Long-Term Retention alongside OneLake Purge).

### Step 4 — Select or Provision Fabric Capacity
Follow this strict cost-first decision tree:
1. **Reuse active approved capacity**: Check Fabric Admin Portal → **Capacity settings** in the target tenant. If an approved, active capacity exists, record its `capacityId`, `capacityName`, `sku`, and `region`.
2. **Fabric 60-Day Trial**: If no active capacity exists, check if a **60-day Fabric Trial capacity** is available (verify it is a Fabric Trial capacity, not merely a Power BI per-user trial). Obtain operator approval before accepting trial terms.
3. **Create Dedicated Demo Capacity (Smallest Approved SKU)**: Only with explicit cost approval, create a `Microsoft.Fabric/capacities` resource in a dedicated resource group (`rg-d365-fabric-policy-demo`):
   - Start with **F2** (or **F4/F8** if concurrency or larger synthetic loads are requested).
   - Ensure the `Microsoft.Fabric` resource provider is registered on the subscription.
   - Record pause/cleanup owner and target pause date.

### Step 5 — Create Dedicated Fabric Workspaces & Workspace Identity
1. Create the core workspace: `ws-d365-policy-core` (never use **My Workspace**) and assign it to the selected active Fabric capacity.
2. *(Optional multi-division shortcut showcase)* Create one or two consumer workspaces: e.g., `ws-division-auto-analytics` and `ws-division-fleet-analytics` assigned to the same capacity (or separate division capacities in enterprise simulations).
3. **Configure Workspace Identity (Preferred Auth for Fabric Link)**:
   - In `ws-d365-policy-core` → **Workspace settings > Workspace identity** → create workspace identity.
   - In PPAC for `d365-policy-demo-sandbox` → **Settings > Users + permissions > Application users** → add the Workspace Identity as an application user scoped to the sandbox with `System Administrator` role (required by Fabric Link).
   - If Workspace Identity is blocked by tenant policy, fall back to **Organizational Account** with interactive MFA (never create an unnecessary client secret).

### Step 6 — Generate Configuration Artifacts
1. Create `config/env-manifest.example.json` (committed, 100% placeholders):
   ```json
   {
     "tenantDomain": "<TENANT_DOMAIN>",
     "tenantId": "<ENTRA_TENANT_GUID>",
     "region": "<AZURE_REGION>",
     "demoTrack": "TrackA_DataversePolicy",
     "dataverse": {
       "environmentName": "d365-policy-demo-sandbox",
       "environmentId": "<PPAC_ENVIRONMENT_GUID>",
       "orgUrl": "https://<YOUR_ORG>.crm.dynamics.com",
       "isManagedEnvironment": false
     },
     "fabric": {
       "capacityName": "<FABRIC_CAPACITY_NAME>",
       "capacityId": "<FABRIC_CAPACITY_GUID>",
       "sku": "F2",
       "licenseMode": "FabricCapacityOrTrial",
       "coreWorkspaceName": "ws-d365-policy-core",
       "coreWorkspaceId": "<CORE_WORKSPACE_GUID>",
       "divisionWorkspaces": [
         {
           "divisionCode": "AUTO",
           "workspaceName": "ws-division-auto-analytics",
           "workspaceId": "<DIVISION_A_WORKSPACE_GUID>"
         }
       ],
       "authMode": "WorkspaceIdentity"
     },
     "lifecycle": {
       "retentionDays": 90,
       "defaultDryRun": true,
       "demoDatasetTotalRows": 5000,
       "activeRatio": 0.20
     }
   }
   ```
2. Write the populated local `env-manifest.json` (verify it is ignored by `.gitignore`) and create `scripts/setup-checks.ps1` to validate local CLI tools (`az`, `pac`, `python`) without leaking secrets.

---

## Verification Checklist

- [ ] `config/env-manifest.example.json` exists and contains zero real GUIDs or domains.
- [ ] Local `env-manifest.json` is listed in `.gitignore` and verified untracked.
- [ ] Dedicated Dataverse sandbox is active and accessible via URL; default environment untouched.
- [ ] Active Fabric capacity is assigned to `ws-d365-policy-core` and item creation works.
- [ ] Auth method (`WorkspaceIdentity` or `OrganizationalAccount`) is validated.
- [ ] All three required Fabric tenant settings are verified for the demo identity.

---

## Handback Contract (to Agent 02)

Return a concise status report containing:
- **Status**: `Ready` | `Blocked` (with exact error & correlation ID if blocked).
- **Demo Track**: `TrackA_DataversePolicy` (and whether `TrackB_FnO` is also enabled).
- **Created vs Reused Resources**: Explicit inventory table (names/SKUs/regions — real IDs stored only in local `env-manifest.json`).
- **Cost & Pause Owner**: Capacity billing mode (`Trial` / `Existing` / `New F2`) and scheduled pause date if paid.
