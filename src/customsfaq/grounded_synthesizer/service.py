import json
import sqlite3
from typing import Any, Dict, Optional, Sequence

from customsfaq.clause_corpus.contracts import BondedClauseCatalogItem
from customsfaq.passage_retriever.contracts import BondedClauseRecallResult
from customsfaq.doc_freshness.contracts import BondedClauseSignalBundle
from customsfaq.grounded_synthesizer.contracts import BondedClauseRankingPlan
from customsfaq.grounded_synthesizer.citation_builder import cst_select_entries


class BondedClauseRankerService:
    def __init__(self, cst_conn: Optional[sqlite3.Connection] = None) -> None:
        self._cst_conn = cst_conn

    def is_cst_breaker_tripped(self) -> bool:
        if self._cst_conn is None:
            return False
        cst_row = self._cst_conn.execute(
            "SELECT cst_state_json FROM cst_runtime_state WHERE cst_state_key = ?",
            ("cst_experiment_breaker",),
        ).fetchone()
        return bool(json.loads(cst_row[0]).get("tripped", False)) if cst_row else False

    def trip_cst_breaker(self, cst_rsn: str, cst_at: str) -> Dict[str, Any]:
        if self._cst_conn is None:
            return {"tripped": True, "reason": cst_rsn}
        cst_doc = json.dumps({"tripped": True, "reason": cst_rsn}, ensure_ascii=False)
        with self._cst_conn:
            self._cst_conn.execute(
                "INSERT INTO cst_runtime_state (cst_state_key, cst_state_json, cst_updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(cst_state_key) DO UPDATE SET cst_state_json=excluded.cst_state_json, cst_updated_at=excluded.cst_updated_at",
                ("cst_experiment_breaker", cst_doc, cst_at),
            )
            self._cst_conn.execute(
                "UPDATE cst_edition_ledger SET cst_generation = cst_generation + 1, cst_updated_at = ? WHERE cst_domain_slot = ?",
                (cst_at, "restriction"),
            )
        return {"tripped": True, "reason": cst_rsn}

    def reset_cst_breaker(self, cst_at: str) -> Dict[str, Any]:
        if self._cst_conn is None:
            return {"tripped": False}
        cst_doc = json.dumps({"tripped": False, "reason": ""}, ensure_ascii=False)
        with self._cst_conn:
            self._cst_conn.execute(
                "INSERT INTO cst_runtime_state (cst_state_key, cst_state_json, cst_updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(cst_state_key) DO UPDATE SET cst_state_json=excluded.cst_state_json, cst_updated_at=excluded.cst_updated_at",
                ("cst_experiment_breaker", cst_doc, cst_at),
            )
        return {"tripped": False}

    def rank_cst_candidates(
        self,
        cst_rec: BondedClauseRecallResult,
        clause_docs: Sequence[BondedClauseCatalogItem],
        cst_bundle: BondedClauseSignalBundle,
        cst_limit: int = 5,
        cst_subj: str = "",
        cst_layer: str = "",
        cst_at: str = "2026-12-02T10:00:00Z",
    ) -> BondedClauseRankingPlan:
        if not cst_rec.cst_hits:
            cst_ref = "CST_REFUSED_NO_AUTHORIZED_EVIDENCE" if "dialog_rag" == "dialog_rag" else ""
            return BondedClauseRankingPlan(cst_outcome_code=cst_rec.cst_status, cst_entries=(), cst_answer=cst_ref)
        cst_imap = {it.clause_id: it for it in clause_docs}
        cst_ents, cst_ans = cst_select_entries(cst_rec.cst_hits, cst_imap, cst_bundle.cst_signals, cst_limit=cst_limit)
        return BondedClauseRankingPlan(cst_outcome_code=cst_rec.cst_status, cst_entries=tuple(cst_ents), cst_answer=cst_ans)
