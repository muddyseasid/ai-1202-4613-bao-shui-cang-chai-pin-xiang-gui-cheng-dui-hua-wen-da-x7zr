from typing import Dict, List, Optional, Sequence, Tuple

from customsfaq.clause_corpus.contracts import BondedClauseCatalogItem
from customsfaq.clearance_acl.contracts import (
    BondedClauseAccessGrant,
    BondedClauseGateDecision,
    BondedClauseRestrictionRule,
)


def cst_in_half_open(cst_at: str, cst_start: str, cst_end: str) -> bool:
    return cst_start <= cst_at < cst_end


def cst_verify_user_acl(
    clause_doc: BondedClauseCatalogItem,
    cst_grant: Optional[BondedClauseAccessGrant],
    cst_at: str,
) -> Optional[str]:
    if cst_grant is None:
        return "CST_GRANT_NOT_FOUND"
    if cst_grant.cst_revoked:
        return "CST_GRANT_REVOKED"
    if not cst_in_half_open(cst_at, cst_grant.cst_win_start, cst_grant.cst_win_end):
        return "CST_GRANT_EXPIRED"
    cst_doc_ten = str(clause_doc.cst_meta.get("tenant", ""))
    cst_doc_roles = list(clause_doc.cst_meta.get("roles", []))
    if cst_doc_ten and cst_grant.cst_tenant != cst_doc_ten:
        return "CST_TENANT_FORBIDDEN"
    if cst_doc_roles and cst_grant.cst_role not in cst_doc_roles:
        return "CST_ROLE_FORBIDDEN"
    return None


def cst_evaluate_visibility(
    clause_docs: Sequence[BondedClauseCatalogItem],
    cst_rules: Sequence[BondedClauseRestrictionRule],
    cst_at: str,
    cst_grant: Optional[BondedClauseAccessGrant] = None,
) -> Tuple[List[str], List[BondedClauseGateDecision], bool, str]:
    cst_by_id: Dict[str, List[BondedClauseRestrictionRule]] = {}
    for cst_rule in cst_rules:
        cst_by_id.setdefault(cst_rule.clause_id, []).append(cst_rule)

    cst_vis: List[str] = []
    cst_blk: List[BondedClauseGateDecision] = []

    for clause_doc in sorted(clause_docs, key=lambda x: x.clause_id):
        cst_irules = sorted(cst_by_id.get(clause_doc.clause_id, []), key=lambda r: (r.cst_win_start, r.cst_block_reason))
        cst_hit_reason: Optional[str] = None
        for cst_rule in cst_irules:
            if cst_rule.cst_is_blocked and cst_in_half_open(cst_at, cst_rule.cst_win_start, cst_rule.cst_win_end):
                cst_hit_reason = cst_rule.cst_block_reason
                break
        if cst_hit_reason is not None:
            cst_blk.append(BondedClauseGateDecision(clause_doc.clause_id, False, cst_hit_reason))
            continue

        if not cst_in_half_open(cst_at, clause_doc.cst_win_start, clause_doc.cst_win_end):
            cst_blk.append(BondedClauseGateDecision(clause_doc.clause_id, False, "CST_OUTSIDE_EFFECTIVE_WINDOW"))
            continue

        cst_acl_err = cst_verify_user_acl(clause_doc, cst_grant, cst_at)
        if cst_acl_err is not None:
            cst_blk.append(BondedClauseGateDecision(clause_doc.clause_id, False, cst_acl_err))
            continue

        cst_vis.append(clause_doc.clause_id)

    if not clause_docs:
        return [], cst_blk, False, "CST_CORPUS_EMPTY"
    if not cst_vis:
        cst_top = cst_blk[0].cst_block_reason if cst_blk else "CST_ALL_MASKED"
        return [], cst_blk, True, cst_top
    return cst_vis, cst_blk, False, ""
