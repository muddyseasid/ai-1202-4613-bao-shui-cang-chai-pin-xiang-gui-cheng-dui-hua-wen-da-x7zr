from dataclasses import dataclass, field
from typing import Any, Dict, Tuple


@dataclass(frozen=True)
class BondedClauseTermRule:
    cst_rule_id: str
    cst_alias_src: str
    cst_canon_dst: str
    cst_rule_prio: int
    cst_equiv_grp: str
    cst_eff_start: str
    cst_eff_end: str

    def serialize_cst_rule(self) -> Dict[str, Any]:
        return {
            "rule_id": self.cst_rule_id,
            "source_phrase": self.cst_alias_src,
            "canonical_phrase": self.cst_canon_dst,
            "priority": self.cst_rule_prio,
            "equiv_group": self.cst_equiv_grp,
            "eff_start": self.cst_eff_start,
            "eff_end": self.cst_eff_end,
        }


@dataclass(frozen=True)
class BondedClauseTokenSpan:
    cst_surface: str
    cst_normalized: str
    cst_orig_start: int
    cst_orig_end: int
    cst_rewritten: str
    cst_rule_id: str = ""

    def serialize_cst_span(self) -> Dict[str, Any]:
        return {
            "surface": self.cst_surface,
            "normalized": self.cst_normalized,
            "orig_start": self.cst_orig_start,
            "orig_end": self.cst_orig_end,
            "rewritten": self.cst_rewritten,
            "rule_id": self.cst_rule_id,
        }


@dataclass(frozen=True)
class BondedClauseOverlapWarning:
    cst_alias_src: str
    cst_first_rule: str
    cst_second_rule: str
    cst_ov_start: str
    cst_ov_end: str

    def serialize_cst_overlap(self) -> Dict[str, Any]:
        return {
            "source_phrase": self.cst_alias_src,
            "first_rule_id": self.cst_first_rule,
            "second_rule_id": self.cst_second_rule,
            "overlap_start": self.cst_ov_start,
            "overlap_end": self.cst_ov_end,
        }


@dataclass(frozen=True)
class BondedClauseParsedQuery:
    clause_query: str
    cst_norm_query: str
    cst_rewritten_query: str
    cst_lex_gen: int
    cst_spans: Tuple[BondedClauseTokenSpan, ...] = field(default_factory=tuple)
    cst_terms: Tuple[str, ...] = field(default_factory=tuple)
    cst_equiv_map: Dict[str, Tuple[str, ...]] = field(default_factory=dict)
    cst_overlaps: Tuple[BondedClauseOverlapWarning, ...] = field(default_factory=tuple)
    cst_carryover: Tuple[str, ...] = field(default_factory=tuple)

    def serialize_cst_query(self) -> Dict[str, Any]:
        return {
            "raw_text": self.clause_query,
            "normalized_text": self.cst_norm_query,
            "rewritten_text": self.cst_rewritten_query,
            "lexicon_generation": self.cst_lex_gen,
            "spans": [sp.serialize_cst_span() for sp in self.cst_spans],
            "expanded_terms": list(self.cst_terms),
            "equivalence_classes": {k: list(v) for k, v in self.cst_equiv_map.items()},
            "overlaps": [ow.serialize_cst_overlap() for ow in self.cst_overlaps],
            "context_carryover": list(self.cst_carryover),
        }
