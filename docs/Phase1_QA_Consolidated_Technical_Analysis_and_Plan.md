# Phase 1 QA Remediation
## Consolidated Technical Analysis and Implementation Plan

**Project:** Prakriti School Procurement, Stores & Inventory  
**Phase:** Phase 1, without Purchase Requisition (PR)  
**Prepared:** 22 December 2026  
**Purpose:** Approved implementation baseline<br>
**Status:** Approved by the user on 23 December 2026; implementation authorized, with open dependencies tracked below

---

## 1. Scope and source-of-truth

The master specification is **Prakriti_Procurement_Phase1_QA_Remediation_v1.1.md**. **Prakriti_Procurement_Phase1_Addendum_01_Requester_Dashboard_Catalogue_v1.0.md** supplements it. Together, the documents define 44 tracked observations (BUG-001–044) and 190 distinct regression scenarios (166 parent scenarios plus 24 addendum scenarios).

The work is specifically for the requester experience, including Dashboard and Inventory & Stores catalogue use, and the backend controls needed for those flows. The wider Phase 1 requirement, approval, stock, receipt, discrepancy and custody workflows are in scope where they support these outcomes.

Phase 1 must remain without PR. No new Phase 1 action may create or modify PR, RFQ, quotation, vendor, PO, external goods receipt, invoice, payment or later purchasing records. Existing downstream records and links must be preserved and available only to authorized roles. No policy or business rule should be invented to make an implementation convenient.

The embedded kickoff prompt and mandatory instructions in the supplied documents are specification requirements. The user approved this cumulative baseline and authorized implementation on 23 December 2026. The user confirmed SQL mode for staging and production on 23 December 2026. The authoritative Blueprint source and open business decisions remain unresolved; changes that depend on those facts remain gated. Phase 1 remains without PR.

### Source material availability

The QA documents cite **Process Blueprint.docx**. That DOCX was not found in the repository or Downloads. A file named `Process Blueprint procurement.pdf` was found, but its contents could not be inspected with the available local tools. Blueprint comparisons in this report therefore use the citations and summaries in the QA documents (including §§41, 44–57, 62, 65, 67–82), not a direct review of the Blueprint. Direct Blueprint review remains an open dependency.

---

## 2. Executive assessment

The QA baseline is **NO-GO for production**. The application contains useful existing behavior—authentication, role-module configuration, requirement review, stock balances and ledger, reservations, issue and return records, notifications and audit events—but the current architecture does not enforce the required requester privacy, multi-line requirements, independent receipt evidence or transaction integrity.

Critical findings should be addressed before visual enhancements:

1. Requirement and dashboard APIs can expose records beyond requester ownership or assigned role scope.
2. The dashboard response includes school-wide purchasing, inventory and financial aggregates. Report preview/export routes lack report-level authorization.
3. Requirements are modeled as single-item records, blocking one header with multiple independently routed lines.
4. Item/UOM and quantity validation trusts client-supplied values and uses floating-point quantities without item-specific precision controls.
5. Stock operations update balances, ledger, issue, requirement and audit data through separate writes, leaving partial-failure and concurrency risks.
6. Reserved handover updates stock and requirement state but does not insert the corresponding durable stock issue record.
7. Store issue is treated as fulfilment. There is no independent recipient acknowledgement or discrepancy lifecycle.
8. Catalogue and inventory APIs expose operational fields (including reorder and PR/PO-derived fields) to authenticated requesters.

All defect causes below are repository-based hypotheses until reproduced in an authorized isolated environment. The QA documents’ historical observations remain evidence of the demo behavior; they are not proof that each underlying backend defect was directly tested.

---

## 3. Current application architecture assessment

### 3.1 Stack and persistence

- **Frontend:** React, Vite, React Router, Axios and Tailwind-style utility classes.
- **Backend:** FastAPI, Pydantic request models, JWT bearer authentication and router modules.
- **Persistence:** MongoDB/document API, local JSON fallback, or SQL adapter. The SQL adapter currently stores JSON documents in a generic `eduprocure_records` table, rather than normalized requirement/line tables with foreign keys.
- **Configuration:** The user confirmed SQL mode for staging and production on 23 December 2026. `backend/app/core/config.py` defaults `DB_MODE` to `sql`; `docker-compose.yml` also provisions MongoDB for local/container use. The deployed SQL engine/version and backup/restore procedure still need confirmation.
- **Tests/migrations:** No repository test suite or migration framework was found in the inspected source tree.

### 3.2 Existing request and dashboard flow

`RequirementsPage.jsx` loads requirements, inventory items and stores. It submits a single item with quantity/UOM and client-provided classification. `requirements.py` stores a single-item requirement document and includes submit, review, stock-check, reserved-issue, substitute and close endpoints. Stock issue and return records are held in separate collections/documents.

`DashboardPage.jsx` renders a fixed set of procurement and finance KPIs/charts and links cards to broad module routes. `reports.py` calculates the dashboard response from broad collections and builds preview/export datasets. The current API response, not only the UI, needs role-sensitive redesign.

### 3.3 Authorization

`security.py` defines role names and module lists. `Layout.jsx` filters visible navigation, but this is presentation logic. Many backend endpoints use only `get_current_user`, which proves authentication but does not establish record ownership, assigned department, store location, or report permission. Access checks must be applied at query and serialization boundaries for lists, counts, details, history, attachments, reports, exports, notifications and mutations.

### 3.4 Data integrity and workflow

At baseline, `post_stock_ledger` updated an inventory item and then inserted a transaction, while requirement and issue routes made additional writes outside that operation. The SQL adapter now supports an outer transaction shared by collection operations, with a database-level lock row to serialize competing writes across app processes. Requirement and inventory write routes use this transaction scope, covering balances, ledger, reservations, issues, requirements, receipt/custody and audit writes. Local JSON and Mongo adapters retain their existing non-transactional behavior. SQL rollback and competing-writer smoke checks passed against SQLite; the deployed SQL engine has not yet been independently exercised.

There is no independent recipient receipt-acknowledgement/discrepancy API or data model. Existing close logic accepts broad status checks and is not based on per-line approved, issued, acknowledged, disputed and outstanding quantities.

---

## 4. Root-cause analysis and source traceability

“Likely cause” means source evidence points to the issue but the defect still needs controlled reproduction. Data collections below are the current logical document collections, not necessarily physical relational tables.

| ID | Candidate root cause / status to establish | Primary source areas | Affected data / API |
|---|---|---|---|
| BUG-001 | Single-item request schema and form; no stable line collection/model. | `requirements.py`, `RequirementsPage.jsx` | `requirements`; issue/reservation/return references |
| BUG-002 | Generic float quantity and `> 0` validation; no UOM-specific precision/max parser. | `requirements.py`, `inventory.py`, request forms | requirements, inventory balances, issues, returns, ledger |
| BUG-003 | API accepts item ID plus independently editable name/category/type/UOM instead of deriving master values. | `requirements.py`, `RequirementsPage.jsx` | requirements, `inventory_items` |
| BUG-004 | List/detail query by broad filters or ID without requester/department resource scope. | `requirements.py` | requirements, attachments, timelines/audit |
| BUG-005 | Stock modal’s asynchronous preview/state is not bound to request/store/version; stale action risk. | `RequirementsPage.jsx`, `requirements.py` | requirements, `inventory_items`, stock transactions |
| BUG-006 | Reserved handover changes stock and requirement but omits `stock_issues` creation. | `requirements.py` reserved issue endpoint | stock_issues, stock_transactions, requirements |
| BUG-007 | Returned state has no requester edit/update flow or UI action. | `requirements.py`, `RequirementsPage.jsx` | requirements, revision/timeline history |
| BUG-008 | Partial state may not expose a complete later fulfilment action; verify exact transition predicates. | `requirements.py`, `RequirementsPage.jsx` | requirements, stock/issue data |
| BUG-009 | Service reaches stock-check / “Procurement Required” flow instead of a no-stock, no-PR service-pending state. | `requirements.py`, requester/store UI | requirements and line classification |
| BUG-010 | Backend uses `min()` to cap requested issue to outstanding/available; UI does not confirm changed quantity. | `requirements.py` stock-check, `RequirementsPage.jsx` | requirements, balances, ledger, issues |
| BUG-011 | Preview can aggregate all stores while action uses one store; client can retain previous preview. | `requirements.py`, `RequirementsPage.jsx` | store balances, requirements |
| BUG-012 | Substitute endpoint accepts an item without compatibility mapping, UOM equivalence or scoped availability validation. | `requirements.py` | item master, requirement/substitute history |
| BUG-013 | Required date is accepted as an unchecked string; no server school-local date/horizon rule. | `requirements.py`, form | requirements |
| BUG-014 | Review reason is not normalized/required by adverse decision type. | `requirements.py`, review form | requirement timeline, audit |
| BUG-015 | Form defaults/state may survive modal reuse; verify reset paths. | `RequirementsPage.jsx` | client state; requirements on accidental duplicate |
| BUG-016 | Return form allows free-standing fields; stable issue-line link and remaining eligible quantity need enforcement. | `inventory.py`, `InventoryPage.jsx` | stock_issues, stock_transactions, returns/custody |
| BUG-017 | Catalogue input and selected item state are separate; changing search can leave stale selection fields. | `RequirementsPage.jsx` | requirement payload/item master |
| BUG-018 | UOM is free text in request and item schemas; no canonical UOM master/controlled alias. | `requirements.py`, `inventory.py`, forms | item/requirement/issue/return records |
| BUG-019 | Name validation is mainly trimming; meaningful-text and maximum length rules need server enforcement. | `requirements.py`, form | requirements |
| BUG-020 | HOD action lacks full header/line/specification/attachment/revision review context. | `RequirementsPage.jsx`, `requirements.py` | requirements, revisions, attachments |
| BUG-021 | QA observed a prefilled reason; verify actual form default. API persists caller text. | `RequirementsPage.jsx`, `requirements.py` | timeline/audit |
| BUG-022 | Aggregate `reserved_qty` and status display do not clearly distinguish requested, approved, reserved, issued and outstanding. | `requirements.py`, `RequirementsPage.jsx` | requirement and store balances |
| BUG-023 | Reserved handover is a direct action without adequate recipient/custody confirmation and issue persistence. | `requirements.py`, `RequirementsPage.jsx` | stock_issues, stock_transactions, custody |
| BUG-024 | UI status filter does not represent all canonical statuses, including Cancelled. | `RequirementsPage.jsx`, status components | requirements/status filter |
| BUG-025 | Form explicitly defaults quantity to 10 and submit-immediately true. | `RequirementsPage.jsx` | client state/requirement create |
| BUG-026 | No dirty-form confirmation on modal close/cancel. | `RequirementsPage.jsx`, `Modal.jsx` | client state |
| BUG-027 | Some controls lack associated semantic labels/error relationships. | requirements/inventory pages, shared components | UI/accessibility |
| BUG-028 | Shared modal close control needs accessible name and focus restoration. | `Modal.jsx` | UI/accessibility |
| BUG-029 | UOM short codes and expanded display names diverge by screen. | inventory/requirements pages, API serializers | item, issue, return and report data |
| BUG-030 | No independent acknowledgement/discrepancy lifecycle; issue is treated as fulfilment and close checks are insufficient. | requirements/inventory/notifications APIs and requester UI | new receipt, discrepancy, audit, issue-line references |
| BUG-031 | Requester-facing status and copy expose PR/procurement actions and terminology. | dashboard, requirements, layout | UI; ensure no Phase 1 PR writes |
| BUG-032 | Dashboard loads all-school data without requester-scoped projection. | `reports.py`, `DashboardPage.jsx` | requirements and purchasing/finance/inventory collections |
| BUG-033 | Pending Approvals card routes requester to generic approval queue; queue needs backend role/scope denial. | `DashboardPage.jsx`, approvals route/API | requirements and approval data |
| BUG-034 | Report catalog/preview/export have no report-specific authorization before dataset creation. | `reports.py`, `exports.py` | all report collections/download data |
| BUG-035 | Shared dashboard constructs finance, vendor and purchasing charts for requester. | `reports.py`, `DashboardPage.jsx` | budget/PO/vendor/PR/inventory collections |
| BUG-036 | Cards route to generic pages without matching status filter; count/list predicates can diverge. | `DashboardPage.jsx`, `reports.py`, requirements APIs | requirement states and aggregates |
| BUG-037 | No requester action aggregation for returned requests, receipt tasks or discrepancies. | `reports.py`, requirements/notifications | requirements, issues, receipt/discrepancy records |
| BUG-038 | Inventory item API exposes exact stock/reorder/reservation/replenishment fields to authenticated users. | `inventory.py`, requester screens | inventory items, stock balances, PO/PR-derived fields |
| BUG-039 | Requester catalogue has no direct add-to-one-requirement-lines flow. | `RequirementsPage.jsx`, `InventoryPage.jsx`, APIs | draft requirement header/lines |
| BUG-040 | No requester-only custody/returnable issue view and linked history. | inventory APIs and pages | stock_issues, returns/custody, requirements |
| BUG-041 | Search comparison does not trim query before matching. | `inventory.py`, catalogue UI | inventory item master |
| BUG-042 | Loading, empty and failure states can be confused or lack retry/custom path. | inventory/requirements pages | UI/API responses |
| BUG-043 | Notifications are historical events; links do not validate current state/resource access and listing uses broad role visibility. | `notifications.py`, `Layout.jsx` | notifications, linked requirements/issues |
| BUG-044 | Requester sees shared ERP navigation and management/procurement wording. | `Layout.jsx`, dashboard/catalogue pages | UI/nav; backend scope remains required |

### Cross-cutting API and persistence targets

- **Requirements:** `/api/requirements` list/create/detail/submit/review/stock-availability/stock-check/issue-reserved/substitute/close plus new line edit, receipt and discrepancy operations.
- **Inventory:** `/api/inventory/items`, stores, transactions, issues, return, adjustments and physical verification.
- **Reports:** `/api/reports/dashboard`, catalog, preview and export; dataset authorization must happen before querying/serializing.
- **Notifications:** list/read/read-all and entity deep-links.
- **Collections:** `requirements`, `inventory_items`, `store_locations`, `stock_transactions`, `stock_issues`, returns/custody records, `notifications`, `audit_logs`, `users`, `departments`, `purchase_requisitions`, `purchase_orders`, budgets and reporting collections. Names are logical; migration must inspect actual deployment data.

---

## 5. Required architecture and database changes

### 5.1 Requirement and line model

Use one immutable requirement header and stable, independently validated lines. A line should contain its stable ID, header ID, sequence, catalogue item ID or explicit custom description, canonical UOM and historical snapshot, requested/approved quantity, line notes/specification, classification/routing state, and line-level stock/issue/receipt references. Keep header-level requester, authorized department, purpose/activity, dates, priority, revision and audit timestamps.

One-item legacy requirements migrate to one line each while preserving requirement IDs, requester, department, creation time, approval history and downstream links. Do not copy uncertain or contradictory legacy values into authoritative item fields without recording an exception.

### 5.2 Item, UOM and quantity controls

Item master is authoritative for active catalogue item name, category, type/stockability and permitted UOM. Custom requests remain explicit free-text lines and do not automatically create item-master records. UOM precision, minimum, maximum and conversion must be configured; a single global `0.01` step is not valid for all items. Use exact decimal/scaled-integer arithmetic for authoritative stock quantities and reject non-canonical, non-finite, overflow and out-of-policy values at the API boundary.

### 5.3 Authorization model

Authorize each request using authenticated identity plus assigned role and resource scope:

| Resource/action | Requester | HOD | Store Manager | Other roles |
|---|---|---|---|---|
| Requirement list/detail/count | Own records; recipient-specific issue tasks | Assigned department(s) | Approved stock lines in authorized store, minimum needed context | Explicit reporting/admin grant only |
| Review queue/decision | Denied | Assigned scope/current revision | Denied without separate role | Explicit policy grant |
| Stock details and mutations | No operational details or stock write | No stock write by approval role alone | Authorized stores and valid transaction states | Explicitly assigned scope |
| Receipt acknowledgement | Designated receiver or authorized alternate | No acknowledgement on another’s behalf by HOD role alone | Issuer cannot impersonate receiver | Authorized discrepancy resolution only |
| Reports/exports | Default denied except expressly approved own-only report | Department-scoped if granted | Store-scoped if granted | Explicit report grants |

Apply authorization before counts, pagination, aggregates, joins, serialization, attachment access, preview generation and export retrieval. Never rely on hidden controls or client-supplied user/role/department/store IDs.

### 5.4 State, stock and receipt invariants

Separate approval, line fulfilment, reservation, issue, receipt acknowledgement/discrepancy and custody state. Derive header status from lines and preserve historical events. A posted issue is not proof of physical receipt. Every new physical internal issue line creates a recipient task only at actual handover. Matching acknowledgement changes receipt state only; it never posts another stock movement. Open discrepancy blocks closure. Outstanding unissued demand remains available for later authorized stock processing.

Direct issue, reserved handover, reservation release and return must validate current line/item/store/quantity/version and atomically write the balance, ledger, issue/custody, requirement aggregation and audit as applicable. Use idempotency keys and conflict handling for retries/concurrent actions. Never silently cap issue quantity.

### 5.5 Database and migration implications

SQL mode is confirmed for staging and production. The implementation keeps the current JSON-document SQL adapter and adds a shared transaction scope plus a database-level write lock row; it does not introduce normalized requirement tables. `backend/migrations/phase1_requirement_line_backfill.py` provides a read-only dry run by default and an explicit apply mode that requires a pre-change snapshot directory. Rehearse this migration against a staging copy and verify it against the deployed SQL engine/version and backup/restore process before any production decision. Local JSON and Mongo adapters do not gain equivalent multi-record transaction guarantees.

Migration must be staged and reversible. Inventory legacy invalid quantities, UOM/master contradictions, missing issue links and historical issues without receipt proof. Preserve these as reported exceptions; never round quantities, fabricate acknowledgements/issues or change stock to hide inconsistencies. Mark unverified historical receipts as **Legacy — Unverified**. Preserve PR and downstream records exactly.

---

## 6. Work-package plan

### WP0 — Repository audit and baseline (before development)

- Confirm deployed build, DB mode/version, role assignments, collection/schema shape, routes, uploads, current test tooling and baseline behavior.
- Read the authoritative Process Blueprint; map all 44 observations to exact source locations, API behavior, persistence entities, proposed changes and regression IDs.
- Reproduce critical authorization, report, reserved-handover and stale-stock-modal observations in isolated synthetic data; distinguish backend defect from UI-only evidence.
- Snapshot counts/references/balances in the isolated copy and document migration, backup, rollback and owner decisions.

### WP1 — Header/line model, validation and authorization (P0)

- Introduce one header/multiple line contract and stable line references; backfill existing one-item records without changing parent IDs/history.
- Enforce owner, assigned department and authorized store scope server-side across reads, writes, reports and linked data.
- Enforce canonical item/UOM linkage, exact quantity policy and safe custom-line handling.
- Remove restricted data from requester API responses, including counts, reports and catalogue responses.

### WP2 — Workflow engine and aggregation (P0/P1)

- Implement valid draft edit/resubmit and revision preservation; full HOD context; reason checks and server-side transitions.
- Keep mixed stock/service/custom lines independently routable and retain partial demand.
- Add per-line issue, acknowledgement, discrepancy and closure predicates; prevent all Phase 1 PR writes.
- Resolve policy-dependent behavior only after owner decisions; do not add universal approval or short-close rules.

### WP3 — Transactional stock, receipt and custody (P0/P1)

- Use one stock service for direct issue and reserved handover, recording durable issue/line links and returnable custody.
- Revalidate selected location and current stock within the transaction; implement exact arithmetic, idempotency and conflict handling.
- Add independent recipient acknowledgement, discrepancy recording, authorized resolution, linked return and no-stock-change receipt events.
- Reconcile per item/store and per requirement line; test partial failures and competing sessions.

### WP4 — Requester dashboard, catalogue and UX (P1/P2)

- Build personal dashboard counts/queues with exact matching drill-downs for own drafts, returned requests, approval status, ready collection, pending receipt, discrepancy and own returnable custody.
- Add catalogue search/select/add-to-requirement behavior that builds multiple lines under one header; browsing and selection have no reservation, issue or PR side effect.
- Use simple staff language, scoped availability only if approved, meaningful loading/empty/error states, accessibility labels and safe dirty-form handling.
- Preserve approved functions for other authorized roles.

### WP5 — Regression, evidence and controlled staging (P3)

- Execute all applicable 190 scenario IDs, recording PASS/FAIL/BLOCKED/NOT RUN/N/A with evidence and rationale.
- Rehearse migration, rollback and repeat on an isolated copy; compare requirement, issue, ledger, reservation and PR/downstream counts.
- Retest the deployed staging build with synthetic requester, HOD and store accounts, then obtain UAT and owner sign-off. No production deployment is authorized by this plan.

---

## 7. Dependencies, risks and migration strategy

### Dependencies

- Authoritative Process Blueprint file and confirmation of whether the found PDF is equivalent.
- SQL mode is confirmed for production/staging; the specific SQL engine/version, transaction isolation and backup/restore procedure remain to be recorded.
- Existing isolated test/staging environment and synthetic user/department/store assignments.
- Approved UOM/precision/max rules, report visibility, availability disclosure and role/location assignments.
- Attachment type/size/retention policy and notification/reminder policy.

### Risks and mitigations

| Risk | Mitigation |
|---|---|
| Authorization spans shared APIs and reporting; hiding navigation alone will not fix leakage. | P0 endpoint/query-level scope tests across direct URLs, aggregates, previews, exports, attachments and notifications. |
| Multi-line migration changes references used by stock, returns and PR history. | Stable line IDs; mapping table; preserve headers/history; verify reference counts before/after. |
| SQL engine/version and persistence modes may differ in transaction and concurrency behavior. | SQL mode is confirmed; verify the database-level lock, rollback and competing-update behavior against the deployed engine and retain separate non-SQL adapter limitations. |
| Legacy records contain invalid quantities or inconsistent master values. | Exception report; preserve source values/history; no silent normalization or destructive repair. |
| Existing issue/return links may be missing. | Reconcile against evidence; do not fabricate issue or custody records. |
| Receipt acknowledgement could be conflated with return or stock movement. | Separate receipt event/discrepancy from ledger and custody; assert no stock delta on acknowledgement. |
| Pending policy choices could be accidentally hard-coded. | Maintain decision log and fail closed where a rule is required but unapproved. |

### Migration sequence

1. Back up and clone staging data; record build and DB versions.
2. Capture baseline counts and references for requirements, issues, reservations, returns, stock transactions, users and all PR/downstream records.
3. Produce a dry-run mapping from each legacy single-item requirement to one stable line; report malformed and unmatched records.
4. Apply reversible schema/data changes in staging; preserve original request ID, status history, timestamps and legacy links.
5. Validate every record maps once, references remain resolvable, balances/ledger reconcile and PR/downstream records are unchanged.
6. Rehearse rollback and repeat migration on a clean copy before any owner-authorized deployment decision.

---

## 8. Test execution strategy — 190 scenarios

Use authorized staging with synthetic identities: at least two requesters across same/different departments, assigned/unassigned HODs, authorized/unauthorized stores and permitted management/report roles. Test both successful access and denied access. Capture UI, API and persisted-state evidence; screenshots alone do not prove authorization or transaction integrity.

| Scenario group | Coverage |
|---|---|
| REQ-001–020 | Single/multiple lines, edits, duplicate treatment, custom lines, mixed types, atomic submission and retries. |
| VAL-001–029 | Quantity/UOM precision and bounds, malformed values, date handling, text rules, catalogue spoofing and reasons. |
| APR-001–016; WF-001–008 | Review completeness, revision integrity, approval/return/reject/cancel, partial/pending/service routing and canonical states. |
| STK-001–023; RTN-001–012; TX-001–010 | Stock arithmetic, location scoping, reservation/handover/release, return linkage, race/retry/failure and reconciliation. |
| AUTH-001–012 | Ownership, department/store scope, direct route/API, exports/attachments, forged identity, disabled user and role change. |
| UI-001–017 | Form lifecycle, loading races, search, multi-line UX, accessibility, responsive use, attachments and UAT. |
| ACK-001–018 | Matching/partial/non-receipt, damaged/wrong, alternate recipients, replay, discrepancy, closure gate and no stock movement. |
| DSH-001–012; CAT-001–012 | Requester dashboard scope and drill-down; report denial; catalogue privacy/search; multi-line add; zero-stock/custom; returnable history. |

For every scenario record: ID, build/commit, environment, synthetic actor/role, preconditions, expected and actual result, UI/API/database evidence, stock/PR before-after checks and status. No unexecuted test may be marked PASS. Applicable release-blocking scenarios must be executed before release acceptance.

---

## 9. Business requirements needing clarification

1. **Blueprint:** Is `Process Blueprint procurement.pdf` the authoritative supplied Blueprint, or can the cited DOCX be provided?
2. **Database:** SQL mode is confirmed. Which SQL engine/version is deployed, and what transaction isolation and restore guarantees are available?
3. **Requester availability:** Exact store quantities or qualitative availability only? Which locations and item fields may be shown?
4. **Role scope:** How are multi-department requesters, HOD assignments, store-manager locations and delegation maintained/revoked?
5. **Approval:** Does every request require HOD review? Who may approve/cancel across departments? What substitute approver/self-approval policy applies?
6. **UOM/quantity:** Approved UOM catalogue, aliases/conversions, precision, min/max and supported line-count limits?
7. **Dates and text:** Required purpose/specification rules, future-date horizon, max text lengths and attachment constraints?
8. **Substitution/partial fulfilment:** Which substitutes are valid, who accepts them, who can approve reduced quantities or short-close unissued balance?
9. **Receipt/discrepancy:** Authorized alternate recipient, investigation/resolution roles, evidence requirements, corrective stock authority and reminder/escalation timing?
10. **Custody:** Which items require return dates; how should overdue, damaged or lost items be handled; which stores can accept returns?
11. **Reports:** Are requester-owned exports allowed? Define scope, retention, link expiry and audit requirements.
12. **Legacy PR-linked records:** How should existing linked requests be displayed and protected while Phase 1 prevents new PR activity?

---

## 10. Review and approval gate

The user approved the technical assessment and work-package sequence and authorized implementation on 23 December 2026, then confirmed SQL mode for staging and production. Source work is underway in controlled packages. The Blueprint source, exact SQL engine/version and restore procedure, and required business decisions remain open dependencies; no unsupported business rule should be added while resolving them. SQL transaction rollback and competing-writer smoke checks passed on SQLite, but the 190 regression scenarios and independent QA retest remain release evidence requirements. Production deployment still needs separate owner approval after staging evidence and UAT.

### Approval record

- Plan approved by: User (explicit approval in chat)
- Date: 23 December 2026
- Decisions/conditions: SQL mode confirmed on 23 December 2026. Open Blueprint, SQL engine/version, restore and business-policy dependencies in Sections 7 and 9 must not be guessed.
- Authorized implementation start: Yes — controlled source work only; production deployment is not authorized.
