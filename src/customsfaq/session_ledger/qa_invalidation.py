import hashlib
import json
import os
from pathlib import Path
from typing import Dict, List, Sequence

from customsfaq.session_ledger.contracts import BondedClauseEditionVector, BondedClauseReceiptCheck


def cst_compute_edition_digest(cst_editions: BondedClauseEditionVector, cst_iids: Sequence[str], cst_outc: str) -> str:
    cst_body = json.dumps(
        {"editions": cst_editions.serialize_cst_editions(), "items": list(cst_iids), "outcome": cst_outc, "pkg": "customsfaq"},
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(cst_body.encode("utf-8")).hexdigest()[:24]


def cst_build_receipt_id(cst_at: str, clause_query: str, cst_dig: str, cst_owner: str = "") -> str:
    cst_seed = f"{cst_at}|{clause_query}|{cst_dig}|{cst_owner or ''}|SES"
    return "SES-" + hashlib.sha256(cst_seed.encode("utf-8")).hexdigest()[:12].upper()


def cst_compare_editions(
    cst_receipt_id: str,
    cst_bound: BondedClauseEditionVector,
    cst_live: BondedClauseEditionVector,
) -> BondedClauseReceiptCheck:
    cst_bm = cst_bound.serialize_cst_editions()
    cst_lm = cst_live.serialize_cst_editions()
    cst_diffs: List[str] = [sl for sl in ("lexicon", "catalog", "restriction", "telemetry") if cst_bm[sl] != cst_lm[sl]]
    if cst_diffs:
        return BondedClauseReceiptCheck(
            cst_receipt_id=cst_receipt_id,
            cst_valid=False,
            cst_block_reason="CST_STALE_EDITION_MISMATCH",
            cst_mismatched=tuple(cst_diffs),
            cst_bound_ed=cst_bm,
            cst_live_ed=cst_lm,
        )
    return BondedClauseReceiptCheck(
        cst_receipt_id=cst_receipt_id,
        cst_valid=True,
        cst_block_reason="CST_RECEIPT_VALID",
        cst_mismatched=(),
        cst_bound_ed=cst_bm,
        cst_live_ed=cst_lm,
    )


def cst_atomic_write_json(cst_dst: Path, cst_payload: Dict[str, object]) -> Path:
    cst_dst.parent.mkdir(parents=True, exist_ok=True)
    cst_tmp = cst_dst.with_suffix(cst_dst.suffix + ".tmp")
    cst_tmp.write_text(json.dumps(cst_payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(cst_tmp, cst_dst)
    return cst_dst
