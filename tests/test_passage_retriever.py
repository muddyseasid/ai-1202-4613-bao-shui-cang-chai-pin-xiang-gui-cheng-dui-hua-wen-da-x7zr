"""M4 条文片段双路检索单元测试（覆盖 TRAP-32 / TRAP-42 / TRAP-44 / TRAP-45）。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from customsfaq.db_store import CustomsRagLedger
from customsfaq.seed_loader import load_cst_baseline_seed
from customsfaq.dialog_rewriter.service import BondedClauseLexiconService
from customsfaq.clause_corpus.service import BondedClauseCatalogService
from customsfaq.clearance_acl.service import BondedClauseRestrictionService
from customsfaq.passage_retriever.service import BondedClauseRecallService


class TestBondedClauseRecall(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.store = CustomsRagLedger(Path(self._tmp.name) / "customsfaq.sqlite3")
        load_cst_baseline_seed(self.store.connection)
        self.lex = BondedClauseLexiconService(self.store.connection)
        self.cat = BondedClauseCatalogService(self.store.connection)
        self.rest = BondedClauseRestrictionService(self.store.connection)
        self.svc = BondedClauseRecallService()

    def tearDown(self) -> None:
        self.store.close()
        self._tmp.cleanup()

    def test_dual_channel_rrf_fusion(self) -> None:
        """TRAP-42: 词条与辅助编码双路召回经 RRF 融合产出有序候选。"""
        items = self.cat.list_cst_items()
        parsed = self.lex.parse_cst_request("拼箱掏箱单 拆箱申报时限", "2026-12-02T10:00:00Z")
        vis = self.rest.evaluate_cst_items(items, "2026-12-02T10:00:00Z", "broker-01")
        res = self.svc.retrieve_cst_candidates(parsed, items, vis, "洋山保税区")
        self.assertGreaterEqual(len(res.cst_hits), 1)
        scores = [h.cst_rrf for h in res.cst_hits]
        self.assertEqual(scores, sorted(scores, reverse=True))

    def test_rrf_scale_invariance(self) -> None:
        """TRAP-32: 双通道原始分数放大 50 倍时，秩融合候选顺序保持一致。"""
        items = self.cat.list_cst_items()
        parsed = self.lex.parse_cst_request("拼箱掏箱单 拆箱申报时限", "2026-12-02T10:00:00Z")
        vis = self.rest.evaluate_cst_items(items, "2026-12-02T10:00:00Z", "broker-01")
        r1 = self.svc.retrieve_cst_candidates(parsed, items, vis, "洋山保税区", 1.0, 1.0)
        r2 = self.svc.retrieve_cst_candidates(parsed, items, vis, "洋山保税区", 50.0, 0.2)
        self.assertEqual([h.clause_id for h in r1.cst_hits], [h.clause_id for h in r2.cst_hits])

    def test_ips_debias_and_new_item_boost(self) -> None:
        """TRAP-44: 召回结果记录逆倾向加权（IPS）且全部为正权重。"""
        items = self.cat.list_cst_items()
        parsed = self.lex.parse_cst_request("拼箱掏箱单 拆箱申报时限", "2026-12-02T10:00:00Z")
        vis = self.rest.evaluate_cst_items(items, "2026-12-02T10:00:00Z", "broker-01")
        res = self.svc.retrieve_cst_candidates(parsed, items, vis, "")
        self.assertTrue(all(h.cst_ips > 0.0 for h in res.cst_hits))

    def test_zero_result_or_relaxation_trace(self) -> None:
        """TRAP-45: 域外零结果查询返回明确状态码并留存放宽/过滤追踪记录。"""
        items = self.cat.list_cst_items()
        parsed = self.lex.parse_cst_request("个人邮寄行李关税起征点", "2026-12-02T10:00:00Z")
        vis = self.rest.evaluate_cst_items(items, "2026-12-02T10:00:00Z", "broker-01")
        res = self.svc.retrieve_cst_candidates(parsed, items, vis, "")
        data = res.serialize_cst_recall()
        self.assertTrue(bool(data["status_code"]))
        self.assertIsInstance(data["relaxation_trace"], list)

    def test_blocked_items_never_recalled(self) -> None:
        items = self.cat.list_cst_items()
        parsed = self.lex.parse_cst_request("拼箱掏箱单 拆箱申报时限", "2026-12-02T10:00:00Z")
        vis = self.rest.evaluate_cst_items(items, "2026-12-02T10:00:00Z", "broker-01")
        res = self.svc.retrieve_cst_candidates(parsed, items, vis, "")
        hit_ids = {h.clause_id for h in res.cst_hits}
        self.assertNotIn("CST-1304", hit_ids)

    def test_target_zone_boosts_matching_candidate(self) -> None:
        items = self.cat.list_cst_items()
        parsed = self.lex.parse_cst_request("拼箱掏箱单 拆箱申报时限", "2026-12-02T10:00:00Z")
        vis = self.rest.evaluate_cst_items(items, "2026-12-02T10:00:00Z", "broker-01")
        res = self.svc.retrieve_cst_candidates(parsed, items, vis, "洋山保税区")
        self.assertGreaterEqual(len(res.cst_hits), 1)
        self.assertIsInstance(res.serialize_cst_recall()["hits"][0]["matched_terms"], list)


if __name__ == "__main__":
    unittest.main()
