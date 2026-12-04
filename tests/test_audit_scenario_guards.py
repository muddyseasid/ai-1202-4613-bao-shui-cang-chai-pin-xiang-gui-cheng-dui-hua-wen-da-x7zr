"""场景简报回归测试：密级混排过滤、逐字引文、回执归属与撤权爆炸半径。

对应任务动线：
- 审单员承接既有问答继续查拆拼箱，答复必须附当轮可用的逐字引文；
- 前文混有不同密级依据时，无权条目不得改变召回排序、不得进入引文；
- 回执只供原审单员在授权有效期内核验；
- 撤回一人授权后其旧回执失效，其他审单员的回执仍可用。
"""

from __future__ import annotations

import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, Tuple

from customsfaq.db_store import CustomsRagLedger
from customsfaq.http_app import create_cst_http_server
from customsfaq.pipeline import (
    BondedClausePipelineReceiptForbiddenError,
    BondedClausePipelineStaleReceiptError,
    CustomsQaPipeline,
)
from customsfaq.seed_loader import load_cst_baseline_seed

T_AT = "2026-12-04T09:00:00Z"
Q_LIMIT = "拼箱掏箱单 拆箱申报时限"
HIST_SEED = ["保税仓拼箱分拨核注清单怎么报"]
Q_OVERFLOW = "那溢出件或短少要怎么处理？"
Q_SECRET_PROBE = "拼箱分拨 冷链封志 密钥 布控抽检比例"


def _http_json(server_port: int, method: str, path: str, body: Dict[str, Any] | None = None) -> Tuple[int, Dict[str, Any]]:
    url = f"http://127.0.0.1:{server_port}{path}"
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=5.0) as resp:
            return int(resp.status), json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        return int(err.code), json.loads(err.read().decode("utf-8"))


class TestBondedClauseScenarioGuards(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "scenario.sqlite3"
        self.store = CustomsRagLedger(self.db_path)
        load_cst_baseline_seed(self.store.connection)
        self.pipe = CustomsQaPipeline(self.store)
        self.passages = {
            it["clause_id"]: str(it.get("extra_meta", {}).get("passage", ""))
            for it in self.pipe.list_cst_catalog_items()
        }

    def tearDown(self) -> None:
        self.store.close()
        self._tmp.cleanup()

    def _answer(self, query: str, user: str, at: str = T_AT, zone: str = "洋山保税区", history=None) -> Dict[str, Any]:
        return self.pipe.execute_cst_query(
            query, at=at, zone=zone, user_id=user, history=history or [],
        )

    def _assert_verbatim_quotes(self, result: Dict[str, Any]) -> None:
        for cite in result["cited_passages"]:
            cit = cite["citation"]
            passage = self.passages[cite["clause_id"]]
            self.assertGreaterEqual(cit["start"], 0)
            self.assertLessEqual(cit["end"], len(passage))
            self.assertEqual(passage[cit["start"]:cit["end"]], cit["quote"],
                             f"{cite['clause_id']} 引文必须是规程原文逐字切片")

    def test_seed_metadata_preserves_passage_tenant_and_classification(self) -> None:
        """种子装载必须把顶层 passage/tenant/roles 并入 meta，ACL 与引文才有依据。"""
        meta = {
            it["clause_id"]: it.get("extra_meta", {})
            for it in self.pipe.list_cst_catalog_items()
        }
        self.assertIn("二十四小时内完成电子申报", meta["CST-1301"]["passage"])
        self.assertEqual(meta["CST-1303"]["tenant"], "customs_internal")
        self.assertEqual(meta["CST-1303"]["roles"], ["supervisor"])
        self.assertIn("密钥", meta["CST-1303"]["passage"])

    def test_broker_auditor_gets_verbatim_lcl_citations_without_secret(self) -> None:
        result = self._answer(Q_LIMIT, "broker-01", history=HIST_SEED)
        ids = [c["clause_id"] for c in result["cited_passages"]]
        recall_ids = [h["clause_id"] for h in result["recall"]["hits"]]
        blocked = {b["clause_id"]: b["reason_code"] for b in result["visibility"]["blocked"]}

        self.assertEqual(result["outcome_code"], "CST_OK")
        self.assertIn("CST-1301", ids)
        self.assertIn("CST-1302", ids)
        # 不同密级的内部细则对 broker 审单员被租户强拦截。
        self.assertEqual(blocked.get("CST-1303"), "CST_TENANT_FORBIDDEN")
        self.assertNotIn("CST-1303", ids)
        self.assertNotIn("CST-1303", recall_ids)
        self.assertNotIn("CST-1303", result["receipt"]["item_ids"])
        # 已废止稿同时被独立禁售约束拦截。
        self.assertEqual(blocked.get("CST-1304"), "REGULATION_REVOKED")
        self._assert_verbatim_quotes(result)
        c1301 = next(c for c in result["cited_passages"] if c["clause_id"] == "CST-1301")
        self.assertIn("二十四小时", c1301["citation"]["quote"])
        self.assertEqual(result["receipt"]["owner_user_id"], "broker-01")

    def test_ellipsis_followup_with_history_anchors_lcl_operation(self) -> None:
        result = self._answer(
            Q_OVERFLOW, "broker-01", at="2026-12-04T09:10:00Z",
            history=[HIST_SEED[0], Q_LIMIT],
        )
        ids = [c["clause_id"] for c in result["cited_passages"]]
        carry = result["query_analysis"]["context_carryover"]
        self.assertTrue(any("拼箱" in t or "拆箱" in t for t in carry), carry)
        self.assertEqual(ids[0], "CST-1302")
        quote = result["cited_passages"][0]["citation"]["quote"]
        self.assertIn("两小时内提交差异说明", quote)
        self._assert_verbatim_quotes(result)

    def test_mixed_classification_probe_is_enforced_by_identity(self) -> None:
        self.pipe.upsert_cst_grant({
            "user_id": "internal-sup", "tenant": "customs_internal", "role": "supervisor",
            "win_start": "2026-01-01T00:00:00Z", "win_end": "2027-12-31T00:00:00Z",
            "revoked": False,
        }, "2026-12-04T09:25:00Z")

        broker = self._answer(Q_SECRET_PROBE, "broker-01", at="2026-12-04T09:30:00Z")
        broker_ids = [c["clause_id"] for c in broker["cited_passages"]]
        broker_blocked = {b["clause_id"]: b["reason_code"] for b in broker["visibility"]["blocked"]}
        self.assertNotIn("CST-1303", broker_ids)
        self.assertEqual(broker_blocked.get("CST-1303"), "CST_TENANT_FORBIDDEN")

        sup = self._answer(Q_SECRET_PROBE, "internal-sup", at="2026-12-04T09:30:00Z")
        sup_ids = [c["clause_id"] for c in sup["cited_passages"]]
        self.assertIn("CST-1303", sup_ids)
        self._assert_verbatim_quotes(sup)
        secret_quote = next(c["citation"]["quote"] for c in sup["cited_passages"] if c["clause_id"] == "CST-1303")
        self.assertIn("密钥", secret_quote)

    def test_receipt_owner_scope_validity_and_revocation_blast_radius(self) -> None:
        self.pipe.upsert_cst_grant({
            "user_id": "broker-02", "tenant": "customs_broker", "role": "auditor",
            "win_start": "2026-01-01T00:00:00Z", "win_end": "2027-12-31T00:00:00Z",
            "revoked": False,
        }, "2026-12-04T08:00:00Z")

        r1 = self._answer(Q_LIMIT, "broker-01", history=HIST_SEED)["receipt"]
        r2 = self._answer(Q_LIMIT, "broker-02", history=HIST_SEED)["receipt"]
        self.assertNotEqual(r1["receipt_id"], r2["receipt_id"])
        self.assertEqual(r1["owner_user_id"], "broker-01")
        self.assertEqual(r2["owner_user_id"], "broker-02")

        # 原审单员在授权有效期内核验通过。
        ok = self.pipe.verify_cst_receipt(r1["receipt_id"], user_id="broker-01", at="2026-12-04T09:40:00Z")
        self.assertTrue(ok["valid"], ok)
        # 其他审单员不能核验他人回执。
        other = self.pipe.verify_cst_receipt(r1["receipt_id"], user_id="broker-02", at="2026-12-04T09:40:00Z")
        self.assertFalse(other["valid"])
        self.assertEqual(other["reason_code"], "CST_RECEIPT_OWNER_MISMATCH")
        # 半开授权窗终点即失效。
        boundary = self.pipe.verify_cst_receipt(
            r1["receipt_id"], user_id="broker-01", at="2026-12-31T00:00:00Z")
        self.assertEqual(boundary["reason_code"], "CST_GRANT_EXPIRED")

        # 撤回 broker-01 一人授权（授权写入不推进内容世代）。
        self.pipe.upsert_cst_grant({
            "user_id": "broker-01", "tenant": "customs_broker", "role": "auditor",
            "win_start": "2026-01-01T00:00:00Z", "win_end": "2026-12-31T00:00:00Z",
            "revoked": True,
        }, "2026-12-04T10:00:00Z")
        self.assertEqual(self.pipe.read_cst_status()["editions"]["restriction"], 1)

        revoked_check = self.pipe.verify_cst_receipt(
            r1["receipt_id"], user_id="broker-01", at="2026-12-04T10:05:00Z")
        self.assertFalse(revoked_check["valid"])
        self.assertEqual(revoked_check["reason_code"], "CST_GRANT_REVOKED")
        self.assertEqual(revoked_check["mismatched_slots"], [])

        # 其他审单员的旧回执不受影响。
        still_ok = self.pipe.verify_cst_receipt(
            r2["receipt_id"], user_id="broker-02", at="2026-12-04T10:05:00Z")
        self.assertTrue(still_ok["valid"], still_ok)

        # 失效回执反馈被拒；本人有效回执反馈接受；他人代反馈触发归属禁止。
        with self.assertRaises(BondedClausePipelineStaleReceiptError):
            self.pipe.submit_cst_feedback(r1["receipt_id"], "revoked", "2026-12-04T10:06:00Z", user_id="broker-01")
        fb = self.pipe.submit_cst_feedback(r2["receipt_id"], "confirmed", "2026-12-04T10:06:00Z", user_id="broker-02")
        self.assertTrue(fb["accepted"])
        self.assertEqual(fb["feedback_count"], 1)
        with self.assertRaises(BondedClausePipelineReceiptForbiddenError):
            self.pipe.submit_cst_feedback(r2["receipt_id"], "intruder", "2026-12-04T10:07:00Z", user_id="broker-01")

        # 撤权后本人查询零引文拒答，他人查询照常。
        after1 = self._answer(Q_LIMIT, "broker-01", at="2026-12-04T10:10:00Z", history=HIST_SEED)
        self.assertEqual(after1["cited_passages"], [])
        self.assertEqual(after1["visibility"]["mask_reason"], "CST_GRANT_REVOKED")
        after2 = self._answer(Q_LIMIT, "broker-02", at="2026-12-04T10:10:00Z", history=HIST_SEED)
        self.assertIn("CST-1301", [c["clause_id"] for c in after2["cited_passages"]])


class TestBondedClauseReceiptHttpScope(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.store = CustomsRagLedger(Path(self._tmp.name) / "http_scope.sqlite3")
        load_cst_baseline_seed(self.store.connection)
        self.pipe = CustomsQaPipeline(self.store)
        self.server = create_cst_http_server("127.0.0.1", 0, self.pipe)
        self.port = int(self.server.server_address[1])
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2.0)
        self.store.close()
        self._tmp.cleanup()

    def test_http_receipt_actor_scope_and_revocation_status(self) -> None:
        st, qr = _http_json(self.port, "POST", "/api/v1/answers", {
            "text": Q_LIMIT, "at": T_AT, "zone": "洋山保税区", "user_id": "broker-01",
            "history": HIST_SEED,
        })
        self.assertEqual(st, 200)
        rid = qr["receipt"]["receipt_id"]

        st, chk = _http_json(self.port, "GET", f"/api/v1/receipts/{rid}?user_id=broker-01&at=2026-12-04T09:40:00Z")
        self.assertEqual(st, 200)
        self.assertTrue(chk["valid"])

        st, denied = _http_json(self.port, "GET", f"/api/v1/receipts/{rid}?user_id=broker-02&at=2026-12-04T09:40:00Z")
        self.assertEqual(st, 403)
        self.assertEqual(denied["reason_code"], "CST_RECEIPT_OWNER_MISMATCH")

        st, _ = _http_json(self.port, "POST", "/api/v1/grants", {
            "user_id": "broker-01", "tenant": "customs_broker", "role": "auditor",
            "win_start": "2026-01-01T00:00:00Z", "win_end": "2026-12-31T00:00:00Z",
            "revoked": True, "at": "2026-12-04T10:00:00Z",
        })
        self.assertEqual(st, 200)
        st, revoked = _http_json(self.port, "GET", f"/api/v1/receipts/{rid}?user_id=broker-01&at=2026-12-04T10:05:00Z")
        self.assertEqual(st, 409)
        self.assertEqual(revoked["reason_code"], "CST_GRANT_REVOKED")

        st, missing = _http_json(self.port, "GET", "/api/v1/receipts/SES-NO-SUCH-RECEIPT")
        self.assertEqual(st, 404)


if __name__ == "__main__":
    unittest.main()
