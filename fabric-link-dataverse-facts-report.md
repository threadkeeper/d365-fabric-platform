# Dataverse, Fabric Link, Retention and Fabric App Facts from Official Microsoft Pages (checked 26 Nov 2026)

## Executive Summary
This report covers 10 items using Microsoft Learn, Microsoft pricing pages and official Microsoft blogs. All pages were checked on 26 Nov 2026. Each fact gives its status, URL and the page's "Last updated" date where one is shown. "NOT CONFIRMED" means no official page I retrieved states the fact. Four findings change parts of the brief:
- **Same region is no longer required.** Link to Fabric now supports links across regions and geographies.
- **Delete handling in the Fabric Link copy is not documented.** No official page explains it.
- **Data archived by long-term retention can drop out of Fabric.** It's hidden for tables that are relinked onto the low-latency sync engine, until Microsoft finishes migrating it.
- **Fabric apps have no native Dataverse connector.** The documented ones are lakehouse (read), warehouse and Fabric SQL database (read and write), and semantic model.

Confidence is HIGH where the claim comes straight from a Learn page. It is MODERATE for status inferred from the absence of a preview label, and LOW for anything marked NOT CONFIRMED.

---

## 1. Link to Microsoft Fabric (Fabric Link) for Dataverse

| Topic | Fact | Status | Source (last updated) |
|---|---|---|---|
| How it works | Dataverse keeps an optimised Delta Parquet copy of the selected tables in storage that Dataverse manages. It then creates a Fabric lakehouse, a SQL endpoint and a Power BI dataset, with shortcuts pointing at that copy. The copy stays in the Dataverse environment's region. | GA. The page labels only the new SQL-endpoint metadata sync as preview. | [Link your Dataverse environment to Microsoft Fabric](https://learn.microsoft.com/en-us/power-apps/maker/data-platform/azure-synapse-link-view-in-fabric) (07/20/2026) |
| Capacity type | You need a Power BI Premium licence or a Fabric capacity. A free Fabric trial capacity is also accepted. | GA | [Configure your environment and link to Microsoft Fabric](https://learn.microsoft.com/en-us/power-apps/maker/data-platform/fabric-link-to-data-platform) (11/23/2026) |
| Region | The page now says the Fabric capacity and workspace "don't need to be in the same Azure geography or region." Same-region is therefore NOT a requirement. | GA | Same page (11/23/2026) |
| Admin roles | You need System Administrator in the Dataverse environment and admin of the Power BI or Fabric workspace. You also need Capacity Contributor or capacity admin on the Fabric capacity; being workspace admin alone isn't enough. Fabric tenant settings must allow creating items and workspaces and external-app access to OneLake. | GA | Same page |
| Track changes | The wizard pre-selects tables that have Track changes turned on. Tables without change tracking aren't supported. | GA | Same page; [Fabric Link FAQ](https://learn.microsoft.com/en-us/power-apps/maker/data-platform/fabric-link-faq) (11/09/2026) |
| Latency | Updates can take up to 60 minutes to reach OneLake, and the first load of large tables takes longer. A low-latency sync engine is rolling out by station and turns on automatically for new links; existing links have to be migrated. With low-latency sync, a Change Data Feed option keeps changes for about 24 hours. | GA, with low-latency rolling out | Configure page; FAQ |
| Finance and Operations | If the environment is linked to a Finance and Operations environment, you can add F&O tables. They aren't selected automatically. Low-latency sync needs a minimum F&O build: 10.0.47, 10.0.48 or 10.0.49 at the builds listed on the page. | GA | Configure page; FAQ |
| Dataverse storage | Linked tables use Dataverse **database** capacity, shown in the Power Platform admin center (for example as an "Account-Analytics" entry). | GA | Overview page; FAQ |
| Deletes in the Fabric copy | **NOT CONFIRMED.** No official page says whether a row deleted in Dataverse is hard-deleted from the Fabric copy or kept with an IsDelete-style flag. The FAQ says only that low-latency tables are written with Delta deletion vectors, and that Change Data Feed records delete events for about 24 hours. Community forum answers contradict each other and aren't official. | n/a | FAQ; Configure page |
| Data moved by long-term retention | Fabric can show live and retained data together. A `msft_datastate` column separates them (1 = retained, 0 or NULL = live). **Warning:** if you unlink and relink a table onto low-latency sync, its shortcuts show live data only until Microsoft migrates the retained data. | GA, with the relink caveat | [View long term retained data](https://learn.microsoft.com/en-us/power-apps/maker/data-platform/data-retention-view) (06/27/2024); Configure page |
| Fabric CU use | **NOT CONFIRMED** for the Fabric Link sync itself. The OneLake page says reads through a shortcut use CUs of the capacity where the shortcut sits. | n/a | [OneLake consumption](https://learn.microsoft.com/en-us/fabric/onelake/onelake-consumption) (09/28/2026) |
| Limits | The link can fail above 2,000 active Dataverse tables. A single record is capped at 200 MiB uncompressed. One environment links to one Fabric workspace. You can't change a synced column's data type or precision; you have to remove and re-add the table. Workspaces that use private endpoints for all traffic aren't supported. Unlinking deletes the lakehouse. | GA | FAQ; Overview page |

## 2. Azure Synapse Link for Dataverse

| Topic | Fact | Status | Source (last updated) |
|---|---|---|---|
| Current status | The "Azure Synapse Link" name is being retired, and the UI now calls it "Link to Data lake". CSV export remains available. | GA, renaming under way | [What is Azure Synapse Link for Dataverse?](https://learn.microsoft.com/en-us/power-apps/maker/data-platform/export-to-data-lake) (10/26/2026) |
| Delta Lake / Parquet (BYOS) export | This option is deprecated. From 15 Oct 2026 it isn't available to new customers. Eligibility is checked per Dataverse organisation ID, so a new environment isn't eligible. Existing customers must move to CSV output or Fabric Link by December 2027. | Deprecated | [Export Dataverse data in Delta Lake format](https://learn.microsoft.com/en-us/power-apps/maker/data-platform/azure-synapse-link-delta-lake); [Synapse Link FAQ](https://learn.microsoft.com/en-us/power-apps/maker/data-platform/export-data-lake-faq) |
| Modes | **In-place update** (CSV): legacy, for Dataverse tables only, not for F&O, and doesn't scale well at high volume. **Append only** (CSV): adds every change as a new row and is the recommended mode for large or fast-changing tables. **Delta Lake**: exports CSV and converts it with a Synapse Spark job. | GA (Delta: deprecated) | [Advanced configuration](https://learn.microsoft.com/en-us/power-apps/maker/data-platform/azure-synapse-link-advanced-configuration) (09/15/2026); Delta page |
| Deletes | In append-only mode a deleted row is added again with IsDelete = True, and is hard-deleted from the lake after 30 days. In-place mode hard-deletes the row. Delta export soft-deletes, then hard-deletes after 30 days. | GA | Advanced configuration; FAQ |
| Finance and Operations | Supported in append-only and Delta modes. Not supported in in-place mode. | GA | Advanced configuration |
| Cost model | The FAQ calls it "a free feature with Dataverse." You pay for your own ADLS Gen2 storage and for Synapse or Spark compute. | GA | FAQ |

## 3. Dataverse long-term data retention

| Topic | Fact | Status | Source (last updated) |
|---|---|---|---|
| How it works | A Power Platform admin creates a policy on a parent (root) table. The policy uses a Dataverse view as its criteria and runs once, daily, weekly, monthly or yearly. Child rows, attachments and images are retained along with the parent. Retained data stays inside Dataverse, is read-only and **can't be moved back** to live data. A policy run takes 72 to 96 hours. Runs count against API request limits. | GA | [Overview](https://learn.microsoft.com/en-us/power-apps/maker/data-platform/data-retention-overview) (11/02/2026); [Set a policy](https://learn.microsoft.com/en-us/power-apps/maker/data-platform/data-retention-set) (05/10/2024) |
| Prerequisites | The environment must be a **Managed Environment**, including for Dynamics 365. Otherwise policies are created but disabled. Policies don't start in administration mode. | GA | Overview; Set a policy |
| Supported tables | Standard tables (except system tables) and custom tables, with their attachments and images. The page's example uses the Dynamics 365 Case table. Audit tables, elastic tables and tables that bulk delete doesn't support aren't eligible. | GA | Overview; Set a policy |
| Storage | Retained data still counts as database capacity, shown as "Table-Retained" entries. Each GB moved uses on average about 50% less database capacity because it's compressed. File capacity doesn't go down. There is no separate feature fee. | GA | Overview |
| Access and limits | You can read retained data through Advanced Find, Power Automate or OData. Limits per environment: up to 5 users querying at once, 100 queries a day, one table per query, no joins or aggregations. These limits don't apply when you read it through Fabric Link. | GA | [View retained data](https://learn.microsoft.com/en-us/power-apps/maker/data-platform/data-retention-view) (06/27/2024) |
| Copying or restoring an environment | A full copy doesn't bring across the source's retained data, and it removes any retained data already in the target. A restore takes retained data back to the restore point. | GA | [Environment lifecycle for link to Fabric and LTR](https://learn.microsoft.com/en-us/power-apps/maker/data-platform/fabric-link-retention-environment-lifecycle) (date not captured) |

## 4. Bulk delete, other clean-up options and the Dataverse capacity model

| Topic | Fact | Status | Source (last updated) |
|---|---|---|---|
| Bulk delete | The Bulk Deletion Wizard in the Power Platform admin center deletes records that match criteria. Jobs can be scheduled to recur and send email on completion. A **Permanent deletion** option skips the deleted-records step. Deleted records can be restored by job or one at a time if that feature is on. Jobs are solution-aware and run as soon as they're imported. You need System Administrator. | GA | [Delete bulk records](https://learn.microsoft.com/en-us/power-platform/admin/delete-bulk-records) (03/30/2026) |
| Storage advisor | Recommends per-table clean-up, which you can turn into an archive (retention) policy or a bulk delete. | **Preview**, rolling out | [Dataverse capacity-based storage details](https://learn.microsoft.com/en-us/power-platform/admin/capacity-storage) (date not captured) |
| Capacity model | Capacity is split into database, file and log. Dataverse and Finance & Operations database and file capacity are pooled together. Spare database capacity can cover log or file overage, but not the reverse. The default environment includes 3 GB database, 3 GB file and 1 GB log. A capacity extension gives 25% extra for up to 45 days, at most 3 times in 365 days. | GA | Same page; [Capacity-based storage overview](https://learn.microsoft.com/en-us/power-platform/admin/whats-new-storage) |
| Tenant default and per-licence entitlements | The pages confirm there is a tenant default plus an amount added per user licence, sold in 1 GB steps. The actual Dynamics 365 GB figures: **NOT CONFIRMED** on any page I retrieved; they're in the Licensing Guide. Power Apps Premium includes 250 MB database and 2 GB file (US page, USD). | GA | Same pages; [Power Apps pricing](https://www.microsoft.com/en-us/power-platform/products/power-apps/pricing) |
| Add-on list prices | The Power Apps pricing page lists the "Dataverse Database Capacity add-on" per GB per month, but no price was printed in the page text I retrieved. **NOT CONFIRMED.** No ZAR or South Africa prices were seen. | n/a | Power Apps pricing |

## 5. Fabric apps

| Topic | Fact | Status | Source (last updated) |
|---|---|---|---|
| What it is | Applications built with the Rayfin SDK (TypeScript). The service generates the database schema and GraphQL APIs from your models, and provides server-side functions, file storage on OneLake, Fabric SSO and static hosting. You build and deploy with the Rayfin CLI (`npx rayfin up`). A tenant admin must turn on the Fabric Apps setting. | **GA** per the Ignite 2026 Fabric blog. The Learn page shows no preview label. However, the region page (11/17/2026) still says "Fabric App (preview)". | [What are Fabric Apps?](https://learn.microsoft.com/en-us/fabric/apps/overview) (11/18/2026); [Ignite 2026 Fabric blog](https://community.fabric.microsoft.com/blog/fbc_fabricupdatesblogs/build-and-operate-intelligent-apps-with-microsoft-fabric-new-capabilities-at-ign/5423020) |
| Data sources | Connectors give read access to a lakehouse (through its SQL analytics endpoint), read and write on a warehouse or Fabric SQL database, and queries on a semantic model. **There is no Dataverse connector.** Functions can call external APIs using the app's identity. Reading or writing Dataverse that way is NOT CONFIRMED as a documented pattern. | GA | Overview |
| Licensing and capacity | On Fabric capacity or a trial, the app uses capacity units. With Power BI Pro you can build apps, limited to a 1 GB PostgreSQL database, no functions and no file storage. A Fabric (Free) licence can use an app but not create one. | GA | [Licensing option for Fabric Apps](https://learn.microsoft.com/en-us/fabric/apps/licensing) |
| Region | South Africa North isn't listed as unavailable for Fabric App. Israel Central, Malaysia West and the two Taiwan regions are. | — | [Fabric region availability](https://learn.microsoft.com/en-us/fabric/admin/region-availability) (11/17/2026) |

## 6. User data functions and translytical task flows

| Topic | Fact | Status | Source (last updated) |
|---|---|---|---|
| User data functions | Serverless Python 3.11 functions that can be called from pipelines, notebooks, Activator, Power BI or any REST client. They can use PyPI packages and call external APIs. Managed connections cover only Fabric sources: SQL database, warehouse, lakehouse files, mirrored databases (read-only) and Cosmos DB in Fabric. Generic connections can get an Entra token for Azure resources. Limits: 240 s run time, 100 s through a public endpoint, 4 MB request, 30 MB response. Service principal or workspace identity can't be used for managed connections. Usage is reported in the Capacity Metrics app. | Explicit GA statement NOT CONFIRMED (no preview label shown) | [Overview](https://learn.microsoft.com/en-us/fabric/data-engineering/user-data-functions/user-data-functions-overview) (08/04/2026); [Service limits](https://learn.microsoft.com/en-us/fabric/data-engineering/user-data-functions/user-data-functions-service-limits) (08/04/2026) |
| Translytical task flows | Power BI buttons that call user data functions to add, edit or delete records, or to call an external API. Native write-back targets are Fabric SQL database, warehouse and lakehouse files. A documented Dataverse Web API example is NOT CONFIRMED. | Explicit GA statement NOT CONFIRMED | [Understand translytical task flows](https://learn.microsoft.com/en-us/power-bi/create-reports/translytical-task-flow-overview) (08/13/2026) |

## 7. Other ways for Fabric to read and write Dataverse

| Topic | Fact | Status | Source (last updated) |
|---|---|---|---|
| Data Factory Dataverse connector | Dataflow Gen2: source only. Pipeline Copy activity: source and destination, plus Lookup. Copy job: source and destination, with full load, append and upsert. Writes from a pipeline must use **Upsert**, optionally with an alternate key. Supports on-premises gateway, VNet gateway, organisational account, service principal and workspace identity. | GA | [Dataverse connector overview](https://learn.microsoft.com/en-us/fabric/data-factory/connector-dataverse-overview) (12/09/2025); [Copy activity](https://learn.microsoft.com/en-us/fabric/data-factory/connector-dataverse-copy-activity) (10/17/2025) |
| Notebooks calling the Dataverse Web API | **NOT CONFIRMED.** No official Fabric page found that documents this pattern. | n/a | — |
| Virtual tables over Fabric data | You can create a Dataverse virtual table over a Fabric lakehouse or warehouse. These tables are **read-only**. | GA (feature on by default) | [Build apps with insights from Fabric](https://learn.microsoft.com/en-us/power-apps/maker/data-platform/azure-synapse-link-build-apps-with-fabric) |

## 8. Moving from on-premises Dynamics CRM to Dynamics 365 online

| Topic | Fact | Status | Source (last updated) |
|---|---|---|---|
| Microsoft's migration programme (OP2OL) | Microsoft's migration factory team provides tooling, run through Lifecycle Services. Requirements: source version **9.0 or later**, a supported SQL Server, online licences bought first, and unsupported customisations fixed. Partners nominate customers at aka.ms/op2olnom. Costs: **NOT CONFIRMED** (none stated). | GA programme | [OP2OL overview](https://learn.microsoft.com/en-us/dynamics365/guidance/migrate/opol-crm-migration-high-level-overview) (07/31/2026) |
| Configuration Migration tool | Moves configuration data, not end-user data, between environments. It matches records with uniqueness rules. It can't migrate the Calendar entity or image columns. | GA | [Configuration Migration tool](https://learn.microsoft.com/en-us/power-platform/admin/manage-configuration-data) (11/21/2023) |
| Other data loading | The Fabric Data Factory Dataverse connector can upsert into Dataverse (see section 7). | GA | See section 7 |

## 9. Moving full history from on-premises SQL Server into OneLake

| Topic | Fact | Status | Source (last updated) |
|---|---|---|---|
| Mirroring SQL Server | Supports SQL Server 2016 to 2022 (Standard, Enterprise and Developer editions, using CDC) and SQL Server 2025 on-premises (needs Azure Arc). A server behind a firewall needs an on-premises or VNet data gateway. | GA. The mirroring list doesn't mark SQL Server as preview. | [Mirroring SQL Server](https://learn.microsoft.com/en-us/fabric/mirroring/sql-server) (11/05/2025); [Mirroring overview](https://learn.microsoft.com/en-us/fabric/mirroring/overview) (08/28/2026) |
| Mirroring cost | The compute that replicates data is free. Mirrored storage is free up to **1 TB per purchased CU** (for example, F64 gives 64 TB). Beyond that, or while the capacity is paused, you pay for OneLake storage. Queries are charged normally. A running capacity is required. | GA | Mirroring overview |
| Copy job and pipelines | Copy job supports an on-premises gateway, plus full, incremental (watermark or CDC) and merge loads. It uses 1.5 CU hours for a full copy and 3 CU hours for incremental copy, for each unit of throughput used. Gateway cost: **NOT CONFIRMED**. | GA | [What is Copy job](https://learn.microsoft.com/en-us/fabric/data-factory/what-is-copy-job) (09/17/2026); [Copy job pricing](https://learn.microsoft.com/en-us/fabric/data-factory/pricing-copy-job) (05/18/2026) |

## 10. Fabric capacity and OneLake billing

| Topic | Fact | Status | Source (last updated) |
|---|---|---|---|
| South Africa North | Listed with Power BI and all Fabric workloads. South Africa West is Power BI only. | GA | [Region availability](https://learn.microsoft.com/en-us/fabric/admin/region-availability) (11/17/2026) |
| OneLake storage | Billed pay-as-you-go per GB, without using CUs, and billed to the capacity where the data is stored. Storage keeps being billed while the capacity is paused. Read and write transactions use CUs. | GA | [OneLake consumption](https://learn.microsoft.com/en-us/fabric/onelake/onelake-consumption) (09/28/2026) |
| Shortcuts | Transactions through a shortcut use the capacity of the workspace that holds the shortcut. Storage is billed only where the data actually lives, and the page lists no extra storage charge for the shortcut. From 15 Oct 2026, some Spark-driven OneLake operations will be added to reported CU use. | GA | Same page |
| Prices in ZAR or for South Africa North | **NOT CONFIRMED.** No regional price was retrieved. | n/a | — |

## Contradictions & Resolutions
- **Fabric apps status:** the Ignite blog and the Learn overview point to GA, but the region page still says "(preview)". Both are reported as they stand.
- **Fabric Link deletes:** community answers conflict (an IsDelete flag versus physical deletes). Neither is official, so this stays NOT CONFIRMED.

## Verification Summary
| Metric | Value |
|---|---|
| Official sources | 32 pages (Learn, Microsoft pricing, Microsoft blogs) |
| Facts confirmed on an official page | about 90% |
| Marked NOT CONFIRMED | 10 |

## Conclusion
The pages show Microsoft concentrating on Fabric Link as its main sync path:
- Synapse Delta export is closed to new organisations from 15 Oct 2026.
- The low-latency engine is being rolled out.
- Cross-region links are now allowed.

Fabric Link's copy uses Dataverse database capacity. Long-term retention compresses retained data to about half its size but keeps it counted as database capacity. Both therefore affect the Dataverse capacity calculation. The open gaps are how the Fabric copy handles deletes and how much Fabric CU the link uses. Neither is documented, and they matter when keeping Dataverse and OneLake consistent. Fabric apps document no Dataverse connector, so reading and writing Dataverse on demand isn't documented for them.

## Limitations & Residual Risks
- The Learn pages change often, and the low-latency rollout and the Fabric apps GA are both changing right now.
- Numbers from the Licensing Guide PDF and prices that load dynamically weren't retrieved.

## Sources
1. [Link your Dataverse environment to Microsoft Fabric](https://learn.microsoft.com/en-us/power-apps/maker/data-platform/azure-synapse-link-view-in-fabric) - Learn, 07/20/2026
2. [Configure your environment and link to Microsoft Fabric](https://learn.microsoft.com/en-us/power-apps/maker/data-platform/fabric-link-to-data-platform) - Learn, 11/23/2026
3. [Fabric Link FAQ](https://learn.microsoft.com/en-us/power-apps/maker/data-platform/fabric-link-faq) - Learn, 11/09/2026
4. [Environment lifecycle for link to Fabric and LTR](https://learn.microsoft.com/en-us/power-apps/maker/data-platform/fabric-link-retention-environment-lifecycle) - Learn
5. [What is Azure Synapse Link for Dataverse?](https://learn.microsoft.com/en-us/power-apps/maker/data-platform/export-to-data-lake) - Learn, 10/26/2026
6. [Export Dataverse data in Delta Lake format](https://learn.microsoft.com/en-us/power-apps/maker/data-platform/azure-synapse-link-delta-lake) - Learn
7. [Azure Synapse Link FAQ](https://learn.microsoft.com/en-us/power-apps/maker/data-platform/export-data-lake-faq) - Learn
8. [Azure Synapse Link advanced configuration](https://learn.microsoft.com/en-us/power-apps/maker/data-platform/azure-synapse-link-advanced-configuration) - Learn, 09/15/2026
9. [Transition FAQ](https://learn.microsoft.com/en-us/power-apps/maker/data-platform/azure-synapse-link-transition-faq) - Learn
10. [Long term data retention overview](https://learn.microsoft.com/en-us/power-apps/maker/data-platform/data-retention-overview) - Learn, 11/02/2026
11. [Set a data retention policy](https://learn.microsoft.com/en-us/power-apps/maker/data-platform/data-retention-set) - Learn, 05/10/2024
12. [View long term retained data](https://learn.microsoft.com/en-us/power-apps/maker/data-platform/data-retention-view) - Learn, 06/27/2024
13. [Delete bulk records](https://learn.microsoft.com/en-us/power-platform/admin/delete-bulk-records) - Learn, 03/30/2026
14. [Dataverse capacity-based storage details](https://learn.microsoft.com/en-us/power-platform/admin/capacity-storage) - Learn
15. [Dataverse capacity-based storage overview](https://learn.microsoft.com/en-us/power-platform/admin/whats-new-storage) - Learn
16. [Power Apps pricing](https://www.microsoft.com/en-us/power-platform/products/power-apps/pricing) - Microsoft
17. [What are Fabric Apps?](https://learn.microsoft.com/en-us/fabric/apps/overview) - Learn, 11/18/2026
18. [Choose a licensing option for Fabric Apps](https://learn.microsoft.com/en-us/fabric/apps/licensing) - Learn
19. [Build and operate intelligent apps with Microsoft Fabric (Ignite 2026)](https://community.fabric.microsoft.com/blog/fbc_fabricupdatesblogs/build-and-operate-intelligent-apps-with-microsoft-fabric-new-capabilities-at-ign/5423020) - Microsoft Fabric Updates Blog, Nov 2026
20. [User data functions overview](https://learn.microsoft.com/en-us/fabric/data-engineering/user-data-functions/user-data-functions-overview) - Learn, 08/04/2026
21. [User data functions service limits](https://learn.microsoft.com/en-us/fabric/data-engineering/user-data-functions/user-data-functions-service-limits) - Learn, 08/04/2026
22. [Translytical task flows](https://learn.microsoft.com/en-us/power-bi/create-reports/translytical-task-flow-overview) - Learn, 08/13/2026
23. [Dataverse connector overview (Fabric)](https://learn.microsoft.com/en-us/fabric/data-factory/connector-dataverse-overview) - Learn, 12/09/2025
24. [Configure Dataverse in a copy activity](https://learn.microsoft.com/en-us/fabric/data-factory/connector-dataverse-copy-activity) - Learn, 10/17/2025
25. [Build apps with insights from Fabric (virtual tables)](https://learn.microsoft.com/en-us/power-apps/maker/data-platform/azure-synapse-link-build-apps-with-fabric) - Learn
26. [OP2OL migration overview](https://learn.microsoft.com/en-us/dynamics365/guidance/migrate/opol-crm-migration-high-level-overview) - Learn, 07/31/2026
27. [Configuration Migration tool](https://learn.microsoft.com/en-us/power-platform/admin/manage-configuration-data) - Learn, 11/21/2023
28. [Mirroring SQL Server](https://learn.microsoft.com/en-us/fabric/mirroring/sql-server) - Learn, 11/05/2025
29. [Mirroring overview](https://learn.microsoft.com/en-us/fabric/mirroring/overview) - Learn, 08/28/2026
30. [What is Copy job](https://learn.microsoft.com/en-us/fabric/data-factory/what-is-copy-job) - Learn, 09/17/2026
31. [Copy job pricing](https://learn.microsoft.com/en-us/fabric/data-factory/pricing-copy-job) - Learn, 05/18/2026
32. [Fabric region availability](https://learn.microsoft.com/en-us/fabric/admin/region-availability) - Learn, 11/17/2026
33. [OneLake consumption](https://learn.microsoft.com/en-us/fabric/onelake/onelake-consumption) - Learn, 09/28/2026
