"""M7 会话引文台账与失效单元测试（覆盖 TRAP-26 / TRAP-35 / TRAP-53）。"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from customsfaq.db_store import CustomsRagLedger
from customsfaq.seed_loader import load_cst_baseline_seed
from customsfaq.dialog_rewriter.service import BondedClauseLexiconService
from customsfaq.clause_corpus.service import BondedClauseCatalogService
from customsfaq.clearance_acl.service import BondedClauseRestrictionService
from customsfaq.passage_retriever.service import BondedClauseRecallService
from customsfaq.doc_freshness.service import BondedClauseTelemetryService
from customsfaq.grounded_synthesizer.service import BondedClauseRankerService
from customsfaq.session_ledger.service import BondedClauseAuditService, BondedClauseStaleReceiptError


class TestBondedClauseAudit(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "customsfaq.sqlite3"
        self.store = CustomsRagLedger(self.db_path)
        load_cst_baseline_seed(self.store.connection)
        self.lex = BondedClauseLexiconService(self.store.connection)
        self.cat = BondedClauseCatalogService(self.store.connection)
        self.rest = BondedClauseRestrictionService(self.store.connection)
        self.recall = BondedClauseRecallService()
        self.tel = BondedClauseTelemetryService(self.store.connection)
        self.ranker = BondedClauseRankerService(self.store.connection)
        self.svc = BondedClauseAuditService(self.store.connection)

    def tearDown(self) -> None:
        self.store.close()
        self._tmp.cleanup()

    def _issue_sample(self, export_path: Path | None = None):
        items = self.cat.list_cst_items()
        parsed = self.lex.parse_cst_request("拼箱掏箱单 拆箱申报时限", "2026-12-02T10:00:00Z")
        vis = self.rest.evaluate_cst_items(items, "2026-12-02T10:00:00Z", "broker-01")
        rec = self.recall.retrieve_cst_candidates(parsed, items, vis, "洋山保税区")
        bundle = self.tel.resolve_cst_bundle(items, "2026-12-02T10:00:00Z")
        plan = self.ranker.rank_cst_candidates(rec, items, bundle, 5, "subj-audit", "layer_a", "2026-12-02T10:00:00Z")
        return self.svc.issue_cst_receipt(
            parsed, vis, plan, self.cat.current_cst_cat_gen(), bundle.cst_tel_gen, "2026-12-02T10:00:00Z", export_path
        )

    def test_atomic_receipt_export_and_reload(self) -> None:
        """TRAP-26: 原子 JSON 导出回执且重建数据库连接后可完整回读。"""
        out_file = Path(self._tmp.name) / "receipt_export.json"
        slip = self._issue_sample(export_path=out_file)
        self.assertTrue(out_file.is_file())
        exported = json.loads(out_file.read_text(encoding="utf-8"))
        self.assertEqual(exported["receipt_id"], slip.cst_receipt_id)
        reopened = CustomsRagLedger(self.db_path)
        try:
            reloaded = BondedClauseAuditService(reopened.connection).load_cst_receipt(slip.cst_receipt_id)
            self.assertIsNotNone(reloaded)
            self.assertEqual(reloaded.cst_edition_digest, slip.cst_edition_digest)
        finally:
            reopened.close()

    def test_stale_receipt_rejected_after_mutation(self) -> None:
        """TRAP-35: 上游词典变更推进世代后，沿用旧回执提交反馈立即触发陈旧异常。"""
        slip = self._issue_sample()
        self.lex.upsert_cst_rule(
            {
                "rule_id": "L-MUT-01",
                "source": "变更验证词",
                "canonical": "新版标准词",
                "priority": 12,
                "equiv_group": "grp-mut",
                "eff_start": "2026-01-01T00:00:00Z",
                "eff_end": "2027-01-01T00:00:00Z",
            },
            "2026-12-02T10:30:00Z",
        )
        chk = self.svc.verify_cst_receipt(slip.cst_receipt_id)
        self.assertFalse(chk.cst_valid)
        self.assertIn("lexicon", chk.cst_mismatched)
        with self.assertRaises(BondedClauseStaleReceiptError):
            self.svc.submit_cst_feedback(slip.cst_receipt_id, "stale-note", "2026-12-02T10:35:00Z")

    def test_edition_vector_propagation(self) -> None:
        """TRAP-53: 限制项更新推进 restriction 世代并反映在四维版本向量中。"""
        ed0 = self.svc.read_cst_editions()
        self.rest.set_cst_restriction(
            {
                "item_id": "CST-1301",
                "reason": "CST_PROP_TEST",
                "win_start": "2026-05-01T00:00:00Z",
                "win_end": "2026-12-31T00:00:00Z",
                "suspended": True,
            },
            "2026-12-02T10:20:00Z",
        )
        ed1 = self.svc.read_cst_editions()
        self.assertEqual(ed1.cst_res_g, ed0.cst_res_g + 1)

    def test_feedback_accepted_on_live_receipt(self) -> None:
        slip = self._issue_sample()
        res = self.svc.submit_cst_feedback(slip.cst_receipt_id, "confirm_ok", "2026-12-02T10:05:00Z")
        self.assertTrue(res["accepted"])
        self.assertEqual(res["feedback_count"], 1)

    def test_missing_receipt_returns_not_found(self) -> None:
        chk = self.svc.verify_cst_receipt("SES-MISSING-000")
        self.assertFalse(chk.cst_valid)
        self.assertEqual(chk.cst_block_reason, "CST_RECEIPT_NOT_FOUND")

    def test_receipt_digest_deterministic(self) -> None:
        s1 = self._issue_sample()
        s2 = self._issue_sample()
        self.assertEqual(s1.cst_edition_digest, s2.cst_edition_digest)
        self.assertEqual(s1.cst_receipt_id, s2.cst_receipt_id)


if __name__ == "__main__":
    unittest.main()
