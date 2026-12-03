from typing import Sequence

from customsfaq.dialog_rewriter.contracts import BondedClauseParsedQuery
from customsfaq.clause_corpus.contracts import BondedClauseCatalogItem
from customsfaq.clearance_acl.contracts import BondedClauseVisibilitySnapshot
from customsfaq.passage_retriever.contracts import BondedClauseRecallResult
from customsfaq.passage_retriever.chunk_index import cst_execute_recall


class BondedClauseRecallService:
    def retrieve_cst_candidates(
        self,
        cst_parsed: BondedClauseParsedQuery,
        clause_docs: Sequence[BondedClauseCatalogItem],
        cst_vis: BondedClauseVisibilitySnapshot,
        cst_tzone: str = "",
        cst_bscale: float = 1.0,
        cst_sscale: float = 1.0,
    ) -> BondedClauseRecallResult:
        cst_vset = set(cst_vis.cst_visible_ids)
        cst_vitems = [it for it in clause_docs if it.clause_id in cst_vset]
        return cst_execute_recall(
            cst_vis_items=cst_vitems,
            cst_qterms=cst_parsed.cst_terms,
            cst_tzone=cst_tzone,
            cst_all_masked=cst_vis.cst_all_masked,
            cst_mreason=cst_vis.cst_mask_reason,
            cst_bscale=cst_bscale,
            cst_sscale=cst_sscale,
        )
