# Phase 1 QA Remediation — Implementation Progress

**Status:** In progress; not an acceptance or release report.  
**Scope:** Phase 1 without PR.  
**Plan:** [Consolidated technical analysis and implementation plan](Phase1_QA_Consolidated_Technical_Analysis_and_Plan.md)

## Changes made in this work session

- Added shared requirement resource-scope checks and applied them to requirement list, detail, submission, review, stock preview, reserved handover and closure paths.
- Scoped requester dashboard response to the requester's own requirements and issue tasks; requester view no longer receives school-wide purchasing, finance or inventory chart data.
- Denied requester report catalog/preview/export access at the API layer.
- Denied requester access to PR list/detail APIs and constrained HOD PR reads to assigned departments.
- Returned a reduced active-item catalogue projection to requesters and denied requester access to store lists and stock ledger.
- Scoped requester issue listing to their own issues, including legacy requirement-linked issue records.
- Added a multi-line payload and a basic requester form flow that stores separate line records under one requirement header.
- Added recipient receipt reporting UI/API and persisted receipt events. Acknowledgement does not call the stock ledger. Reserved handover now inserts a linked issue record.
- Added basic quantity/count validation, adverse-review reason checks, linked-return checks and closure checks for unacknowledged issues.
- Updated requester dashboard cards, status filters and selected-card filters; removed the default HOD approval rationale.

## Verification performed

- `python -m compileall -q app`: passed.
- `from app.main import app`: passed; FastAPI app loaded and registered 22 routes.
- `npm run build`: one earlier build completed successfully but emitted a duplicate JSX `step` attribute warning, which was then fixed. A subsequent build was requested but the automatic permission review timed out before execution. The latest frontend edits are therefore not build-verified.
- No automated regression suite exists in the repository. The 190 scenario catalogue has not been executed; all acceptance scenarios remain NOT RUN.

## Known incomplete work and risks

- This is **not complete implementation of BUG-001–044**. Multi-line persistence and requester entry exist, but approval, stock checking, reservations, issuance, receipts, discrepancy resolution, returns and status aggregation are not yet consistently line-aware. Do not accept multi-line fulfilment until those paths are completed and tested.
- Receipt discrepancies can be reported but a complete authorized discrepancy investigation/resolution workflow, alternate-recipient delegation, reminders and closure reconciliation are not implemented.
- Existing stock operations still perform multiple writes without a database-wide transaction. Concurrency, idempotency, rollback and exact decimal arithmetic are not complete.
- Store/location authorization is incomplete. HOD assignments and report authorization for non-requester roles need a complete route-by-route review.
- Draft/returned edit and resubmit, full status predicates, custom-item classification, UOM policy, date horizon, substitute compatibility and several requester UX/accessibility requirements remain open.
- Database mode and production transaction guarantees remain unconfirmed. Migration scripts, backup/rollback rehearsal and historical-data reconciliation have not been done.
- No staging deployment, independent QA retest or UAT has occurred. No production data was intentionally modified.
- The required isolated branch could not be created because `.git` is read-only in this workspace; changes are on the currently checked-out branch.

## Release position

**NO-GO.** Do not deploy or treat the remediation as accepted. Finish the remaining P0 authorization/data-integrity work, complete per-line and receipt/discrepancy workflows, verify migration and transaction behavior against the actual deployment database, then execute all applicable regression scenarios with evidence and independent QA retesting.
