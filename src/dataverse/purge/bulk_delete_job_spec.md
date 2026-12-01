# Enterprise Native Alternative: Dataverse Recurring Bulk Delete Job Specification

For enterprise workloads archiving tens of thousands to millions of policies per cycle, client-side Web API `DELETE` loops can hit Dataverse Service Protection Limits. Instead, combine the **OneLake Cryptographic Verification Gate** with Dataverse's native server-side **Bulk Delete** engine.

---

## Two-Phase Server-Side Pattern (Zero Data Loss at Scale)

1. **Phase 1 — Archive & Verify in OneLake (`nb_archive_90d_and_verify.ipynb`)**:
   - Selects policies where `demo_status IN ('Expired', 'Cancelled')` AND `demo_enddate < current_date() - 90`.
   - Commits parent + child rows into `archive_policies_cold` / `archive_policy_events_cold`.
   - Re-reads committed Delta rows, verifies `source_sha256 == archive_sha256`, and writes `VERIFIED_READY_FOR_PURGE` into `archive_audit_ledger`.
2. **Phase 2a — Stamp `PurgeReady` in Dataverse (Fabric Data Factory Upsert)**:
   - Only when the pipeline `If` condition confirms `verification_status == 'VERIFIED_READY_FOR_PURGE'`, a **Fabric Data Factory Copy Activity (Dataverse destination, Upsert via alternate key `demo_policynumber`)** updates **only** the verified rows in Dataverse:
     - `demo_archivestate = 'PurgeReady'`
     - `demo_archivebatchid = '<ARCHIVE_BATCH_ID>'`
3. **Phase 2b — Native Dataverse Bulk Delete Job**:
   - Runs asynchronously inside Dataverse (no external client throttling bottleneck), deleting **only** rows that satisfy **both** the OneLake verification stamp **and** the 90-day cutoff guard.
   - Child `demo_policyevent` rows are cleaned up automatically via the `Cascade` delete relationship (`demo_policy_demo_policyevents`).

---

## Query Expression / FetchXML Filter Criteria

```xml
<fetch>
  <entity name="demo_policy">
    <attribute name="demo_policyid" />
    <attribute name="demo_policynumber" />
    <filter type="and">
      <condition attribute="demo_archivestate" operator="eq" value="PurgeReady" />
      <condition attribute="demo_archivebatchid" operator="not-null" />
      <condition attribute="demo_status" operator="in">
        <value>Expired</value>
        <value>Cancelled</value>
      </condition>
      <condition attribute="demo_enddate" operator="olderthan-x-days" value="90" />
    </filter>
  </entity>
</fetch>
```

> **Double Safety Guard**: Even if a policy is accidentally stamped or reactivated, the `demo_status IN ('Expired', 'Cancelled')` and `olderthan-x-days = 90` conditions prevent active or grace-window records (`POL-AUTO-DEMO01`, `POL-AUTO-EDGE89`) from ever being deleted.

---

## Dataverse Web API `BulkDelete` Action Payload

Endpoint: `POST https://<YOUR_ORG>.crm.dynamics.com/api/data/v9.2/BulkDelete`

```json
{
  "QuerySet": [
    {
      "EntityName": "demo_policy",
      "Criteria": {
        "FilterOperator": "And",
        "Conditions": [
          {
            "AttributeName": "demo_archivestate",
            "Operator": "Equal",
            "Values": [
              { "Type": "System.String", "Value": "PurgeReady" }
            ]
          },
          {
            "AttributeName": "demo_archivebatchid",
            "Operator": "NotNull",
            "Values": []
          },
          {
            "AttributeName": "demo_status",
            "Operator": "In",
            "Values": [
              { "Type": "System.String", "Value": "Expired" },
              { "Type": "System.String", "Value": "Cancelled" }
            ]
          },
          {
            "AttributeName": "demo_enddate",
            "Operator": "OlderThanXDays",
            "Values": [
              { "Type": "System.Int32", "Value": "90" }
            ]
          }
        ]
      }
    }
  ],
  "JobName": "Policy_90d_Verified_Purge_Job",
  "SendEmailNotification": false,
  "ToRecipients": [],
  "CCRecipients": [],
  "RecurrencePattern": "FREQ=DAILY;INTERVAL=1;",
  "StartDateTime": "2026-01-01T02:00:00Z"
}
```

---

## Power Platform Admin Center (PPAC) Setup & Governance Notes

1. Navigate to **Power Platform Admin Center** -> **Environments** -> `d365-policy-demo-sandbox` -> **Settings** -> **Data management** -> **Bulk deletion**.
2. Create a recurring job matching the criteria above (requires `System Administrator` role).
3. **Permanent Deletion Option**:
   - Enabling **Permanent deletion** bypasses the Dataverse Recycle Bin / deleted-records recovery queue so database capacity is reclaimed immediately.
   - Only enable permanent deletion after your governance team validates `nb_archive_90d_and_verify` and `nb_reconcile_1of5_5of5` in sandbox testing.
4. **Solution-Aware Behavior Warning**:
   - Bulk delete jobs packaged in Power Platform solutions begin executing as soon as the solution is imported. Always test with `demo_archivestate = 'PurgeReady'` so zero rows match until Phase 1 verification explicitly stamps them.
5. **Post-Purge Reconciliation**:
   - After the Bulk Delete job finishes and Fabric Link propagates the changes, run `nb_reconcile_1of5_5of5.ipynb` to confirm `archive_audit_ledger.purge_status = 'RECONCILED'`.
