from dataclasses import dataclass, field
from typing import Any, Dict, Tuple


@dataclass(frozen=True)
class BondedClauseRecallHit:
    clause_id: str
    cst_bm25: float
    cst_sec_raw: float
    cst_rrf: float
    cst_ips: float
    cst_matched: Tuple[str, ...]
    cst_ch_note: str
    cst_tier: int = 0

    def serialize_cst_hit(self) -> Dict[str, Any]:
        return {
            "clause_id": self.clause_id,
            "bm25_raw": round(self.cst_bm25, 6),
            "secondary_raw": round(self.cst_sec_raw, 6),
            "rrf_score": round(self.cst_rrf, 6),
            "ips_weight": round(self.cst_ips, 6),
            "matched_terms": list(self.cst_matched),
            "channel_note": self.cst_ch_note,
            "relaxation_tier": self.cst_tier,
        }


@dataclass(frozen=True)
class BondedClauseRecallResult:
    cst_status: str
    cst_tier_used: int
    cst_trace: Tuple[str, ...] = field(default_factory=tuple)
    cst_hits: Tuple[BondedClauseRecallHit, ...] = field(default_factory=tuple)

    def serialize_cst_recall(self) -> Dict[str, Any]:
        return {
            "status_code": self.cst_status,
            "relaxation_tier": self.cst_tier_used,
            "relaxation_trace": list(self.cst_trace),
            "hits": [h.serialize_cst_hit() for h in self.cst_hits],
        }
