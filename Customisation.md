# Customisation: From Proof of Concept to Your Implementation

- **Purpose:** A repeatable delivery template for product, analysis, engineering, and operations teams adapting this reference solution
- **Main workstream:** Agreement on **what must remain operational**, **what may become reporting-only**, and **when deletion is safe**, separately for each module and table
- **Demo assumptions, not targets:** 90 days and a 1/5 operational footprint; actual retention and storage split derived from approved rules and measured data
- **Scope check:** This implementation uses **Dataverse**; other D365 modules, including Finance & Operations, require confirmation of their own supported extraction, migration, archive, and deletion mechanisms

## 1. Discover and Prioritise

- **Product owner + business analysts:** Select one bounded business process and related table group for the first delivery slice
- **Business subject-matter experts:** Map lifecycle states, final closure, reopening rights, outstanding actions, and reporting needs
- **Engineering:** Inventory source systems, table relationships, attachments, activities, integrations, volumes, and data-quality gaps
- **Compliance + data owners:** Confirm retention obligations, legal holds, residency, access, and eventual disposal of archived data
- **AI assistance:** Draft process maps, interview prompts, dependency inventories, and unresolved questions from approved material; human validation against actual system behaviour
- **Exit gate:** Agreed scope, named owners, prioritised backlog, dependencies, and measurable acceptance criteria

## 2. Agree a Lifecycle Rule Card for Each Table Group

- **One versioned rule card per table or inseparable business aggregate**, with explicit exceptions by product, division, or jurisdiction where required
- **Minimum rule-card fields:**
  - **Identity:** Module, tables, business key, owner, rule version, effective date
  - **Operational need:** Actions still permitted; users and integrations still dependent on live records
  - **Final closure:** Authoritative state and evidence that ordinary processing and reopening are no longer permitted
  - **Time boundary:** Closure timestamp, grace period, time zone, exact cutoff semantics
  - **Blockers:** Legal hold, unresolved claim/case, unsettled balance, open activity, missing data, or dependent record still requiring action
  - **Related data:** Parent/child retention, shared references, attachments, cascade behaviour, deletion order
  - **Historical use:** Reporting fields, read-only lookup, access controls, archive retention, and eventual disposal
  - **Decision evidence:** Eligibility reason, exclusions, source version, rule version, approving owner
  - **Examples:** Eligible, ineligible, boundary-date, ambiguous, and recently changed records
- **Illustrative policy rule:** Final closure confirmed + no permitted reopening + no outstanding work or hold + grace period elapsed + all required related data preserved
- **Not sufficient:** An `Expired` or `Cancelled` label and an old end date alone
- **Conservative default:** Ambiguous or incomplete evidence retained operationally and raised for review
- **Reopening exception:** Records with a legitimate future operational need retained in D365; any controlled restoration path treated as a separately designed and tested process
- **Exit gate:** Business, data, and compliance approval of the rule cards before destructive implementation

## 3. Plan Migration and Prove the Split

- **Analysts + migration engineers:** Profile representative source data against the approved rules; quantify operational, historical-only, and unresolved cohorts
- **Separate decisions:** Initial migration routing versus ongoing archive eligibility; shared business definitions, but explicit source-to-target state mappings and cutover timing
- **Operational route:** Required live records and their dependency closure into D365; no arbitrary reduction to reach 20%
- **Historical route:** Approved reporting-only history directly into OneLake; complete history plus ongoing operational changes in the durable unified layer
- **Unresolved route:** Quarantine for correction or retain operationally under an approved exception; no silent exclusion
- **Migration plan:** Mapping, cleansing, stable keys, deduplication, load order, delta capture, rehearsal, cutover, rollback, and accountable owners
- **Reconciliation baseline:** Record identities, counts, business totals, relationships, and canonical checksums; approved transformations accounted for
- **AI assistance:** Draft mappings, profiling queries, exception summaries, and migration stories; engineers verify against schemas and reconciled samples
- **Exit gate:** Approved migration plan, evidence-based footprint estimate, and no unexplained omissions or broken dependencies

## 4. Implement One End-to-End Slice

- **Working sequence:** Migration routing -> operational load -> durable sync -> archive selection -> archive verification -> approved purge -> reconciliation -> historical lookup
- **Existing extension points:**
  - **Schema and mappings:** Adapt the demo tables, keys, relationships, and loading logic in the schema and data-generator areas [1][2]
  - **Initial routing:** Replace synthetic `seed_cohort` routing in the split notebook with approved source rules; adapt legacy loading and operational upserts [2][3]
  - **Durable history:** Extend table mappings, keys, watermarks, and non-destructive `MERGE` logic in the sync notebook [4]
  - **Eligibility and integrity:** Replace demo status/date predicates in the archive notebook; extend archived fields, related tables, canonical checksums, and ledger evidence together [5]
  - **Deletion guards:** Keep the live eligibility checks in `is_still_purge_eligible` aligned with archive rules; adapt entity names, field selection, and the chosen deletion mechanism [6]
  - **Orchestration:** Complete environment bindings, exact verified-batch scoping, approval gates, job-completion checks, and reconciliation in the pipeline templates [7]
  - **Evidence and experience:** Extend reconciliation, SQL checks, reporting, and optional read-only D365 history lookup [8][9]
- **Rule consistency:** One reviewed rule definition, with equivalent implementations and shared acceptance examples across migration, Spark selection, and live deletion checks
- **Production safeguards to implement and prove:**
  - **Business eligibility AND archive integrity:** Both required; matching checksums alone never authorise deletion
  - **Freshness:** Re-evaluate holds, dependencies, closure, and source changes immediately before deletion; block stale approvals or changed records
  - **Concurrency:** A supported source-side guard or concurrency mechanism covering changes between eligibility check and deletion; the demo's separate read/delete calls not an atomic guarantee
  - **Related records:** Every cascade-deleted row preserved and verified; no reliance on a parent's eligibility alone
  - **Durability:** Preserve unified history after source purge; never use the live Fabric Link shortcut as the only archive
  - **Recovery:** Explicit stop controls, bounded batches, auditable retries, and a rehearsed restoration procedure; no assumption that a purge can simply be undone
- **AI assistance:** Generate small code changes and focused tests from approved rule cards; engineer review, traceability, and normal pull-request controls
- **Exit gate:** Reviewed implementation with passing slice-level tests; no deletion enabled by default

## 5. Validate Through QA, UAT, and Parallel Running

- **QA:** Extend the existing offline lifecycle tests [10], then integration-test in an isolated sandbox and dedicated Fabric workspace
- **Minimum cases:** Cutoff boundaries, missing fields, reopen attempts, holds, outstanding work, parent/child exceptions, concurrent edits, archive mismatch, retries, partial failures, and interrupted sync
- **Migration rehearsals:** Repeat loads and delta catch-up; verify stable identities, no duplicates, complete history, and recovery from failed cutover
- **UAT:** Business users confirm operational journeys, reporting totals, historical lookup, access restrictions, and acceptable sync latency
- **Parallel/shadow running:** Compare proposed routing and purge candidates with business-approved decisions over representative business cycles; **no source deletion**
- **Important dry-run limit:** The demo purge runner's dry-run returns batch counts without fetching live records; a separate non-destructive live-rule evaluator required for meaningful shadow evidence
- **Acceptance thresholds:** Zero known false-positive purge candidates, zero unexplained reconciliation differences, and agreed performance and freshness limits
- **AI assistance:** Expand edge-case scenarios and summarise discrepancies; QA and business owners independently assess evidence
- **Exit gate:** QA results, UAT approval, resolved discrepancies, and signed parallel-run evidence

## 6. Release in Controlled Waves

- **Release plan:** Named go/no-go authority, migration window, communications, support rota, stop conditions, and rollback/restore decision points
- **Initial wave:** Small approved cohort; archive-only operation first, then explicitly authorised deletion after fresh eligibility and integrity checks
- **Completion evidence:** Actual deletion-job completion and batch reconciliation, not a fixed wait or successful pipeline status alone
- **Before expansion:** Confirm preserved OneLake history, working user journeys, observed capacity impact, and no unapproved deletions
- **Operations handover:** Dashboards, alerts, failed-batch queue, runbooks, access reviews, and recovery rehearsal
- **Exit gate:** Business and operations acceptance before the next table group or module

## 7. Repeat Through a Small Agile Backlog

- **Delivery unit:** One table group + approved rule card + migration mapping + implementation + automated tests + UAT examples + operating evidence
- **Sprint rhythm:** Refine with business experts -> implement and review -> demonstrate in sandbox -> validate -> release only after gates
- **Definition of ready:** Named owner, resolved lifecycle questions, known dependencies, approved examples, and testable acceptance criteria
- **Definition of done:** Traceable rule version, passing QA/UAT, parallel comparison evidence, reconciled history, and operational handover
- **Rule changes:** Impact analysis, re-profile affected cohorts, regression tests, shadow comparison, reapproval, and invalidation of stale purge batches
- **AI boundary:** Approved tools and sanitised inputs only; no secrets or unapproved business data; humans accountable for lifecycle policy, compliance decisions, and destructive-release approval

## Repository References

- [1] [Dataverse schema](./src/dataverse/schema/)
- [2] [Synthetic generator and Dataverse loader](./src/data-generator/)
- [3] [Initial split notebook](./src/fabric/notebooks/nb_00_onprem_legacy_split.ipynb) and [legacy history loader](./src/fabric/notebooks/nb_load_legacy_4of5.ipynb)
- [4] [Durable sync notebook](./src/fabric/notebooks/nb_sync_dataverse_to_onelake.ipynb)
- [5] [Archive and verification notebook](./src/fabric/notebooks/nb_archive_90d_and_verify.ipynb)
- [6] [Verified purge runner](./src/dataverse/purge/execute_verified_purge.py) and [native bulk-delete design](./src/dataverse/purge/bulk_delete_job_spec.md)
- [7] [Pipeline templates](./src/fabric/pipelines/)
- [8] [Reconciliation notebook](./src/fabric/notebooks/nb_reconcile_1of5_5of5.ipynb), [SQL checks](./src/fabric/sql/), and [reporting specification](./src/reporting/semantic-model-spec.md)
- [9] [Read-only D365 history lookup](./docs/d365-virtual-table-setup.md)
- [10] [Offline lifecycle tests](./tests/test_lifecycle_logic.py)
