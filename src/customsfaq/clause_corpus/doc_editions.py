import json
from typing import Any, Dict, List, Sequence, Tuple

from customsfaq.clause_corpus.contracts import BondedClauseCatalogItem, BondedClauseRejectedRow

_CST_EMPTY_SENTINELS = {"", "-", "n/a", "null", "none", "未知"}


def cst_validate_stage_rows(
    cst_raw_batch: Sequence[Dict[str, Any]],
) -> Tuple[List[BondedClauseCatalogItem], List[BondedClauseRejectedRow]]:
    cst_ok: List[BondedClauseCatalogItem] = []
    cst_bad: List[BondedClauseRejectedRow] = []
    cst_seen_keys = set()

    for cst_idx, cst_rec in enumerate(cst_raw_batch):
        if not isinstance(cst_rec, dict):
            cst_bad.append(BondedClauseRejectedRow(cst_idx, "", "CST_MALFORMED_ROW", "clause row must be dict"))
            continue
        cst_iid = str(cst_rec.get("clause_id", cst_rec.get("item_id", ""))).strip()
        cst_ttl = str(cst_rec.get("title", cst_rec.get("clause_title", ""))).strip()
        cst_zn = str(cst_rec.get("bonded_zone", cst_rec.get("zone", ""))).strip()
        cst_cd = str(cst_rec.get("spec_code", cst_rec.get("code", ""))).strip()

        if cst_iid.lower() in _CST_EMPTY_SENTINELS:
            cst_bad.append(BondedClauseRejectedRow(cst_idx, cst_iid, "CST_MISSING_ID", "missing clause_id"))
            continue
        if cst_iid in cst_seen_keys:
            cst_bad.append(BondedClauseRejectedRow(cst_idx, cst_iid, "CST_DUPLICATE_BATCH_ID", "duplicate clause_id"))
            continue
        if cst_ttl.lower() in _CST_EMPTY_SENTINELS or cst_zn.lower() in _CST_EMPTY_SENTINELS or cst_cd.lower() in _CST_EMPTY_SENTINELS:
            cst_bad.append(BondedClauseRejectedRow(cst_idx, cst_iid, "CST_MISSING_REQUIRED_FIELD", "clause title/zone/code missing"))
            continue

        cst_rtags = cst_rec.get("tags", [])
        if not isinstance(cst_rtags, list) or not [t for t in cst_rtags if str(t).strip()]:
            cst_bad.append(BondedClauseRejectedRow(cst_idx, cst_iid, "CST_EMPTY_TAGS", "clause tags empty"))
            continue
        cst_tags = tuple(str(t).strip() for t in cst_rtags if str(t).strip())

        try:
            cst_mv = float(cst_rec.get("clause_trust_score", cst_rec.get("base_metric", -1.0)))
            cst_sv = float(cst_rec.get("cst_base_score", cst_rec.get("base_score", -1.0)))
            cst_ep = max(1, int(cst_rec.get("exposure_pos", 1)))
        except (TypeError, ValueError):
            cst_bad.append(BondedClauseRejectedRow(cst_idx, cst_iid, "CST_INVALID_NUMERIC", "invalid clause_trust_score or score"))
            continue

        if cst_mv < 0.0:
            cst_bad.append(BondedClauseRejectedRow(cst_idx, cst_iid, "CST_NEGATIVE_METRIC", f"clause_trust_score {cst_mv} < 0"))
            continue
        if not (0.0 <= cst_sv <= 1.0):
            cst_bad.append(BondedClauseRejectedRow(cst_idx, cst_iid, "CST_SCORE_OUT_OF_RANGE", f"cst_base_score {cst_sv} out of range"))
            continue

        cst_ws = str(cst_rec.get("window_start", "2026-01-01T00:00:00Z")).strip()
        cst_we = str(cst_rec.get("window_end", "2027-06-01T00:00:00Z")).strip()
        if cst_we <= cst_ws:
            cst_bad.append(BondedClauseRejectedRow(cst_idx, cst_iid, "CST_INVALID_WINDOW", "cst_win_end <= cst_win_start"))
            continue

        cst_std_keys = {
            "clause_id", "item_id", "title", "clause_title", "bonded_zone", "zone",
            "spec_code", "code", "tags", "clause_trust_score", "base_metric",
            "cst_base_score", "base_score", "exposure_pos", "is_new",
            "window_start", "window_end", "extra_meta",
        }
        cst_meta = dict(cst_rec.get("extra_meta", {})) if isinstance(cst_rec.get("extra_meta"), dict) else {}
        for cst_mk, cst_mv2 in cst_rec.items():
            if cst_mk not in cst_std_keys:
                cst_meta[cst_mk] = cst_mv2

        cst_seen_keys.add(cst_iid)
        cst_ok.append(
            BondedClauseCatalogItem(
                clause_id=cst_iid,
                clause_title=cst_ttl,
                bonded_zone=cst_zn,
                clause_code=cst_cd,
                cst_tags=cst_tags,
                clause_trust_score=cst_mv,
                cst_base_score=cst_sv,
                clause_exp_pos=cst_ep,
                clause_is_new=bool(cst_rec.get("is_new", False)),
                cst_win_start=cst_ws,
                cst_win_end=cst_we,
                cst_meta=cst_meta,
            )
        )
    return cst_ok, cst_bad


def cst_serialize_catalog(clause_docs: Sequence[BondedClauseCatalogItem]) -> str:
    cst_ord = sorted(clause_docs, key=lambda x: x.clause_id)
    return json.dumps([it.serialize_cst_item() for it in cst_ord], ensure_ascii=False, sort_keys=True)


def cst_deserialize_catalog(cst_blob: str) -> List[BondedClauseCatalogItem]:
    cst_raw = json.loads(cst_blob)
    cst_out: List[BondedClauseCatalogItem] = []
    for cst_e in cst_raw:
        cst_out.append(
            BondedClauseCatalogItem(
                clause_id=str(cst_e["clause_id"]),
                clause_title=str(cst_e["title"]),
                bonded_zone=str(cst_e["bonded_zone"]),
                clause_code=str(cst_e["spec_code"]),
                cst_tags=tuple(cst_e["tags"]),
                clause_trust_score=float(cst_e["clause_trust_score"]),
                cst_base_score=float(cst_e["cst_base_score"]),
                clause_exp_pos=int(cst_e.get("exposure_pos", 1)),
                clause_is_new=bool(cst_e.get("is_new", False)),
                cst_win_start=str(cst_e["window_start"]),
                cst_win_end=str(cst_e["window_end"]),
                cst_meta=dict(cst_e.get("extra_meta", {})),
            )
        )
    return cst_out
