import sqlite3
from typing import Any, Dict, List, Optional, Sequence

from customsfaq.dialog_rewriter.contracts import BondedClauseParsedQuery, BondedClauseTermRule
from customsfaq.dialog_rewriter.turn_resolver import (
    cst_build_equivalence_classes,
    cst_detect_rule_overlaps,
    cst_merge_dialog_context,
    cst_rewrite_with_spans,
    cst_select_best_rules,
)


class BondedClauseLexiconService:
    def __init__(self, cst_conn: sqlite3.Connection) -> None:
        self._cst_conn = cst_conn

    def current_cst_lex_gen(self) -> int:
        cst_row = self._cst_conn.execute(
            "SELECT cst_generation FROM cst_edition_ledger WHERE cst_domain_slot = ?",
            ("lexicon",),
        ).fetchone()
        return int(cst_row[0]) if cst_row else 1

    def list_cst_rules(self) -> List[BondedClauseTermRule]:
        cst_rows = self._cst_conn.execute(
            "SELECT cst_rule_id, cst_alias_src, cst_canon_dst, cst_rule_prio, cst_equiv_grp, cst_eff_start, cst_eff_end "
            "FROM cst_lexicon_rules ORDER BY cst_rule_prio DESC, cst_rule_id ASC"
        ).fetchall()
        return [
            BondedClauseTermRule(
                cst_rule_id=r[0],
                cst_alias_src=r[1],
                cst_canon_dst=r[2],
                cst_rule_prio=int(r[3]),
                cst_equiv_grp=r[4],
                cst_eff_start=r[5],
                cst_eff_end=r[6],
            )
            for r in cst_rows
        ]

    def upsert_cst_rule(self, cst_payload: Dict[str, Any], cst_at: str) -> Dict[str, Any]:
        cst_rid = str(cst_payload.get("rule_id", "")).strip()
        cst_src = str(cst_payload.get("source", cst_payload.get("source_phrase", ""))).strip()
        cst_dst = str(cst_payload.get("canonical", cst_payload.get("canonical_phrase", ""))).strip()
        if not cst_rid or not cst_src or not cst_dst:
            raise ValueError("CST_INVALID_LEXICON_RULE")
        cst_prio = int(cst_payload.get("priority", 10))
        cst_grp = str(cst_payload.get("equiv_group", "")).strip()
        cst_es = str(cst_payload.get("eff_start", "2026-01-01T00:00:00Z")).strip()
        cst_ee = str(cst_payload.get("eff_end", "2027-01-01T00:00:00Z")).strip()
        if cst_ee <= cst_es:
            raise ValueError("CST_INVALID_EFFECTIVE_WINDOW")
        with self._cst_conn:
            self._cst_conn.execute(
                "INSERT INTO cst_lexicon_rules "
                "(cst_rule_id, cst_alias_src, cst_canon_dst, cst_rule_prio, cst_equiv_grp, cst_eff_start, cst_eff_end) "
                "VALUES (?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(cst_rule_id) DO UPDATE SET "
                "cst_alias_src=excluded.cst_alias_src, cst_canon_dst=excluded.cst_canon_dst, "
                "cst_rule_prio=excluded.cst_rule_prio, cst_equiv_grp=excluded.cst_equiv_grp, "
                "cst_eff_start=excluded.cst_eff_start, cst_eff_end=excluded.cst_eff_end",
                (cst_rid, cst_src, cst_dst, cst_prio, cst_grp, cst_es, cst_ee),
            )
            self._cst_conn.execute(
                "UPDATE cst_edition_ledger SET cst_generation = cst_generation + 1, cst_updated_at = ? WHERE cst_domain_slot = ?",
                (cst_at, "lexicon"),
            )
        cst_gen = self.current_cst_lex_gen()
        cst_ovs = cst_detect_rule_overlaps(self.list_cst_rules())
        return {
            "rule_id": cst_rid,
            "lexicon_generation": cst_gen,
            "overlap_count": len(cst_ovs),
            "overlaps": [o.serialize_cst_overlap() for o in cst_ovs],
        }

    def parse_cst_request(
        self,
        clause_query: str,
        cst_at: str,
        cst_history: Optional[Sequence[str]] = None,
    ) -> BondedClauseParsedQuery:
        cst_rules = self.list_cst_rules()
        cst_amap = cst_select_best_rules(cst_rules, cst_at)
        cst_ntxt, cst_rtxt, cst_sp, cst_exp = cst_rewrite_with_spans(clause_query, cst_amap)
        cst_carry = cst_merge_dialog_context(cst_exp, list(cst_history or ()))
        for cst_ct in cst_carry:
            if cst_ct not in cst_exp:
                cst_exp.append(cst_ct)
        cst_eq = cst_build_equivalence_classes(cst_rules)
        cst_ovs = cst_detect_rule_overlaps(cst_rules)
        return BondedClauseParsedQuery(
            clause_query=clause_query,
            cst_norm_query=cst_ntxt,
            cst_rewritten_query=cst_rtxt,
            cst_lex_gen=self.current_cst_lex_gen(),
            cst_spans=tuple(cst_sp),
            cst_terms=tuple(cst_exp),
            cst_equiv_map=cst_eq,
            cst_overlaps=tuple(cst_ovs),
            cst_carryover=cst_carry,
        )
