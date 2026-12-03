import json
import sqlite3
from pathlib import Path
from typing import Any, Dict, Optional

from customsfaq.dialog_rewriter.contracts import BondedClauseParsedQuery
from customsfaq.clearance_acl.contracts import BondedClauseVisibilitySnapshot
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
    ) -> SessionReceipt:
        cst_editions = BondedClauseEditionVector(
            cst_lex_g=cst_parsed.cst_lex_gen,
            cst_cat_g=cst_cat_gen,
            cst_res_g=cst_vis.cst_rest_gen,
            cst_tel_g=cst_tel_gen,
        )
        cst_iids = tuple(e.clause_id for e in cst_plan.cst_entries)
        cst_dig = cst_compute_edition_digest(cst_editions, cst_iids, cst_plan.cst_outcome_code)
        cst_rid = cst_build_receipt_id(cst_at, cst_parsed.clause_query, cst_dig)
        with self._cst_conn:
            self._cst_conn.execute(
                "INSERT OR REPLACE INTO cst_issued_receipts "
                "(cst_receipt_id, cst_issued_at, cst_query_text, cst_outcome_code, cst_editions_json, cst_edition_digest, cst_result_ids_json, cst_feedback_cnt) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, COALESCE((SELECT cst_feedback_cnt FROM cst_issued_receipts WHERE cst_receipt_id = ?), 0))",
                (
                    cst_rid,
                    cst_at,
                    cst_parsed.clause_query,
                    cst_plan.cst_outcome_code,
                    json.dumps(cst_editions.serialize_cst_editions(), sort_keys=True),
                    cst_dig,
                    json.dumps(list(cst_iids), ensure_ascii=False),
                    cst_rid,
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
        )
        if cst_export is not None:
            cst_atomic_write_json(cst_export, cst_slip.serialize_cst_receipt())
        return cst_slip

    def load_cst_receipt(self, cst_receipt_id: str) -> Optional[SessionReceipt]:
        cst_row = self._cst_conn.execute(
            "SELECT cst_receipt_id, cst_issued_at, cst_query_text, cst_outcome_code, cst_editions_json, cst_edition_digest, cst_result_ids_json, cst_feedback_cnt "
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
        )

    def verify_cst_receipt(self, cst_receipt_id: str) -> BondedClauseReceiptCheck:
        cst_slip = self.load_cst_receipt(cst_receipt_id)
        if cst_slip is None:
            return BondedClauseReceiptCheck(cst_receipt_id=cst_receipt_id, cst_valid=False, cst_block_reason="CST_RECEIPT_NOT_FOUND")
        cst_live = self.read_cst_editions()
        return cst_compare_editions(cst_receipt_id, cst_slip.cst_editions, cst_live)

    def submit_cst_feedback(self, cst_receipt_id: str, cst_note: str, cst_at: str) -> Dict[str, Any]:
        cst_chk = self.verify_cst_receipt(cst_receipt_id)
        if not cst_chk.cst_valid:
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
