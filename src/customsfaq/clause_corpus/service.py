import json
import sqlite3
from typing import Any, Dict, List, Sequence

from customsfaq.clause_corpus.contracts import BondedClauseCatalogItem, BondedClauseEditionRecord, BondedClauseStageSummary
from customsfaq.clause_corpus.doc_editions import (
    cst_deserialize_catalog,
    cst_serialize_catalog,
    cst_validate_stage_rows,
)


class BondedClauseCatalogConflictError(RuntimeError):
    pass


class BondedClauseCatalogService:
    def __init__(self, cst_conn: sqlite3.Connection) -> None:
        self._cst_conn = cst_conn

    def current_cst_cat_gen(self) -> int:
        cst_row = self._cst_conn.execute(
            "SELECT cst_generation FROM cst_edition_ledger WHERE cst_domain_slot = ?",
            ("catalog",),
        ).fetchone()
        return int(cst_row[0]) if cst_row else 1

    def list_cst_items(self) -> List[BondedClauseCatalogItem]:
        cst_rows = self._cst_conn.execute(
            "SELECT clause_id, clause_title, bonded_zone, clause_code, clause_tags_json, clause_trust_score, "
            "cst_base_score, clause_exp_pos, clause_is_new, cst_win_start, cst_win_end, clause_meta_json "
            "FROM cst_active_clauses ORDER BY clause_id ASC"
        ).fetchall()
        return [
            BondedClauseCatalogItem(
                clause_id=r[0],
                clause_title=r[1],
                bonded_zone=r[2],
                clause_code=r[3],
                cst_tags=tuple(json.loads(r[4])),
                clause_trust_score=float(r[5]),
                cst_base_score=float(r[6]),
                clause_exp_pos=int(r[7]),
                clause_is_new=bool(r[8]),
                cst_win_start=r[9],
                cst_win_end=r[10],
                cst_meta=json.loads(r[11]),
            )
            for r in cst_rows
        ]

    def stage_cst_batch(self, cst_batch_id: str, cst_rows: Sequence[Dict[str, Any]], cst_at: str) -> BondedClauseStageSummary:
        cst_bid = cst_batch_id.strip()
        if not cst_bid:
            raise ValueError("CST_EMPTY_BATCH_ID")
        cst_ok, cst_bad = cst_validate_stage_rows(cst_rows)
        with self._cst_conn:
            self._cst_conn.execute("DELETE FROM cst_staged_clauses WHERE cst_batch_id = ?", (cst_bid,))
            for clause_doc in cst_ok:
                self._cst_conn.execute(
                    "INSERT INTO cst_staged_clauses (cst_batch_id, clause_id, cst_snapshot_json, cst_updated_at) "
                    "VALUES (?, ?, ?, ?)",
                    (cst_bid, clause_doc.clause_id, json.dumps(clause_doc.serialize_cst_item(), ensure_ascii=False), cst_at),
                )
        return BondedClauseStageSummary(cst_batch_id=cst_bid, cst_accepted_n=len(cst_ok), cst_rejected_rows=tuple(cst_bad))

    def _save_cst_snapshot(self, cst_gen: int, cst_act: str, cst_at: str) -> BondedClauseEditionRecord:
        cst_cur = self.list_cst_items()
        cst_blob = cst_serialize_catalog(cst_cur)
        self._cst_conn.execute(
            "INSERT OR REPLACE INTO cst_catalog_snapshots (cst_generation, cst_source_action, cst_updated_at, cst_snapshot_json) "
            "VALUES (?, ?, ?, ?)",
            (cst_gen, cst_act, cst_at, cst_blob),
        )
        return BondedClauseEditionRecord(cst_generation=cst_gen, cst_item_n=len(cst_cur), cst_source_action=cst_act, cst_pub_at=cst_at)

    def _upsert_cst_row(self, clause_doc: BondedClauseCatalogItem) -> None:
        self._cst_conn.execute(
            "INSERT INTO cst_active_clauses "
            "(clause_id, clause_title, bonded_zone, clause_code, clause_tags_json, clause_trust_score, "
            "cst_base_score, clause_exp_pos, clause_is_new, cst_win_start, cst_win_end, clause_meta_json) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(clause_id) DO UPDATE SET "
            "clause_title=excluded.clause_title, bonded_zone=excluded.bonded_zone, clause_code=excluded.clause_code, "
            "clause_tags_json=excluded.clause_tags_json, clause_trust_score=excluded.clause_trust_score, "
            "cst_base_score=excluded.cst_base_score, clause_exp_pos=excluded.clause_exp_pos, "
            "clause_is_new=excluded.clause_is_new, cst_win_start=excluded.cst_win_start, "
            "cst_win_end=excluded.cst_win_end, clause_meta_json=excluded.clause_meta_json",
            (
                clause_doc.clause_id,
                clause_doc.clause_title,
                clause_doc.bonded_zone,
                clause_doc.clause_code,
                json.dumps(list(clause_doc.cst_tags), ensure_ascii=False),
                clause_doc.clause_trust_score,
                clause_doc.cst_base_score,
                clause_doc.clause_exp_pos,
                1 if clause_doc.clause_is_new else 0,
                clause_doc.cst_win_start,
                clause_doc.cst_win_end,
                json.dumps(clause_doc.cst_meta, ensure_ascii=False),
            ),
        )

    def publish_cst_batch(self, cst_batch_id: str, cst_exp_gen: int, cst_at: str) -> BondedClauseEditionRecord:
        cst_live = self.current_cst_cat_gen()
        if int(cst_exp_gen) != cst_live:
            raise BondedClauseCatalogConflictError(f"CST_STALE_GENERATION: expected={cst_exp_gen} live={cst_live}")
        cst_staged = self._cst_conn.execute(
            "SELECT cst_snapshot_json FROM cst_staged_clauses WHERE cst_batch_id = ? ORDER BY clause_id ASC",
            (cst_batch_id,),
        ).fetchall()
        if not cst_staged:
            raise ValueError(f"CST_EMPTY_STAGE_BATCH: {cst_batch_id}")
        with self._cst_conn:
            cst_has = self._cst_conn.execute("SELECT 1 FROM cst_catalog_snapshots WHERE cst_generation = ?", (cst_live,)).fetchone()
            if cst_has is None:
                self._save_cst_snapshot(cst_live, "baseline", cst_at)
            for (cst_pstr,) in cst_staged:
                clause_doc = cst_deserialize_catalog("[" + cst_pstr + "]")[0]
                self._upsert_cst_row(clause_doc)
            self._cst_conn.execute("DELETE FROM cst_staged_clauses WHERE cst_batch_id = ?", (cst_batch_id,))
            cst_next = cst_live + 1
            self._cst_conn.execute(
                "UPDATE cst_edition_ledger SET cst_generation = ?, cst_updated_at = ? WHERE cst_domain_slot = ?",
                (cst_next, cst_at, "catalog"),
            )
            return self._save_cst_snapshot(cst_next, f"publish:{cst_batch_id}", cst_at)

    def restore_cst_generation(self, cst_target_gen: int, cst_exp_gen: int, cst_at: str) -> BondedClauseEditionRecord:
        cst_live = self.current_cst_cat_gen()
        if int(cst_exp_gen) != cst_live:
            raise BondedClauseCatalogConflictError(f"CST_STALE_GENERATION: expected={cst_exp_gen} live={cst_live}")
        cst_snap = self._cst_conn.execute(
            "SELECT cst_snapshot_json FROM cst_catalog_snapshots WHERE cst_generation = ?",
            (int(cst_target_gen),),
        ).fetchone()
        if cst_snap is None:
            raise ValueError(f"CST_UNKNOWN_SNAPSHOT: {cst_target_gen}")
        clause_docs = cst_deserialize_catalog(cst_snap[0])
        with self._cst_conn:
            self._cst_conn.execute("DELETE FROM cst_active_clauses")
            for clause_doc in clause_docs:
                self._upsert_cst_row(clause_doc)
            cst_next = cst_live + 1
            self._cst_conn.execute(
                "UPDATE cst_edition_ledger SET cst_generation = ?, cst_updated_at = ? WHERE cst_domain_slot = ?",
                (cst_next, cst_at, "catalog"),
            )
            return self._save_cst_snapshot(cst_next, f"restore:{cst_target_gen}", cst_at)
