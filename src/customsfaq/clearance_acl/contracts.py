from dataclasses import dataclass, field
from typing import Any, Dict, Tuple


@dataclass(frozen=True)
class BondedClauseRestrictionRule:
    clause_id: str
    cst_block_reason: str
    cst_win_start: str
    cst_win_end: str
    cst_is_blocked: bool

    def serialize_cst_restriction(self) -> Dict[str, Any]:
        return {
            "clause_id": self.clause_id,
            "reason_code": self.cst_block_reason,
            "win_start": self.cst_win_start,
            "win_end": self.cst_win_end,
            "suspended": self.cst_is_blocked,
        }


@dataclass(frozen=True)
class BondedClauseAccessGrant:
    cst_user_id: str
    cst_tenant: str
    cst_role: str
    cst_win_start: str
    cst_win_end: str
    cst_revoked: bool

    def serialize_cst_grant(self) -> Dict[str, Any]:
        return {
            "user_id": self.cst_user_id,
            "tenant": self.cst_tenant,
            "role": self.cst_role,
            "win_start": self.cst_win_start,
            "win_end": self.cst_win_end,
            "revoked": self.cst_revoked,
        }


@dataclass(frozen=True)
class BondedClauseGateDecision:
    clause_id: str
    cst_allowed: bool
    cst_block_reason: str

    def serialize_cst_decision(self) -> Dict[str, Any]:
        return {
            "clause_id": self.clause_id,
            "allowed": self.cst_allowed,
            "reason_code": self.cst_block_reason,
        }


@dataclass(frozen=True)
class BondedClauseVisibilitySnapshot:
    cst_rest_gen: int
    cst_visible_ids: Tuple[str, ...] = field(default_factory=tuple)
    cst_blocked: Tuple[BondedClauseGateDecision, ...] = field(default_factory=tuple)
    cst_all_masked: bool = False
    cst_mask_reason: str = ""

    def serialize_cst_visibility(self) -> Dict[str, Any]:
        return {
            "restriction_generation": self.cst_rest_gen,
            "visible_ids": list(self.cst_visible_ids),
            "blocked": [b.serialize_cst_decision() for b in self.cst_blocked],
            "all_masked": self.cst_all_masked,
            "mask_reason": self.cst_mask_reason,
        }
