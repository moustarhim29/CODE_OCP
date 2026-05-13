from datetime import datetime
import pandas as pd
from src.db.repository import DQRepository
from src.utils.logger import logger


class IssueService:
    def __init__(self, repo: DQRepository, tables_meta: pd.DataFrame | None = None):
        self._repo = repo
        self._tables_meta = tables_meta

    def set_tables_meta(self, tables_meta: pd.DataFrame | None) -> None:
        self._tables_meta = tables_meta


    def _build_email_map(self, col: str) -> dict[str, str]:
        tm = self._tables_meta
        if tm is None or tm.empty or col not in tm.columns:
            return {}
        return (
            tm[["table_name", col]]
            .dropna(subset=[col])
            .drop_duplicates("table_name")
            .set_index("table_name")[col]
            .to_dict()
        )


    def auto_create_from_scan(self, results: list[dict]) -> int:
        if not results:
            return 0
        steward_map   = self._build_email_map("steward_email")
        owner_map     = self._build_email_map("owner_email")
        custodian_map = self._build_email_map("custodian_email")
        created = 0
        for r in results:
            if r.get("status") not in ("FAIL", "WARN"):
                continue
            if r.get("severity") not in ("critical", "warning"):
                continue
            tbl = r["table_name"]
            issue_data = {
                "run_id":          r.get("run_id", ""),
                "run_timestamp":   r.get("run_timestamp", datetime.now().isoformat()),
                "zone":            r.get("zone", ""),
                "table_name":      tbl,
                "column_name":     r["column_name"],
                "rule_type":       r.get("rule_type", ""),
                "dimension":       r.get("dimension", ""),
                "severity":        r.get("severity", "warning"),
                "failed_count":    r.get("failed_count", 0),
                "total_count":     r.get("total_count", 0),
                "pass_ratio":      r.get("pass_ratio", 0.0),
                "steward_email":   steward_map.get(tbl, ""),
                "owner_email":     owner_map.get(tbl, ""),
                "custodian_email": custodian_map.get(tbl, ""),
                "assigned_to":     steward_map.get(tbl, ""),
            }
            if self._repo.create_issue(issue_data):
                created += 1
        logger.info(f"IssueService.auto_create_from_scan: created {created} issue(s).")
        return created


    def propose_solution(self, issue_id: str, proposed_solution: str,
                         assigned_to: str = "") -> bool:
        ok = self._repo.steward_propose_solution(issue_id, proposed_solution, assigned_to)
        if ok:
            logger.info(f"IssueService: {issue_id} → pending_approval")
        return ok

    def approve(self, issue_id: str, approved_by: str, owner_comment: str = "") -> bool:
        ok = self._repo.owner_approve(issue_id, approved_by, owner_comment)
        if ok:
            logger.info(f"IssueService: {issue_id} approved by {approved_by}")
        return ok

    def reject(self, issue_id: str, owner_comment: str, rejected_by: str = "") -> bool:
        ok = self._repo.owner_reject(issue_id, owner_comment, rejected_by)
        if ok:
            logger.info(f"IssueService: {issue_id} rejected by {rejected_by}")
        return ok

    def resolve(self, issue_id: str, action_taken: str = "") -> bool:
        ok = self._repo.mark_resolved(issue_id, action_taken)
        if ok:
            logger.info(f"IssueService: {issue_id} resolved")
        return ok

    def save_remediation_plan(self, issue_id: str, remediation_type: str,
                               remediation_action: str, remediation_system: str,
                               remediation_owner: str, remediation_due: str,
                               register_ref: str = "", assigned_to: str = "",
                               owner_email: str = "") -> bool:
        return self._repo.save_remediation_plan(
            issue_id=issue_id,
            remediation_type=remediation_type,
            remediation_action=remediation_action,
            remediation_system=remediation_system,
            remediation_owner=remediation_owner,
            remediation_due=remediation_due,
            register_ref=register_ref,
            assigned_to=assigned_to,
            owner_email=owner_email,
        )


    def get_all(self, status_filter: list[str | None] = None,
                severity_filter: list[str | None] = None,
                zone_filter: str | None = None,
                table_filter: str | None = None) -> pd.DataFrame:
        return self._repo.get_all_issues(
            status_filter=status_filter,
            severity_filter=severity_filter,
            zone_filter=zone_filter,
            table_filter=table_filter,
        )

    def get_remediation_register(self) -> pd.DataFrame:
        return self._repo.get_remediation_register()

    def get_failed_rows(self, table_name: str, column_name: str | None = None,
                        limit: int = 500) -> pd.DataFrame:
        """Failed rows for a table/column — thin pass-through to repo."""
        return self._repo.get_latest_failed_rows_for_table(
            table_name, column_name=column_name, limit=limit)
