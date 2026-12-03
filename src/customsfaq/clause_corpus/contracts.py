from dataclasses import dataclass, field
from typing import Any, Dict, Tuple


@dataclass(frozen=True)
class BondedClauseCatalogItem:
    clause_id: str
    clause_title: str
    bonded_zone: str
    clause_code: str
    cst_tags: Tuple[str, ...]
    clause_trust_score: float
    cst_base_score: float
    clause_exp_pos: int
    clause_is_new: bool
    cst_win_start: str
    cst_win_end: str
    cst_meta: Dict[str, Any] = field(default_factory=dict)

    def serialize_cst_item(self) -> Dict[str, Any]:
        return {
            "clause_id": self.clause_id,
            "title": self.clause_title,
            "bonded_zone": self.bonded_zone,
            "spec_code": self.clause_code,
            "tags": list(self.cst_tags),
            "clause_trust_score": self.clause_trust_score,
            "cst_base_score": self.cst_base_score,
            "exposure_pos": self.clause_exp_pos,
            "is_new": self.clause_is_new,
            "window_start": self.cst_win_start,
            "window_end": self.cst_win_end,
            "extra_meta": dict(self.cst_meta),
        }


@dataclass(frozen=True)
class BondedClauseRejectedRow:
    cst_row_idx: int
    cst_cand_id: str
    cst_block_reason: str
    cst_detail: str

    def serialize_cst_rejected(self) -> Dict[str, Any]:
        return {
            "row_index": self.cst_row_idx,
            "candidate_id": self.cst_cand_id,
            "reason_code": self.cst_block_reason,
            "detail": self.cst_detail,
        }


@dataclass(frozen=True)
class BondedClauseStageSummary:
    cst_batch_id: str
    cst_accepted_n: int
    cst_rejected_rows: Tuple[BondedClauseRejectedRow, ...]

    def serialize_cst_stage(self) -> Dict[str, Any]:
        return {
            "batch_id": self.cst_batch_id,
            "accepted_count": self.cst_accepted_n,
            "rejected": [r.serialize_cst_rejected() for r in self.cst_rejected_rows],
        }


@dataclass(frozen=True)
class BondedClauseEditionRecord:
    cst_generation: int
    cst_item_n: int
    cst_source_action: str
    cst_pub_at: str

    def serialize_cst_edition(self) -> Dict[str, Any]:
        return {
            "generation": self.cst_generation,
            "item_count": self.cst_item_n,
            "source_action": self.cst_source_action,
            "published_at": self.cst_pub_at,
        }
