import math
import re
from typing import Dict, List, Sequence, Tuple

from customsfaq.clause_corpus.contracts import BondedClauseCatalogItem
from customsfaq.passage_retriever.contracts import BondedClauseRecallHit, BondedClauseRecallResult

_CST_DOC_TOK_RE = re.compile(r"[0-9a-zA-Z\u4e00-\u9fff]+")


def cst_doc_tokens(clause_doc: BondedClauseCatalogItem) -> List[str]:
    cst_pass = str(clause_doc.cst_meta.get("passage", ""))
    cst_comb = f"{clause_doc.clause_title} {clause_doc.clause_code} {' '.join(clause_doc.cst_tags)} {cst_pass}".lower()
    cst_base = _CST_DOC_TOK_RE.findall(cst_comb)
    cst_pcs = list(cst_base)
    for cst_tk in cst_base:
        if any("\u4e00" <= ch <= "\u9fff" for ch in cst_tk) and len(cst_tk) >= 2:
            for cst_bi in range(len(cst_tk) - 1):
                cst_pcs.append(cst_tk[cst_bi:cst_bi + 2])
    return cst_pcs


def cst_query_subterms(cst_terms: Sequence[str]) -> List[str]:
    cst_out: List[str] = []
    cst_seen = set()
    for cst_tm in cst_terms:
        cst_cl = cst_tm.lower().strip()
        if cst_cl and cst_cl not in cst_seen:
            cst_seen.add(cst_cl)
            cst_out.append(cst_cl)
        if any("\u4e00" <= ch <= "\u9fff" for ch in cst_cl) and len(cst_cl) >= 2:
            for cst_bi in range(len(cst_cl) - 1):
                cst_bg = cst_cl[cst_bi:cst_bi + 2]
                if cst_bg not in cst_seen:
                    cst_seen.add(cst_bg)
                    cst_out.append(cst_bg)
    return cst_out


def cst_bm25_scores(
    clause_docs: Sequence[BondedClauseCatalogItem],
    cst_qterms: Sequence[str],
    cst_bscale: float = 1.0,
) -> Tuple[Dict[str, float], Dict[str, Tuple[str, ...]]]:
    cst_ndocs = len(clause_docs)
    if cst_ndocs == 0:
        return {}, {}
    cst_exp_q = cst_query_subterms(cst_qterms)
    cst_tok_map = {it.clause_id: cst_doc_tokens(it) for it in clause_docs}
    cst_avg = sum(len(t) for t in cst_tok_map.values()) / float(cst_ndocs)
    if cst_avg <= 0.0:
        return {}, {}
    cst_df: Dict[str, int] = {}
    for cst_tlist in cst_tok_map.values():
        for cst_ut in set(cst_tlist):
            cst_df[cst_ut] = cst_df.get(cst_ut, 0) + 1

    cst_scores: Dict[str, float] = {}
    cst_m_map: Dict[str, Tuple[str, ...]] = {}
    for clause_doc in clause_docs:
        cst_dtoks = cst_tok_map[clause_doc.clause_id]
        cst_dlen = len(cst_dtoks)
        cst_tf: Dict[str, int] = {}
        for cst_t in cst_dtoks:
            cst_tf[cst_t] = cst_tf.get(cst_t, 0) + 1
        cst_tot = 0.0
        cst_matched: List[str] = []
        cst_blob = f"{clause_doc.clause_title} {clause_doc.clause_code} {' '.join(clause_doc.cst_tags)} {clause_doc.cst_meta.get('passage', '')}".lower()
        for cst_qt in cst_exp_q:
            cst_fr = cst_tf.get(cst_qt, 0)
            if cst_fr == 0 and cst_qt in cst_blob:
                cst_fr = 1
            if cst_fr > 0:
                cst_matched.append(cst_qt)
                cst_dfv = cst_df.get(cst_qt, 1)
                cst_idf = math.log(1.0 + (cst_ndocs - cst_dfv + 0.5) / (cst_dfv + 0.5))
                cst_den = cst_fr + 1.5 * (0.25 + 0.75 * (cst_dlen / cst_avg))
                cst_tot += cst_idf * (cst_fr * 2.5) / cst_den
        if cst_tot > 0.0:
            cst_scores[clause_doc.clause_id] = cst_tot * cst_bscale
            cst_m_map[clause_doc.clause_id] = tuple(sorted(set(cst_matched)))
    return cst_scores, cst_m_map


def cst_secondary_channel_score(
    clause_doc: BondedClauseCatalogItem,
    cst_qterms: Sequence[str],
    cst_tzone: str,
    cst_sscale: float = 1.0,
) -> Tuple[float, str]:
    cst_pass = str(clause_doc.cst_meta.get("passage", "")).lower()
    cst_cnt = sum(1 for t in cst_qterms if t and t in cst_pass)
    cst_cov = cst_cnt / float(max(1, len(cst_qterms)))
    cst_zb = 0.25 if (cst_tzone and clause_doc.bonded_zone == cst_tzone) else 0.0
    return (cst_cov + cst_zb) * cst_sscale, "cst_passage_grounding"


def cst_ips_weight(cst_exp_pos: int) -> float:
    cst_p = max(1, int(cst_exp_pos))
    cst_prop = 1.0 / math.log2(cst_p + 1.0)
    return min(2.0, 1.0 / cst_prop)


def _cst_dual_pass(
    cst_vis_items: Sequence[BondedClauseCatalogItem],
    cst_qterms: Sequence[str],
    cst_tzone: str,
    cst_bscale: float,
    cst_sscale: float,
    cst_tier: int,
) -> List[BondedClauseRecallHit]:
    cst_pool = [it for it in cst_vis_items if not cst_tzone or it.bonded_zone == cst_tzone]
    if not cst_pool:
        return []
    cst_bmap, cst_mmap = cst_bm25_scores(cst_pool, cst_qterms, cst_bscale=cst_bscale)
    if not cst_bmap:
        return []
    cst_smap: Dict[str, float] = {}
    cst_nmap: Dict[str, str] = {}
    for clause_doc in cst_pool:
        if clause_doc.clause_id in cst_bmap:
            cst_sv, cst_nt = cst_secondary_channel_score(clause_doc, cst_qterms, cst_tzone, cst_sscale=cst_sscale)
            cst_smap[clause_doc.clause_id] = cst_sv
            cst_nmap[clause_doc.clause_id] = cst_nt

    cst_bord = sorted(cst_bmap, key=lambda iid: (-cst_bmap[iid], iid))
    cst_sord = sorted(cst_smap, key=lambda iid: (-cst_smap[iid], iid))
    cst_brk = {iid: idx + 1 for idx, iid in enumerate(cst_bord)}
    cst_srk = {iid: idx + 1 for idx, iid in enumerate(cst_sord)}
    cst_imap = {it.clause_id: it for it in cst_pool}

    cst_out: List[BondedClauseRecallHit] = []
    for cst_iid in cst_bord:
        cst_ra = cst_brk[cst_iid]
        cst_rb = cst_srk.get(cst_iid, len(cst_sord) + 1)
        cst_rrf = (1.0 / (60.0 + cst_ra)) + (1.0 / (60.0 + cst_rb))
        cst_iw = cst_ips_weight(cst_imap[cst_iid].clause_exp_pos)
        cst_out.append(
            BondedClauseRecallHit(
                clause_id=cst_iid,
                cst_bm25=cst_bmap[cst_iid],
                cst_sec_raw=cst_smap.get(cst_iid, 0.0),
                cst_rrf=cst_rrf * (0.85 + 0.15 * cst_iw),
                cst_ips=cst_iw,
                cst_matched=cst_mmap.get(cst_iid, ()),
                cst_ch_note=cst_nmap.get(cst_iid, "cst_rrf"),
                cst_tier=cst_tier,
            )
        )
    cst_out.sort(key=lambda h: (-h.cst_rrf, h.clause_id))
    return cst_out


def cst_execute_recall(
    cst_vis_items: Sequence[BondedClauseCatalogItem],
    cst_qterms: Sequence[str],
    cst_tzone: str = "",
    cst_all_masked: bool = False,
    cst_mreason: str = "",
    cst_bscale: float = 1.0,
    cst_sscale: float = 1.0,
) -> BondedClauseRecallResult:
    if cst_all_masked:
        return BondedClauseRecallResult(
            cst_status=cst_mreason or "CST_ALL_MASKED",
            cst_tier_used=0,
            cst_trace=("cst:all_candidates_masked",),
            cst_hits=(),
        )
    if not cst_vis_items:
        return BondedClauseRecallResult(
            cst_status="CST_CORPUS_EMPTY",
            cst_tier_used=0,
            cst_trace=("cst:visible_corpus_empty",),
            cst_hits=(),
        )
    cst_trc: List[str] = ["cst:tier0_strict_visible_recall"]
    cst_rhits = _cst_dual_pass(cst_vis_items, cst_qterms, cst_tzone, cst_bscale, cst_sscale, cst_tier=0)

    if not cst_rhits and cst_tzone:
        cst_rhits = _cst_dual_pass(cst_vis_items, cst_qterms, "", cst_bscale, cst_sscale, cst_tier=0)

    if not cst_rhits:
        cst_trc.append("cst:zero_relevant_hits")
        return BondedClauseRecallResult(
            cst_status="CST_ZERO_RELEVANT_HITS",
            cst_tier_used=0,
            cst_trace=tuple(cst_trc),
            cst_hits=(),
        )
    cst_tu = cst_rhits[0].cst_tier
    cst_code = "CST_RELAXED_OK" if cst_tu > 0 else "CST_OK"
    return BondedClauseRecallResult(
        cst_status=cst_code,
        cst_tier_used=cst_tu,
        cst_trace=tuple(cst_trc),
        cst_hits=tuple(cst_rhits),
    )
