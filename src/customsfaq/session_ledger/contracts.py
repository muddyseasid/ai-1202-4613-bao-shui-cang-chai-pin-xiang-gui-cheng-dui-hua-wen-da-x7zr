from dataclasses import dataclass, field
from typing import Any, Dict, Tuple


@dataclass(frozen=True)
class BondedClauseEditionVector:
    cst_lex_g: int
    cst_cat_g: int
    cst_res_g: int
    cst_tel_g: int

    def serialize_cst_editions(self) -> Dict[str, int]:
        return {
            "lexicon": self.cst_lex_g,
            "catalog": self.cst_cat_g,
            "restriction": self.cst_res_g,
            "telemetry": self.cst_tel_g,
        }


@dataclass(frozen=True)
class SessionReceipt:
    cst_receipt_id: str
    cst_issued_at: str
    cst_query_text: str
    cst_outcome_code: str
    cst_editions: BondedClauseEditionVector
    cst_edition_digest: str
    cst_item_ids: Tuple[str, ...] = field(default_factory=tuple)
    cst_feedback_cnt: int = 0
    cst_owner_user_id: str = ""

    def serialize_cst_receipt(self) -> Dict[str, Any]:
        return {
            "receipt_id": self.cst_receipt_id,
            "issued_at": self.cst_issued_at,
            "query_text": self.cst_query_text,
            "outcome_code": self.cst_outcome_code,
            "editions": self.cst_editions.serialize_cst_editions(),
            "edition_digest": self.cst_edition_digest,
            "item_ids": list(self.cst_item_ids),
            "feedback_count": self.cst_feedback_cnt,
            "owner_user_id": self.cst_owner_user_id,
        }


@dataclass(frozen=True)
class BondedClauseReceiptCheck:
    cst_receipt_id: str
    cst_valid: bool
    cst_block_reason: str
    cst_mismatched: Tuple[str, ...] = field(default_factory=tuple)
    cst_bound_ed: Dict[str, int] = field(default_factory=dict)
    cst_live_ed: Dict[str, int] = field(default_factory=dict)
    cst_owner_user_id: str = ""
    cst_actor_user_id: str = ""
    cst_authorization: Dict[str, Any] = field(default_factory=dict)

    def serialize_cst_check(self) -> Dict[str, Any]:
        return {
            "receipt_id": self.cst_receipt_id,
            "valid": self.cst_valid,
            "reason_code": self.cst_block_reason,
            "mismatched_slots": list(self.cst_mismatched),
            "bound_editions": dict(self.cst_bound_ed),
            "live_editions": dict(self.cst_live_ed),
            "owner_user_id": self.cst_owner_user_id,
            "actor_user_id": self.cst_actor_user_id,
            "authorization": dict(self.cst_authorization),
        }
