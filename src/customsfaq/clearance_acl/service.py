import json
import sqlite3
from typing import Any, Dict, List, Optional, Sequence

from customsfaq.clause_corpus.contracts import BondedClauseCatalogItem
from customsfaq.clearance_acl.contracts import (
    BondedClauseAccessGrant,
    BondedClauseRestrictionRule,
    BondedClauseVisibilitySnapshot,
)
from customsfaq.clearance_acl.tenant_guard import cst_evaluate_visibility


class BondedClauseRestrictionService:
    def __init__(self, cst_conn: sqlite3.Connection) -> None:
        self._cst_conn = cst_conn

    def current_cst_rest_gen(self) -> int:
        cst_row = self._cst_conn.execute(
            "SELECT cst_generation FROM cst_edition_ledger WHERE cst_domain_slot = ?",
            ("restriction",),
        ).fetchone()
        return int(cst_row[0]) if cst_row else 1

    def list_cst_restrictions(self) -> List[BondedClauseRestrictionRule]:
        cst_rows = self._cst_conn.execute(
            "SELECT clause_id, cst_block_reason, cst_win_start, cst_win_end, cst_is_blocked "
            "FROM cst_restriction_rules ORDER BY clause_id ASC, cst_win_start ASC"
        ).fetchall()
        return [
            BondedClauseRestrictionRule(
                clause_id=r[0],
                cst_block_reason=r[1],
                cst_win_start=r[2],
                cst_win_end=r[3],
                cst_is_blocked=bool(r[4]),
            )
            for r in cst_rows
        ]

    def set_cst_restriction(self, cst_payload: Dict[str, Any], cst_at: str) -> Dict[str, Any]:
        cst_tid = str(cst_payload.get("clause_id", cst_payload.get("item_id", ""))).strip()
        cst_rc = str(cst_payload.get("reason", cst_payload.get("reason_code", "CST_MANUAL_HOLD"))).strip()
        cst_ws = str(cst_payload.get("win_start", "2026-01-01T00:00:00Z")).strip()
        cst_we = str(cst_payload.get("win_end", "2027-01-01T00:00:00Z")).strip()
        cst_sp = bool(cst_payload.get("suspended", True))
        if not cst_tid or cst_we <= cst_ws:
            raise ValueError("CST_INVALID_RESTRICTION")
        with self._cst_conn:
            self._cst_conn.execute(
                "INSERT INTO cst_restriction_rules (clause_id, cst_block_reason, cst_win_start, cst_win_end, cst_is_blocked) "
                "VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(clause_id, cst_win_start) DO UPDATE SET "
                "cst_block_reason=excluded.cst_block_reason, cst_win_end=excluded.cst_win_end, cst_is_blocked=excluded.cst_is_blocked",
                (cst_tid, cst_rc, cst_ws, cst_we, 1 if cst_sp else 0),
            )
            self._cst_conn.execute(
                "UPDATE cst_edition_ledger SET cst_generation = cst_generation + 1, cst_updated_at = ? WHERE cst_domain_slot = ?",
                (cst_at, "restriction"),
            )
        return {"clause_id": cst_tid, "suspended": cst_sp, "restriction_generation": self.current_cst_rest_gen()}

    def upsert_cst_grant(self, cst_payload: Dict[str, Any], cst_at: str) -> Dict[str, Any]:
        cst_uid = str(cst_payload.get("user_id", "")).strip()
        cst_ten = str(cst_payload.get("tenant", "")).strip()
        cst_rol = str(cst_payload.get("role", "")).strip()
        cst_ws = str(cst_payload.get("win_start", "2026-01-01T00:00:00Z")).strip()
        cst_we = str(cst_payload.get("win_end", "2027-01-01T00:00:00Z")).strip()
        cst_rev = bool(cst_payload.get("revoked", False))
        if not cst_uid or cst_we <= cst_ws:
            raise ValueError("CST_INVALID_GRANT")
        cst_k = f"cst_grant:{cst_uid}"
        cst_doc = json.dumps(
            {"user_id": cst_uid, "tenant": cst_ten, "role": cst_rol, "win_start": cst_ws, "win_end": cst_we, "revoked": cst_rev},
            ensure_ascii=False,
        )
        with self._cst_conn:
            self._cst_conn.execute(
                "INSERT INTO cst_runtime_state (cst_state_key, cst_state_json, cst_updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(cst_state_key) DO UPDATE SET cst_state_json=excluded.cst_state_json, cst_updated_at=excluded.cst_updated_at",
                (cst_k, cst_doc, cst_at),
            )
            self._cst_conn.execute(
                "UPDATE cst_edition_ledger SET cst_generation = cst_generation + 1, cst_updated_at = ? WHERE cst_domain_slot = ?",
                (cst_at, "restriction"),
            )
        return {"user_id": cst_uid, "revoked": cst_rev, "restriction_generation": self.current_cst_rest_gen()}

    def get_cst_grant(self, cst_uid: Optional[str]) -> Optional[BondedClauseAccessGrant]:
        if not cst_uid:
            return None
        cst_row = self._cst_conn.execute(
            "SELECT cst_state_json FROM cst_runtime_state WHERE cst_state_key = ?",
            (f"cst_grant:{cst_uid}",),
        ).fetchone()
        if cst_row is None:
            return None
        cst_d = json.loads(cst_row[0])
        return BondedClauseAccessGrant(
            cst_user_id=str(cst_d["user_id"]),
            cst_tenant=str(cst_d["tenant"]),
            cst_role=str(cst_d["role"]),
            cst_win_start=str(cst_d["win_start"]),
            cst_win_end=str(cst_d["win_end"]),
            cst_revoked=bool(cst_d["revoked"]),
        )

    def evaluate_cst_items(
        self,
        clause_docs: Sequence[BondedClauseCatalogItem],
        cst_at: str,
        cst_uid: Optional[str] = None,
    ) -> BondedClauseVisibilitySnapshot:
        cst_gr = self.get_cst_grant(cst_uid)
        cst_vids, cst_blk, cst_am, cst_mr = cst_evaluate_visibility(
            clause_docs, self.list_cst_restrictions(), cst_at, cst_grant=cst_gr
        )
        return BondedClauseVisibilitySnapshot(
            cst_rest_gen=self.current_cst_rest_gen(),
            cst_visible_ids=tuple(cst_vids),
            cst_blocked=tuple(cst_blk),
            cst_all_masked=cst_am,
            cst_mask_reason=cst_mr,
        )
