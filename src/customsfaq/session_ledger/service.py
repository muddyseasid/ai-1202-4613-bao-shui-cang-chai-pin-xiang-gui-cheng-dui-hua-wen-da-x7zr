import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

from customsfaq.dialog_rewriter.contracts import BondedClauseParsedQuery
from customsfaq.clearance_acl.contracts import BondedClauseVisibilitySnapshot
from customsfaq.clearance_acl.tenant_guard import cst_in_half_open
from customsfaq.grounded_synthesizer.contracts import BondedClauseRankingPlan
from customsfaq.session_ledger.contracts import BondedClauseEditionVector, BondedClauseReceiptCheck, SessionReceipt
from customsfaq.session_ledger.qa_invalidation import (
    cst_atomic_write_json,
    cst_build_receipt_id,
    cst_compare_editions,
    cst_compute_edition_digest,
)


class BondedClauseStaleReceiptError(RuntimeError):
    def __init__(self, cst_chk: BondedClauseReceiptCheck) -> None:
        super().__init__(cst_chk.cst_block_reason)
        self.cst_check = cst_chk


class BondedClauseReceiptForbiddenError(RuntimeError):
    """回执归属与核验调用方不一致（非原审单员），映射 HTTP 403。"""

    def __init__(self, cst_chk: BondedClauseReceiptCheck) -> None:
        super().__init__(cst_chk.cst_block_reason)
        self.cst_check = cst_chk


def cst_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class BondedClauseAuditService:
    def __init__(self, cst_conn: sqlite3.Connection) -> None:
        self._cst_conn = cst_conn

    def read_cst_editions(self) -> BondedClauseEditionVector:
        cst_rows = self._cst_conn.execute("SELECT cst_domain_slot, cst_generation FROM cst_edition_ledger").fetchall()
        cst_vals = {str(sl): int(gn) for sl, gn in cst_rows}
        return BondedClauseEditionVector(
            cst_lex_g=cst_vals.get("lexicon", 1),
            cst_cat_g=cst_vals.get("catalog", 1),
            cst_res_g=cst_vals.get("restriction", 1),
            cst_tel_g=cst_vals.get("telemetry", 1),
        )

    def issue_cst_receipt(
        self,
        cst_parsed: BondedClauseParsedQuery,
        cst_vis: BondedClauseVisibilitySnapshot,
        cst_plan: BondedClauseRankingPlan,
        cst_cat_gen: int,
        cst_tel_gen: int,
        cst_at: str,
        cst_export: Optional[Path] = None,
        cst_owner_user_id: Optional[str] = None,
    ) -> SessionReceipt:
        cst_owner = str(cst_owner_user_id or "").strip()
        cst_editions = BondedClauseEditionVector(
            cst_lex_g=cst_parsed.cst_lex_gen,
            cst_cat_g=cst_cat_gen,
            cst_res_g=cst_vis.cst_rest_gen,
            cst_tel_g=cst_tel_gen,
        )
        cst_iids = tuple(e.clause_id for e in cst_plan.cst_entries)
        cst_dig = cst_compute_edition_digest(cst_editions, cst_iids, cst_plan.cst_outcome_code)
        cst_rid = cst_build_receipt_id(cst_at, cst_parsed.clause_query, cst_dig, cst_owner)
        with self._cst_conn:
            self._cst_conn.execute(
                "INSERT OR REPLACE INTO cst_issued_receipts "
                "(cst_receipt_id, cst_issued_at, cst_query_text, cst_outcome_code, cst_editions_json, cst_edition_digest, "
                "cst_result_ids_json, cst_feedback_cnt, cst_owner_user_id) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, COALESCE((SELECT cst_feedback_cnt FROM cst_issued_receipts WHERE cst_receipt_id = ?), 0), ?)",
                (
                    cst_rid,
                    cst_at,
                    cst_parsed.clause_query,
                    cst_plan.cst_outcome_code,
                    json.dumps(cst_editions.serialize_cst_editions(), sort_keys=True),
                    cst_dig,
                    json.dumps(list(cst_iids), ensure_ascii=False),
                    cst_rid,
                    cst_owner,
                ),
            )
        cst_slip = SessionReceipt(
            cst_receipt_id=cst_rid,
            cst_issued_at=cst_at,
            cst_query_text=cst_parsed.clause_query,
            cst_outcome_code=cst_plan.cst_outcome_code,
            cst_editions=cst_editions,
            cst_edition_digest=cst_dig,
            cst_item_ids=cst_iids,
            cst_feedback_cnt=0,
            cst_owner_user_id=cst_owner,
        )
        if cst_export is not None:
            cst_atomic_write_json(cst_export, cst_slip.serialize_cst_receipt())
        return cst_slip

    def load_cst_receipt(self, cst_receipt_id: str) -> Optional[SessionReceipt]:
        cst_row = self._cst_conn.execute(
            "SELECT cst_receipt_id, cst_issued_at, cst_query_text, cst_outcome_code, cst_editions_json, cst_edition_digest, "
            "cst_result_ids_json, cst_feedback_cnt, cst_owner_user_id "
            "FROM cst_issued_receipts WHERE cst_receipt_id = ?",
            (cst_receipt_id,),
        ).fetchone()
        if cst_row is None:
            return None
        cst_ed = json.loads(cst_row[4])
        return SessionReceipt(
            cst_receipt_id=cst_row[0],
            cst_issued_at=cst_row[1],
            cst_query_text=cst_row[2],
            cst_outcome_code=cst_row[3],
            cst_editions=BondedClauseEditionVector(
                cst_lex_g=int(cst_ed["lexicon"]),
                cst_cat_g=int(cst_ed["catalog"]),
                cst_res_g=int(cst_ed["restriction"]),
                cst_tel_g=int(cst_ed["telemetry"]),
            ),
            cst_edition_digest=cst_row[5],
            cst_item_ids=tuple(json.loads(cst_row[6])),
            cst_feedback_cnt=int(cst_row[7]),
            cst_owner_user_id=str(cst_row[8] or ""),
        )

    def _load_cst_owner_grant(self, cst_owner: str) -> Optional[Dict[str, Any]]:
        cst_row = self._cst_conn.execute(
            "SELECT cst_state_json FROM cst_runtime_state WHERE cst_state_key = ?",
            (f"cst_grant:{cst_owner}",),
        ).fetchone()
        if cst_row is None:
            return None
        try:
            cst_doc = json.loads(cst_row[0])
        except (TypeError, ValueError):
            return None
        return cst_doc if isinstance(cst_doc, dict) else None

    def verify_cst_receipt(
        self,
        cst_receipt_id: str,
        cst_actor_user_id: Optional[str] = None,
        cst_at: Optional[str] = None,
    ) -> BondedClauseReceiptCheck:
        cst_slip = self.load_cst_receipt(cst_receipt_id)
        if cst_slip is None:
            return BondedClauseReceiptCheck(cst_receipt_id=cst_receipt_id, cst_valid=False, cst_block_reason="CST_RECEIPT_NOT_FOUND")
        cst_owner = str(cst_slip.cst_owner_user_id or "")
        cst_actor = str(cst_actor_user_id or "")
        cst_live = self.read_cst_editions()
        cst_chk = cst_compare_editions(cst_receipt_id, cst_slip.cst_editions, cst_live)
        cst_chk = BondedClauseReceiptCheck(
            cst_receipt_id=cst_chk.cst_receipt_id,
            cst_valid=cst_chk.cst_valid,
            cst_block_reason=cst_chk.cst_block_reason,
            cst_mismatched=cst_chk.cst_mismatched,
            cst_bound_ed=cst_chk.cst_bound_ed,
            cst_live_ed=cst_chk.cst_live_ed,
            cst_owner_user_id=cst_owner,
            cst_actor_user_id=cst_actor,
        )
        # 四维世代漂移（词典/目录/禁售规则/遥测内容变更）优先判定为陈旧回执。
        if not cst_chk.cst_valid:
            return cst_chk
        # 回执只供原审单员核验：显式声明调用方身份时必须与归属一致。
        if cst_owner and cst_actor and cst_actor != cst_owner:
            return BondedClauseReceiptCheck(
                cst_receipt_id=cst_receipt_id,
                cst_valid=False,
                cst_block_reason="CST_RECEIPT_OWNER_MISMATCH",
                cst_mismatched=(),
                cst_bound_ed=cst_chk.cst_bound_ed,
                cst_live_ed=cst_chk.cst_live_ed,
                cst_owner_user_id=cst_owner,
                cst_actor_user_id=cst_actor,
                cst_authorization={"owner_only": True},
            )
        # 授权有效期复核：撤权或超出半开授权窗 [start, end) 时旧回执即时失效；
        # 授权是按用户存放在 cst_runtime_state 的运行时凭据，撤一人不影响他人回执。
        if cst_owner:
            cst_check_at = cst_at or cst_now_iso()
            cst_grant = self._load_cst_owner_grant(cst_owner)
            cst_auth: Dict[str, Any] = {"checked_at": cst_check_at}
            if cst_grant is None:
                cst_reason = "CST_GRANT_NOT_FOUND"
            elif bool(cst_grant.get("revoked", False)):
                cst_reason = "CST_GRANT_REVOKED"
            elif not cst_in_half_open(cst_check_at, str(cst_grant.get("win_start", "")), str(cst_grant.get("win_end", ""))):
                cst_reason = "CST_GRANT_EXPIRED"
            else:
                cst_reason = ""
                cst_auth.update(
                    {
                        "user_id": cst_owner,
                        "tenant": str(cst_grant.get("tenant", "")),
                        "role": str(cst_grant.get("role", "")),
                        "win_start": str(cst_grant.get("win_start", "")),
                        "win_end": str(cst_grant.get("win_end", "")),
                        "revoked": False,
                    }
                )
            if cst_reason:
                cst_auth.update(
                    {
                        "user_id": cst_owner,
                        "revoked": bool((cst_grant or {}).get("revoked", False)),
                        "win_start": str((cst_grant or {}).get("win_start", "")),
                        "win_end": str((cst_grant or {}).get("win_end", "")),
                    }
                )
                return BondedClauseReceiptCheck(
                    cst_receipt_id=cst_receipt_id,
                    cst_valid=False,
                    cst_block_reason=cst_reason,
                    cst_mismatched=(),
                    cst_bound_ed=cst_chk.cst_bound_ed,
                    cst_live_ed=cst_chk.cst_live_ed,
                    cst_owner_user_id=cst_owner,
                    cst_actor_user_id=cst_actor,
                    cst_authorization=cst_auth,
                )
            return BondedClauseReceiptCheck(
                cst_receipt_id=cst_receipt_id,
                cst_valid=True,
                cst_block_reason="CST_RECEIPT_VALID",
                cst_mismatched=(),
                cst_bound_ed=cst_chk.cst_bound_ed,
                cst_live_ed=cst_chk.cst_live_ed,
                cst_owner_user_id=cst_owner,
                cst_actor_user_id=cst_actor,
                cst_authorization=cst_auth,
            )
        return cst_chk

    def submit_cst_feedback(
        self,
        cst_receipt_id: str,
        cst_note: str,
        cst_at: str,
        cst_actor_user_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        cst_chk = self.verify_cst_receipt(cst_receipt_id, cst_actor_user_id=cst_actor_user_id, cst_at=cst_at)
        if not cst_chk.cst_valid:
            if cst_chk.cst_block_reason == "CST_RECEIPT_OWNER_MISMATCH":
                raise BondedClauseReceiptForbiddenError(cst_chk)
            raise BondedClauseStaleReceiptError(cst_chk)
        with self._cst_conn:
            self._cst_conn.execute(
                "UPDATE cst_issued_receipts SET cst_feedback_cnt = cst_feedback_cnt + 1 WHERE cst_receipt_id = ?",
                (cst_receipt_id,),
            )
            self._cst_conn.execute(
                "INSERT INTO cst_runtime_state (cst_state_key, cst_state_json, cst_updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(cst_state_key) DO UPDATE SET cst_state_json=excluded.cst_state_json, cst_updated_at=excluded.cst_updated_at",
                (f"cst_fb:{cst_receipt_id}", json.dumps({"note": cst_note, "at": cst_at}, ensure_ascii=False), cst_at),
            )
        cst_upd = self.load_cst_receipt(cst_receipt_id)
        return {
            "receipt_id": cst_receipt_id,
            "accepted": True,
            "feedback_count": cst_upd.cst_feedback_cnt if cst_upd else 1,
            "live_editions": cst_chk.cst_live_ed,
        }
