import re
import unicodedata
from typing import Dict, List, Sequence, Tuple

from customsfaq.dialog_rewriter.contracts import (
    BondedClauseOverlapWarning,
    BondedClauseTermRule,
    BondedClauseTokenSpan,
)

_CST_TOKEN_RE = re.compile(r"[0-9a-zA-Z\u4e00-\u9fff][0-9a-zA-Z\u4e00-\u9fff._/-]*")


def cst_project_nfkc_offsets(clause_query: str) -> Tuple[List[Tuple[int, int]], str, List[str]]:
    cst_spans: List[Tuple[int, int]] = []
    cst_chars: List[str] = []
    cst_pos = 0
    cst_len = len(clause_query)
    while cst_pos < cst_len:
        cst_end = cst_pos + 1
        while cst_end < cst_len and unicodedata.combining(clause_query[cst_end]):
            cst_end += 1
        cst_cluster = clause_query[cst_pos:cst_end]
        cst_nfkc = unicodedata.normalize("NFKC", cst_cluster)
        cst_bare = "".join(ch for ch in cst_nfkc if not unicodedata.combining(ch))
        cst_low = cst_bare.lower()
        for cst_ch in cst_low:
            cst_chars.append(cst_ch)
            cst_spans.append((cst_pos, cst_end))
        cst_pos = cst_end
    return cst_spans, "".join(cst_chars), cst_chars


def cst_detect_rule_overlaps(cst_rules: Sequence[BondedClauseTermRule]) -> List[BondedClauseOverlapWarning]:
    cst_grouped: Dict[str, List[BondedClauseTermRule]] = {}
    for cst_rule in cst_rules:
        _, cst_k, _ = cst_project_nfkc_offsets(cst_rule.cst_alias_src)
        cst_grouped.setdefault(cst_k.strip(), []).append(cst_rule)
    cst_warns: List[BondedClauseOverlapWarning] = []
    for cst_src in sorted(cst_grouped):
        cst_ord = sorted(cst_grouped[cst_src], key=lambda r: (r.cst_eff_start, r.cst_eff_end, r.cst_rule_id))
        for cst_i in range(len(cst_ord)):
            cst_l = cst_ord[cst_i]
            for cst_j in range(cst_i + 1, len(cst_ord)):
                cst_r = cst_ord[cst_j]
                if cst_r.cst_eff_start < cst_l.cst_eff_end and cst_l.cst_eff_start < cst_r.cst_eff_end:
                    if cst_l.cst_canon_dst != cst_r.cst_canon_dst:
                        cst_warns.append(
                            BondedClauseOverlapWarning(
                                cst_alias_src=cst_src,
                                cst_first_rule=cst_l.cst_rule_id,
                                cst_second_rule=cst_r.cst_rule_id,
                                cst_ov_start=max(cst_l.cst_eff_start, cst_r.cst_eff_start),
                                cst_ov_end=min(cst_l.cst_eff_end, cst_r.cst_eff_end),
                            )
                        )
    return cst_warns


def cst_build_equivalence_classes(cst_rules: Sequence[BondedClauseTermRule]) -> Dict[str, Tuple[str, ...]]:
    cst_parent: Dict[str, str] = {}

    def cst_find(cst_node: str) -> str:
        while cst_parent[cst_node] != cst_node:
            cst_parent[cst_node] = cst_parent[cst_parent[cst_node]]
            cst_node = cst_parent[cst_node]
        return cst_node

    def cst_unite(cst_a: str, cst_b: str) -> None:
        cst_parent.setdefault(cst_a, cst_a)
        cst_parent.setdefault(cst_b, cst_b)
        cst_ra, cst_rb = cst_find(cst_a), cst_find(cst_b)
        if cst_ra != cst_rb:
            if cst_ra < cst_rb:
                cst_parent[cst_rb] = cst_ra
            else:
                cst_parent[cst_ra] = cst_rb

    for cst_rule in sorted(cst_rules, key=lambda r: r.cst_rule_id):
        _, cst_sn, _ = cst_project_nfkc_offsets(cst_rule.cst_alias_src)
        _, cst_cn, _ = cst_project_nfkc_offsets(cst_rule.cst_canon_dst)
        cst_sc, cst_cc = cst_sn.strip(), cst_cn.strip()
        if cst_sc and cst_cc:
            cst_unite(cst_sc, cst_cc)
            if cst_rule.cst_equiv_grp:
                cst_unite(cst_rule.cst_equiv_grp.lower(), cst_cc)

    cst_buckets: Dict[str, List[str]] = {}
    for cst_node in sorted(cst_parent):
        cst_buckets.setdefault(cst_find(cst_node), []).append(cst_node)
    cst_classes: Dict[str, Tuple[str, ...]] = {}
    for cst_members in cst_buckets.values():
        cst_sorted_m = tuple(sorted(set(cst_members)))
        cst_classes[cst_sorted_m[0]] = cst_sorted_m
    return cst_classes


def cst_select_best_rules(cst_rules: Sequence[BondedClauseTermRule], cst_at: str) -> Dict[str, BondedClauseTermRule]:
    cst_active: Dict[str, List[BondedClauseTermRule]] = {}
    for cst_rule in cst_rules:
        if cst_rule.cst_eff_start <= cst_at < cst_rule.cst_eff_end:
            _, cst_ns, _ = cst_project_nfkc_offsets(cst_rule.cst_alias_src)
            cst_key = cst_ns.strip()
            if cst_key:
                cst_active.setdefault(cst_key, []).append(cst_rule)
    cst_chosen: Dict[str, BondedClauseTermRule] = {}
    for cst_key, cst_cands in cst_active.items():
        cst_ranked = sorted(cst_cands, key=lambda r: (-r.cst_rule_prio, r.cst_rule_id))
        cst_chosen[cst_key] = cst_ranked[0]
    return cst_chosen


def cst_rewrite_with_spans(
    clause_query: str,
    cst_active_map: Dict[str, BondedClauseTermRule],
) -> Tuple[str, str, List[BondedClauseTokenSpan], List[str]]:
    cst_cspans, cst_norm_txt, _ = cst_project_nfkc_offsets(clause_query)
    cst_tok_spans: List[BondedClauseTokenSpan] = []
    cst_parts: List[str] = []
    cst_exp: List[str] = []
    cst_seen = set()

    for cst_m in _CST_TOKEN_RE.finditer(cst_norm_txt):
        cst_ns, cst_ne = cst_m.start(), cst_m.end()
        if cst_ns >= len(cst_cspans) or cst_ne - 1 >= len(cst_cspans):
            continue
        cst_os = cst_cspans[cst_ns][0]
        cst_oe = cst_cspans[cst_ne - 1][1]
        cst_surf = clause_query[cst_os:cst_oe]
        cst_tn = cst_m.group(0)
        cst_hit_rule = cst_active_map.get(cst_tn)
        if cst_hit_rule is None:
            for cst_sk in sorted(cst_active_map, key=lambda k: (-len(k), k)):
                if cst_sk in cst_tn:
                    cst_hit_rule = cst_active_map[cst_sk]
                    break
        if cst_hit_rule is not None:
            _, cst_cn, _ = cst_project_nfkc_offsets(cst_hit_rule.cst_canon_dst)
            cst_rw = cst_cn.strip()
            cst_rid = cst_hit_rule.cst_rule_id
        else:
            cst_rw = cst_tn
            cst_rid = ""
        cst_tok_spans.append(
            BondedClauseTokenSpan(
                cst_surface=cst_surf,
                cst_normalized=cst_tn,
                cst_orig_start=cst_os,
                cst_orig_end=cst_oe,
                cst_rewritten=cst_rw,
                cst_rule_id=cst_rid,
            )
        )
        cst_parts.append(cst_rw)
        for cst_w in cst_rw.split():
            if cst_w and cst_w not in cst_seen:
                cst_seen.add(cst_w)
                cst_exp.append(cst_w)
        if cst_tn and cst_tn not in cst_seen:
            cst_seen.add(cst_tn)
            cst_exp.append(cst_tn)

    return cst_norm_txt, " ".join(cst_parts), cst_tok_spans, cst_exp


def cst_merge_dialog_context(cst_cur_terms: List[str], cst_history: List[str]) -> Tuple[str, ...]:
    cst_seen = set(cst_cur_terms)
    cst_carried: List[str] = []
    for cst_prev in reversed(cst_history[-3:]):
        _, cst_norm_prev, _ = cst_project_nfkc_offsets(cst_prev)
        for cst_piece in cst_norm_prev.split():
            cst_tok = cst_piece.strip()
            if len(cst_tok) >= 2 and cst_tok not in cst_seen:
                cst_seen.add(cst_tok)
                cst_carried.append(cst_tok)
            if len(cst_carried) >= 4:
                return tuple(cst_carried)
    return tuple(cst_carried)

