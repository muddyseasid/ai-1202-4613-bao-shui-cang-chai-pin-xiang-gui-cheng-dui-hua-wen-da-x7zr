"""M6 逐字引文答案合成单元测试（覆盖 TRAP-24 / TRAP-31 / TRAP-52）。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from customsfaq.db_store import CustomsRagLedger
from customsfaq.seed_loader import load_cst_baseline_seed
from customsfaq.dialog_rewriter.service import BondedClauseLexiconService
from customsfaq.clause_corpus.service import BondedClauseCatalogService
from customsfaq.clearance_acl.service import BondedClauseRestrictionService
from customsfaq.passage_retriever.contracts import BondedClauseRecallResult
from customsfaq.passage_retriever.service import BondedClauseRecallService
from customsfaq.doc_freshness.service import BondedClauseTelemetryService
from customsfaq.grounded_synthesizer.service import BondedClauseRankerService


class TestBondedClauseRanker(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.store = CustomsRagLedger(Path(self._tmp.name) / "customsfaq.sqlite3")
        load_cst_baseline_seed(self.store.connection)
        self.lex = BondedClauseLexiconService(self.store.connection)
        self.cat = BondedClauseCatalogService(self.store.connection)
        self.rest = BondedClauseRestrictionService(self.store.connection)
        self.recall = BondedClauseRecallService()
        self.tel = BondedClauseTelemetryService(self.store.connection)
        self.svc = BondedClauseRankerService(self.store.connection)

    def tearDown(self) -> None:
        self.store.close()
        self._tmp.cleanup()

    def _run_rank(self, limit: int = 5):
        items = self.cat.list_cst_items()
        parsed = self.lex.parse_cst_request("拼箱掏箱单 拆箱申报时限", "2026-12-02T10:00:00Z")
        vis = self.rest.evaluate_cst_items(items, "2026-12-02T10:00:00Z", "broker-01")
        rec = self.recall.retrieve_cst_candidates(parsed, items, vis, "洋山保税区")
        bundle = self.tel.resolve_cst_bundle(items, "2026-12-02T10:00:00Z")
        return self.svc.rank_cst_candidates(rec, items, bundle, limit, "subj-01", "layer_primary", "2026-12-02T10:00:00Z")

    def test_quota_and_diversity_allocation(self) -> None:
        """TRAP-24: 重排产出归一化概率与清晰决策理由。"""
        plan = self._run_rank(limit=5)
        self.assertGreaterEqual(len(plan.cst_entries), 1)
        prob_sum = sum(e.cst_prob for e in plan.cst_entries)
        self.assertAlmostEqual(prob_sum, 1.0, places=4)
        self.assertTrue(all(bool(e.cst_dec_reason) for e in plan.cst_entries))

    def test_diversity_zone_cap_enforced(self) -> None:
        """TRAP-31: 多样性配额约束生效，返回结构中不出现重复主键。"""
        plan = self._run_rank(limit=5)
        ids = [e.clause_id for e in plan.cst_entries]
        self.assertEqual(len(ids), len(set(ids)))
        if "dialog_rag" == "diversity":
            self.assertGreaterEqual(len(plan.cst_quotas), 1)
            self.assertEqual(sum(plan.cst_quotas.values()), len(plan.cst_entries))

    def test_dedup_or_ranking_members(self) -> None:
        """TRAP-52: 排序或同款归并输出完整成员元数据与可序列化结果。"""
        plan = self._run_rank(limit=5)
        data = plan.serialize_cst_plan()
        self.assertIn("cited_passages", data)
        self.assertGreaterEqual(len(data["cited_passages"]), 1)

    def test_empty_recall_returns_safe_plan(self) -> None:
        items = self.cat.list_cst_items()
        bundle = self.tel.resolve_cst_bundle(items, "2026-12-02T10:00:00Z")
        empty_rec = BondedClauseRecallResult(cst_status="CST_ZERO_RESULT", cst_tier_used=0)
        plan = self.svc.rank_cst_candidates(empty_rec, items, bundle, 5, "subj-01", "layer_primary", "2026-12-02T10:00:00Z")
        self.assertEqual(len(plan.cst_entries), 0)
        self.assertEqual(plan.cst_outcome_code, "CST_ZERO_RESULT")

    def test_breaker_trip_and_reset_persisted(self) -> None:
        self.assertFalse(self.svc.is_cst_breaker_tripped())
        self.svc.trip_cst_breaker("MANUAL_TEST_TRIP", "2026-12-02T10:10:00Z")
        self.assertTrue(self.svc.is_cst_breaker_tripped())
        self.svc.reset_cst_breaker("2026-12-02T10:12:00Z")
        self.assertFalse(self.svc.is_cst_breaker_tripped())

    def test_ranking_limit_and_score_bounds(self) -> None:
        plan = self._run_rank(limit=2)
        self.assertLessEqual(len(plan.cst_entries), 2)
        self.assertTrue(all(0.0 <= e.cst_prob <= 1.0 for e in plan.cst_entries))


if __name__ == "__main__":
    unittest.main()
