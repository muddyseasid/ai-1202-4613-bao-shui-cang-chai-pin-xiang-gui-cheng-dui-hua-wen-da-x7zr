"""M3 租户密级与授权有效期单元测试（覆盖 TRAP-19 / TRAP-43）。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from customsfaq.db_store import CustomsRagLedger
from customsfaq.seed_loader import load_cst_baseline_seed
from customsfaq.clause_corpus.service import BondedClauseCatalogService
from customsfaq.clearance_acl.service import BondedClauseRestrictionService


class TestBondedClauseRestriction(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.store = CustomsRagLedger(Path(self._tmp.name) / "customsfaq.sqlite3")
        load_cst_baseline_seed(self.store.connection)
        self.cat = BondedClauseCatalogService(self.store.connection)
        self.svc = BondedClauseRestrictionService(self.store.connection)

    def tearDown(self) -> None:
        self.store.close()
        self._tmp.cleanup()

    def test_half_open_window_boundary(self) -> None:
        """TRAP-19: 左闭右开有效窗 [start, end) 在起点生效、终点精确释放。"""
        self.svc.set_cst_restriction(
            {
                "item_id": "CST-1301",
                "reason": "CST_WINDOW_TEST",
                "win_start": "2026-12-02T11:00:00Z",
                "win_end": "2026-12-02T12:00:00Z",
                "suspended": True,
            },
            "2026-12-02T11:50:00Z",
        )
        items = self.cat.list_cst_items()
        vis_start = self.svc.evaluate_cst_items(items, "2026-12-02T11:00:00Z", 'broker-01')
        vis_end = self.svc.evaluate_cst_items(items, "2026-12-02T12:00:00Z", 'broker-01')
        self.assertNotIn("CST-1301", vis_start.cst_visible_ids)
        self.assertIn("CST-1301", vis_end.cst_visible_ids)

    def test_restriction_survives_catalog_restore(self) -> None:
        """TRAP-43: 独立禁售约束不随目录回滚至旧世代而复活已禁售项。"""
        valid_rows = [{'item_id': 'CST-1306', 'title': '保税仓拼箱分拨核注清单 夜间查验预约细则', 'zone': '洋山保税区', 'code': 'CUS-LCL-06', 'tags': ['保税仓拼箱分拨核注清单', '夜间', '查验'], 'base_metric': 0.94, 'base_score': 0.9, 'exposure_pos': 2, 'is_new': True, 'tenant': 'customs_broker', 'roles': ['clerk', 'auditor', 'supervisor'], 'passage': '夜间查验拼箱核注清单须在当日十六时前提交预约回执并安排理货员到场。', 'window_start': '2026-01-01T00:00:00Z', 'window_end': '2027-06-01T00:00:00Z'}]
        self.cat.stage_cst_batch("b-r1", valid_rows, "2026-12-02T11:00:00Z")
        self.cat.publish_cst_batch("b-r1", 1, "2026-12-02T11:05:00Z")
        self.svc.set_cst_restriction(
            {
                "item_id": "CST-1301",
                "reason": "CST_PERSISTENT_HOLD",
                "win_start": "2026-01-01T00:00:00Z",
                "win_end": "2027-01-01T00:00:00Z",
                "suspended": True,
            },
            "2026-12-02T11:06:00Z",
        )
        self.cat.restore_cst_generation(1, 2, "2026-12-02T11:07:00Z")
        vis = self.svc.evaluate_cst_items(self.cat.list_cst_items(), "2026-12-02T11:08:00Z", 'broker-01')
        self.assertNotIn("CST-1301", vis.cst_visible_ids)
        self.assertNotIn("CST-1304", vis.cst_visible_ids)

    def test_set_restriction_increments_generation(self) -> None:
        g0 = self.svc.current_cst_rest_gen()
        res = self.svc.set_cst_restriction(
            {
                "item_id": "CST-1301",
                "reason": "CST_TEMP_BLOCK",
                "win_start": "2026-02-01T00:00:00Z",
                "win_end": "2026-12-31T00:00:00Z",
                "suspended": True,
            },
            "2026-12-02T10:00:00Z",
        )
        self.assertEqual(res["restriction_generation"], g0 + 1)

    def test_release_restriction_restores_visibility(self) -> None:
        self.svc.set_cst_restriction(
            {
                "item_id": "CST-1304",
                "reason": "CST_RELEASED",
                "win_start": "2026-01-01T00:00:00Z",
                "win_end": "2027-01-01T00:00:00Z",
                "suspended": False,
            },
            "2026-12-02T10:00:00Z",
        )
        vis = self.svc.evaluate_cst_items(self.cat.list_cst_items(), "2026-12-02T10:10:00Z", 'broker-01')
        self.assertIn("CST-1304", vis.cst_visible_ids)

    def test_grant_expiry_and_revocation(self) -> None:
        self.svc.upsert_cst_grant(
            {
                "user_id": "auditor-temp",
                "tenant": "default",
                "role": "reviewer",
                "win_start": "2026-01-01T00:00:00Z",
                "win_end": "2026-12-31T00:00:00Z",
                "revoked": True,
            },
            "2026-12-02T10:00:00Z",
        )
        grant = self.svc.get_cst_grant("auditor-temp")
        self.assertIsNotNone(grant)
        vis = self.svc.evaluate_cst_items(self.cat.list_cst_items(), "2026-12-02T10:05:00Z", "auditor-temp")
        self.assertTrue(vis.cst_all_masked)
        self.assertEqual(len(vis.cst_visible_ids), 0)

    def test_invalid_restriction_window_rejected(self) -> None:
        with self.assertRaises(ValueError):
            self.svc.set_cst_restriction(
                {
                    "item_id": "CST-1301",
                    "win_start": "2026-12-10T00:00:00Z",
                    "win_end": "2026-12-01T00:00:00Z",
                },
                "2026-12-02T10:00:00Z",
            )


if __name__ == "__main__":
    unittest.main()
