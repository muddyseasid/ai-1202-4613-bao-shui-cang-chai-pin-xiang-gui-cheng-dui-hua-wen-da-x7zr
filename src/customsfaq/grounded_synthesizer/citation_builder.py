import hashlib
import math
from typing import Dict, List, Sequence, Tuple

from customsfaq.clause_corpus.contracts import BondedClauseCatalogItem
from customsfaq.passage_retriever.contracts import BondedClauseRecallHit
from customsfaq.doc_freshness.contracts import BondedClauseResolvedSignal
from customsfaq.grounded_synthesizer.contracts import BondedClauseRankedEntry


def cst_stable_softmax(cst_logits: Sequence[float], cst_temp: float = 1.0) -> List[float]:
    if not cst_logits:
        return []
    cst_t = max(1e-6, float(cst_temp))
    cst_sc = [float(x) / cst_t for x in cst_logits]
    cst_pk = max(cst_sc)
    cst_ex = [math.exp(x - cst_pk) for x in cst_sc]
    cst_dn = sum(cst_ex)
    if cst_dn <= 0.0:
        return [1.0 / len(cst_logits) for _ in cst_logits]
    return [v / cst_dn for v in cst_ex]


def cst_extract_verbatim_quote(cst_pass: str, cst_qterms: Sequence[str]) -> Tuple[str, int, int]:
    if not cst_pass:
        return "", -1, -1
    cst_lp = cst_pass.lower()
    cst_bp = -1
    for cst_t in cst_qterms:
        if cst_t and cst_t.lower() in cst_lp:
            cst_bp = cst_lp.find(cst_t.lower())
            break
    if cst_bp < 0:
        cst_ep = min(len(cst_pass), 48)
        return cst_pass[0:cst_ep], 0, cst_ep
    cst_sp = max(0, cst_bp - 10)
    cst_ep = min(len(cst_pass), cst_bp + 42)
    return cst_pass[cst_sp:cst_ep], cst_sp, cst_ep


def cst_select_entries(
    cst_hits: Sequence[BondedClauseRecallHit],
    cst_imap: Dict[str, BondedClauseCatalogItem],
    cst_smap: Dict[str, BondedClauseResolvedSignal],
    cst_limit: int,
) -> Tuple[List[BondedClauseRankedEntry], str]:
    cst_lgs = [(h.cst_rrf * 30.0) + cst_imap[h.clause_id].cst_base_score for h in cst_hits]
    cst_prs = cst_stable_softmax(cst_lgs, cst_temp=1.0)
    cst_res: List[BondedClauseRankedEntry] = []
    cst_ans: List[str] = []
    for cst_idx, cst_hit in enumerate(cst_hits[:cst_limit]):
        clause_doc = cst_imap[cst_hit.clause_id]
        cst_sig = cst_smap[cst_hit.clause_id]
        cst_pass = str(clause_doc.cst_meta.get("passage", clause_doc.clause_title))
        cst_qt, cst_qs, cst_qe = cst_extract_verbatim_quote(cst_pass, cst_hit.cst_matched)
        if cst_qt and cst_pass[cst_qs:cst_qe] == cst_qt:
            cst_ans.append(f"[{clause_doc.clause_id}] {cst_qt}")
        cst_res.append(
            BondedClauseRankedEntry(
                clause_id=clause_doc.clause_id,
                clause_title=clause_doc.clause_title,
                bonded_zone=clause_doc.bonded_zone,
                cst_score=cst_lgs[cst_idx],
                cst_prob=cst_prs[cst_idx],
                cst_sig_val=cst_sig.cst_canon_val,
                cst_sig_src=cst_sig.cst_src_kind,
                cst_fb_reason=cst_sig.cst_fb_reason,
                cst_dec_reason="CST_GROUNDED_CITATION",
                cst_quote=cst_qt,
                cst_qstart=cst_qs,
                cst_qend=cst_qe,
            )
        )
    return cst_res, " ; ".join(cst_ans)

