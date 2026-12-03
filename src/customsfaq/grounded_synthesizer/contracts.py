from dataclasses import dataclass, field
from typing import Any, Dict, Tuple


@dataclass(frozen=True)
class BondedClauseRankedEntry:
    clause_id: str
    clause_title: str
    bonded_zone: str
    cst_score: float
    cst_prob: float
    cst_sig_val: float
    cst_sig_src: str
    cst_fb_reason: str
    cst_dec_reason: str
    cst_ood: bool = False
    cst_exp_arm: str = ""
    cst_quote: str = ""
    cst_qstart: int = -1
    cst_qend: int = -1
    cst_members: Tuple[str, ...] = field(default_factory=tuple)

    def serialize_cst_entry(self) -> Dict[str, Any]:
        cst_out: Dict[str, Any] = {
            "clause_id": self.clause_id,
            "title": self.clause_title,
            "bonded_zone": self.bonded_zone,
            "final_score": round(self.cst_score, 6),
            "calibrated_prob": round(self.cst_prob, 6),
            "signal": {
                "value": round(self.cst_sig_val, 6),
                "unit": "score",
                "source": self.cst_sig_src,
                "fallback_reason": self.cst_fb_reason,
            },
            "decision_reason": self.cst_dec_reason,
            "ood_rejected": self.cst_ood,
        }
        if self.cst_exp_arm:
            cst_out["assigned_arm"] = self.cst_exp_arm
        if self.cst_quote:
            cst_out["citation"] = {
                "quote": self.cst_quote,
                "start": self.cst_qstart,
                "end": self.cst_qend,
            }
        if self.cst_members:
            cst_out["cluster_members"] = list(self.cst_members)
        return cst_out


@dataclass(frozen=True)
class BondedClauseRankingPlan:
    cst_outcome_code: str
    cst_entries: Tuple[BondedClauseRankedEntry, ...] = field(default_factory=tuple)
    cst_quotas: Dict[str, int] = field(default_factory=dict)
    cst_exp_arm: str = ""
    cst_tripped: bool = False
    cst_trip_msg: str = ""
    cst_answer: str = ""

    def serialize_cst_plan(self) -> Dict[str, Any]:
        return {
            "outcome_code": self.cst_outcome_code,
            "cited_passages": [e.serialize_cst_entry() for e in self.cst_entries],
            "quota_allocation": dict(self.cst_quotas),
            "experiment_arm": self.cst_exp_arm,
            "breaker_tripped": self.cst_tripped,
            "breaker_reason": self.cst_trip_msg,
            "grounded_answer": self.cst_answer,
        }
