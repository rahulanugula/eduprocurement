"""Backfill stable requirement line IDs and legacy receipt status in SQL mode.

The default mode is a read-only dry run. Applying the migration requires an
explicit --apply flag and a backup directory. This script NEVER creates or
modifies PRs, stock balances, ledger entries, or fabricated acknowledgements.
"""

import argparse
import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Tuple

from app.core.config import settings
from app.core.sql_database import SQLDatabase


LEGACY_UNVERIFIED = "Legacy — Unverified"


def _legacy_line(requirement: Dict[str, Any], requirement_id: str) -> Dict[str, Any]:
    qty = requirement.get("quantity", 0)
    issued = requirement.get("issued_qty", 0)
    reserved = requirement.get("reserved_qty", 0)
    outstanding = requirement.get("outstanding_qty", qty)
    receipt_status = requirement.get("receipt_status")
    if not receipt_status and issued and float(issued) > 0:
        receipt_status = LEGACY_UNVERIFIED
    line = {
        "id": f"{requirement_id}-L001",
        "line_number": 1,
        "item_id": requirement.get("item_id") or None,
        "item_name": requirement.get("item_name", ""),
        "category": requirement.get("category", ""),
        "item_type": requirement.get("item_type", ""),
        "description": requirement.get("description", ""),
        "quantity": qty,
        "approved_qty": qty if requirement.get("status") not in {"Draft", "Submitted", "Returned for Modification", "Rejected", "Cancelled"} else 0,
        "unit_of_measurement": requirement.get("unit_of_measurement", ""),
        "status": requirement.get("status", ""),
        "issued_qty": issued,
        "reserved_qty": reserved,
        "short_closed_qty": 0,
        "acknowledged_qty": 0,
        "pending_ack_qty": 0,
        "disputed_qty": 0,
        "outstanding_qty": outstanding,
        "version": 1,
    }
    if requirement.get("preferred_store_id"):
        line["preferred_store_id"] = requirement["preferred_store_id"]
    if requirement.get("reserved_store_id"):
        line["reserved_store_id"] = requirement["reserved_store_id"]
    if receipt_status:
        line["receipt_status"] = receipt_status
    return line


def _plan_backfill(
    requirements: List[Dict[str, Any]],
    stock_issues: List[Dict[str, Any]],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]:
    requirement_updates: List[Dict[str, Any]] = []
    requirement_by_id: Dict[str, Dict[str, Any]] = {}
    exceptions: List[Dict[str, Any]] = []

    for original in requirements:
        requirement = dict(original)
        requirement_id = requirement.get("id")
        if not requirement_id:
            exceptions.append({"entity": "requirement", "reason": "Missing requirement id"})
            continue
        changed = False
        lines = requirement.get("lines")
        if not isinstance(lines, list) or not lines:
            lines = [_legacy_line(requirement, requirement_id)]
            requirement["lines"] = lines
            changed = True
        else:
            normalized_lines = []
            for index, current in enumerate(lines, 1):
                line = dict(current)
                if not line.get("id"):
                    line["id"] = f"{requirement_id}-L{index:03d}"
                    changed = True
                if not line.get("line_number"):
                    line["line_number"] = index
                    changed = True
                if line.get("issued_qty") and float(line.get("issued_qty", 0)) > 0 and not line.get("receipt_status"):
                    line["receipt_status"] = LEGACY_UNVERIFIED
                    changed = True
                normalized_lines.append(line)
            if changed:
                requirement["lines"] = normalized_lines
        if requirement.get("issued_qty") and float(requirement.get("issued_qty", 0)) > 0 and not requirement.get("receipt_status"):
            requirement["receipt_status"] = LEGACY_UNVERIFIED
            changed = True
        if changed:
            requirement_updates.append(requirement)
        requirement_by_id[requirement_id] = requirement

    issue_updates: List[Dict[str, Any]] = []
    for original in stock_issues:
        issue = dict(original)
        if issue.get("reference_type") != "Requirement":
            continue
        changed = False
        if not issue.get("requirement_line_id"):
            requirement = requirement_by_id.get(issue.get("reference_id"))
            lines = (requirement or {}).get("lines") or []
            if len(lines) == 1 and lines[0].get("id"):
                issue["requirement_line_id"] = lines[0]["id"]
                changed = True
            else:
                exceptions.append({
                    "entity": "stock_issue",
                    "id": issue.get("id"),
                    "reason": "Could not uniquely match issue to a requirement line",
                })
        if not issue.get("receipt_status"):
            issue["receipt_status"] = LEGACY_UNVERIFIED
            changed = True
        if changed:
            issue_updates.append(issue)

    return requirement_updates, issue_updates, exceptions


async def run(apply: bool, backup_dir: Path | None) -> Dict[str, Any]:
    if settings.DB_MODE.lower() != "sql":
        raise RuntimeError("This migration only supports DB_MODE=sql")
    if apply and backup_dir is None:
        raise RuntimeError("--backup-dir is required with --apply")
    database = SQLDatabase(settings.DATABASE_URL)
    try:
        if apply:
            await database.initialize()
        requirements = await database["requirements"].find({}).to_list(None)
        stock_issues = await database["stock_issues"].find({}).to_list(None)
        requirement_updates, issue_updates, exceptions = _plan_backfill(requirements, stock_issues)

        summary = {
            "requirements_to_update": len(requirement_updates),
            "issues_to_update": len(issue_updates),
            "exceptions": exceptions,
            "applied": False,
        }
        print(f"Requirements to update: {len(requirement_updates)}")
        print(f"Requirement issue links/receipts to update: {len(issue_updates)}")
        print(f"Exceptions requiring owner/data review: {len(exceptions)}")
        if not apply:
            print("Dry run only; no requirement or issue documents were changed.")
            return summary

        backup_dir.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        backup_path = backup_dir / f"phase1_requirement_line_backfill_{timestamp}.json"
        backup_path.write_text(
            json.dumps({
                "requirements": [
                    next(row for row in requirements if row.get("id") == update.get("id"))
                    for update in requirement_updates
                ],
                "stock_issues": [
                    next(row for row in stock_issues if row.get("id") == update.get("id"))
                    for update in issue_updates
                ],
            }, ensure_ascii=False, indent=2, default=str),
            encoding="utf-8",
        )
        async with database.transaction():
            for requirement in requirement_updates:
                await database["requirements"].update_one({"id": requirement["id"]}, requirement)
            for issue in issue_updates:
                await database["stock_issues"].update_one({"id": issue["id"]}, issue)
            for requirement in requirement_updates:
                verified = await database["requirements"].find_one({"id": requirement["id"]})
                if not verified or verified.get("lines") != requirement.get("lines"):
                    raise RuntimeError(f"Requirement line verification failed for {requirement.get('id')}")
            for issue in issue_updates:
                verified = await database["stock_issues"].find_one({"id": issue["id"]})
                if not verified or verified.get("requirement_line_id") != issue.get("requirement_line_id"):
                    raise RuntimeError(f"Issue link verification failed for {issue.get('id')}")
        summary["applied"] = True
        summary["backup_path"] = str(backup_path)
        print(f"Applied migration. Pre-change snapshot: {backup_path}")
        return summary
    finally:
        await database.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Apply the migration; default is read-only dry run")
    parser.add_argument("--backup-dir", type=Path, help="Required with --apply; directory for pre-change JSON snapshot")
    args = parser.parse_args()
    asyncio.run(run(args.apply, args.backup_dir))


if __name__ == "__main__":
    main()
