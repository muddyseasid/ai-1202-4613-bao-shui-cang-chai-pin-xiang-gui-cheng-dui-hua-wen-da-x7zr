"""M2 规程文档增量与修订单元测试（覆盖 TRAP-05 / TRAP-23）。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from customsfaq.db_store import CustomsRagLedger
from customsfaq.seed_loader import load_cst_baseline_seed
from customsfaq.clause_corpus.service import BondedClauseCatalogConflictError, BondedClauseCatalogService


class TestBondedClauseCatalog(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.store = CustomsRagLedger(Path(self._tmp.name) / "customsfaq.sqlite3")
        load_cst_baseline_seed(self.store.connection)
        self.svc = BondedClauseCatalogService(self.store.connection)

    def tearDown(self) -> None:
        self.store.close()
        self._tmp.cleanup()

    def test_stage_isolates_dirty_rows(self) -> None:
        """TRAP-05: 暂存批次自动隔离缺编号或非法坏行，同时保留合法行且不改在线目录。"""
        before_ids = {it.clause_id for it in self.svc.list_cst_items()}
        rows = [{'item_id': 'CST-1306', 'title': '保税仓拼箱分拨核注清单 夜间查验预约细则', 'zone': '洋山保税区', 'code': 'CUS-LCL-06', 'tags': ['保税仓拼箱分拨核注清单', '夜间', '查验'], 'base_metric': 0.94, 'base_score': 0.9, 'exposure_pos': 2, 'is_new': True, 'tenant': 'customs_broker', 'roles': ['clerk', 'auditor', 'supervisor'], 'passage': '夜间查验拼箱核注清单须在当日十六时前提交预约回执并安排理货员到场。', 'window_start': '2026-01-01T00:00:00Z', 'window_end': '2027-06-01T00:00:00Z'}, {'item_id': '', 'title': '缺条文正文脏数据', 'zone': '洋山保税区', 'code': '', 'tags': [], 'base_metric': -1.0, 'base_score': 0.2}]
        summary = self.svc.stage_cst_batch("batch-dirty-01", rows, "2026-12-02T11:00:00Z")
        self.assertEqual(summary.cst_accepted_n, 1)
        self.assertEqual(len(summary.cst_rejected_rows), 1)
        after_ids = {it.clause_id for it in self.svc.list_cst_items()}
        self.assertEqual(before_ids, after_ids)

    def test_optimistic_lock_and_monotonic_restore(self) -> None:
        """TRAP-23: 发布与回滚强制校验预期世代，回滚后目录世代继续单调递增。"""
        valid_rows = [{'item_id': 'CST-1306', 'title': '保税仓拼箱分拨核注清单 夜间查验预约细则', 'zone': '洋山保税区', 'code': 'CUS-LCL-06', 'tags': ['保税仓拼箱分拨核注清单', '夜间', '查验'], 'base_metric': 0.94, 'base_score': 0.9, 'exposure_pos': 2, 'is_new': True, 'tenant': 'customs_broker', 'roles': ['clerk', 'auditor', 'supervisor'], 'passage': '夜间查验拼箱核注清单须在当日十六时前提交预约回执并安排理货员到场。', 'window_start': '2026-01-01T00:00:00Z', 'window_end': '2027-06-01T00:00:00Z'}]
        self.svc.stage_cst_batch("batch-v2", valid_rows, "2026-12-02T11:00:00Z")
        with self.assertRaises(BondedClauseCatalogConflictError):
            self.svc.publish_cst_batch("batch-v2", expected_gen := 99, "2026-12-02T11:01:00Z")
        pub = self.svc.publish_cst_batch("batch-v2", 1, "2026-12-02T11:02:00Z")
        self.assertEqual(pub.cst_generation, 2)
        with self.assertRaises(BondedClauseCatalogConflictError):
            self.svc.restore_cst_generation(1, 1, "2026-12-02T11:03:00Z")
        rest = self.svc.restore_cst_generation(1, 2, "2026-12-02T11:04:00Z")
        self.assertEqual(rest.cst_generation, 3)
        self.assertEqual(self.svc.current_cst_cat_gen(), 3)

    def test_publish_updates_active_catalog_and_snapshot(self) -> None:
        valid_rows = [{'item_id': 'CST-1306', 'title': '保税仓拼箱分拨核注清单 夜间查验预约细则', 'zone': '洋山保税区', 'code': 'CUS-LCL-06', 'tags': ['保税仓拼箱分拨核注清单', '夜间', '查验'], 'base_metric': 0.94, 'base_score': 0.9, 'exposure_pos': 2, 'is_new': True, 'tenant': 'customs_broker', 'roles': ['clerk', 'auditor', 'supervisor'], 'passage': '夜间查验拼箱核注清单须在当日十六时前提交预约回执并安排理货员到场。', 'window_start': '2026-01-01T00:00:00Z', 'window_end': '2027-06-01T00:00:00Z'}]
        new_id = valid_rows[0]["item_id"]
        self.svc.stage_cst_batch("batch-live", valid_rows, "2026-12-02T11:00:00Z")
        ed = self.svc.publish_cst_batch("batch-live", 1, "2026-12-02T11:05:00Z")
        self.assertEqual(ed.cst_generation, 2)
        ids = {it.clause_id for it in self.svc.list_cst_items()}
        self.assertIn(new_id, ids)

    def test_publish_empty_batch_rejected(self) -> None:
        with self.assertRaises(ValueError):
            self.svc.publish_cst_batch("non-existent-batch", 1, "2026-12-02T11:05:00Z")

    def test_restore_missing_generation_rejected(self) -> None:
        with self.assertRaises(ValueError):
            self.svc.restore_cst_generation(999, 1, "2026-12-02T11:05:00Z")

    def test_stage_empty_batch_id_rejected(self) -> None:
        with self.assertRaises(ValueError):
            self.svc.stage_cst_batch("   ", [], "2026-12-02T11:05:00Z")


if __name__ == "__main__":
    unittest.main()
