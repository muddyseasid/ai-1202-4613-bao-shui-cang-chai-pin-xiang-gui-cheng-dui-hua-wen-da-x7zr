#!/usr/bin/env python3
"""拆拼箱规程审单续写场景的端到端核验脚本（仅用 Python 标准库）。

复刻任务简报中的完整审单动线，并把每一步的客观证据写入 JSON 报告：

  S1 承接既有规程问答，以完整作业名追问“拆箱申报时限” -> 当轮逐字引文
  S2 省略作业名的追问（带会话前文）-> 指代改写补全“拆拼箱”作业并命中溢出件条款
  S2b 丢弃前文的同句对照 -> 记录无上下文时的召回结果（降权/丢前文风险对照）
  S3 跨区转关铅封追问 -> 命中前海分区 CST-1305
  S4 混密级探针：broker-01 不得见 customs_internal/supervisor 的 CST-1303；
     获授权的 internal-sup 同一查询可见并可引（密级边界按身份生效）
  S5 第二位审单员 broker-02 同问 -> 独立回执（与 broker-01 回执不同）
  S6 回执只供原审单员在授权有效期内核验：本人 200 / 他人 403 / 窗口边界 409
  S7 撤回 broker-01 授权 -> 其旧回执 409 失效、反馈被拒、再查零引文；
     broker-02 的旧回执仍 200、反馈仍 200、查询仍有引文

用法：
  PYTHONPATH=src python3 scripts/audit_lcl_scenario.py
  python3 scripts/audit_lcl_scenario.py [--db data/audit_lcl_scenario.sqlite3] [--port 0]
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from customsfaq.db_store import CustomsRagLedger  # noqa: E402
from customsfaq.http_app import create_cst_http_server  # noqa: E402
from customsfaq.pipeline import CustomsQaPipeline  # noqa: E402
from customsfaq.seed_loader import load_cst_baseline_seed  # noqa: E402

T0 = "2026-12-04T09:00:00Z"
BROKER_HISTORY_SEED = "保税仓拼箱分拨核注清单怎么报"
Q_TIME_LIMIT = "拼箱掏箱单 拆箱申报时限"
Q_OVERFLOW = "那溢出件或短少要怎么处理？"
Q_TRANSIT = "跨区转关分拨的铅封核验怎么做？"
Q_SECRET_PROBE = "拼箱分拨 冷链封志 密钥 布控抽检比例"


class ScenarioRunner:
    def __init__(self, db_path: Path, port: int) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.store = CustomsRagLedger(db_path)
        load_cst_baseline_seed(self.store.connection, force=True)
        self.pipe = CustomsQaPipeline(self.store)
        self.server = create_cst_http_server("127.0.0.1", port, self.pipe)
        self.port = int(self.server.server_address[1])
        self.base = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        self.report: Dict[str, Any] = {
            "scenario": "bonded_lcl_audit_continuation",
            "run_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "db_path": str(db_path),
            "base_url": self.base,
            "steps": [],
            "checks": [],
        }
        self.catalog_passages: Dict[str, str] = {}

    def start(self) -> None:
        self.thread.start()
        st, cat = self.http("GET", "/api/v1/catalog")
        if st == 200:
            for item in cat.get("clauses", []):
                meta = item.get("extra_meta", {}) or {}
                if meta.get("passage"):
                    self.catalog_passages[item["clause_id"]] = str(meta["passage"])

    def close(self) -> None:
        try:
            self.server.shutdown()
            self.server.server_close()
            self.thread.join(timeout=2.0)
        finally:
            self.store.close()

    def http(self, method: str, path: str, body: Optional[Dict[str, Any]] = None) -> Tuple[int, Dict[str, Any]]:
        url = f"{self.base}{path}"
        data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
        headers = {"Content-Type": "application/json; charset=utf-8"} if data is not None else {}
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=10.0) as resp:
                return int(resp.status), json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            try:
                payload = json.loads(exc.read().decode("utf-8"))
            except Exception:
                payload = {"error": "non-json error body"}
            return int(exc.code), payload

    def check(self, step_id: str, name: str, ok: bool, detail: Any = None) -> bool:
        record = {"step": step_id, "name": name, "ok": bool(ok), "detail": detail}
        self.report["checks"].append(record)
        print(f"  [{'PASS' if ok else 'FAIL'}] {step_id} {name}" + (f" :: {detail}" if detail is not None and not ok else ""))
        return bool(ok)

    def add_step(self, step_id: str, title: str, request: Dict[str, Any], status: int, body: Dict[str, Any],
                 summary: Dict[str, Any]) -> Dict[str, Any]:
        step = {"id": step_id, "title": title, "request": request, "http_status": status, "summary": summary, "response": body}
        self.report["steps"].append(step)
        print(f"\n=== {step_id} {title} (HTTP {status}) ===")
        return step

    def verify_quotes(self, step_id: str, answer: Dict[str, Any]) -> List[bool]:
        oks: List[bool] = []
        for cite in answer.get("cited_passages", []):
            cid = cite["clause_id"]
            cit = cite.get("citation") or {}
            quote, start, end = cit.get("quote", ""), cit.get("start", -1), cit.get("end", -1)
            passage = self.catalog_passages.get(cid, "")
            exact = bool(passage) and 0 <= start <= end <= len(passage) and passage[start:end] == quote
            oks.append(self.check(
                step_id,
                f"{cid} 引文为规程原文逐字切片 [{start}:{end}]",
                exact,
                {"quote": quote, "passage_head": passage[:24]},
            ))
        return oks

    def run(self) -> int:
        failures = 0

        # ---- S0：第二位审单员授权（与 seed 中 broker-01 同租户同角色，独立凭据） ----
        st, body = self.http("POST", "/api/v1/grants", {
            "user_id": "broker-02", "tenant": "customs_broker", "role": "auditor",
            "win_start": "2026-01-01T00:00:00Z", "win_end": "2027-12-31T00:00:00Z",
            "revoked": False, "at": "2026-12-04T08:00:00Z",
        })
        self.add_step("S0", "为第二位审单员 broker-02 签发授权", {"user_id": "broker-02"}, st, body,
                      {"restriction_generation": body.get("restriction_generation")})
        failures += int(not self.check("S0", "grants 200 且授权写入", st == 200 and body.get("user_id") == "broker-02", body))

        st, ed = self.http("GET", "/api/v1/editions")
        res_gen_before_revoke = ed["editions"]["restriction"]
        self.check("S0", "授权写入不推进内容 restriction 世代（按用户隔离的运行时凭据）",
                   res_gen_before_revoke == 1, {"restriction": res_gen_before_revoke})

        # ---- S1：承接现有规程问答，完整作业名追问拆箱申报时限 ----
        req_s1 = {"text": Q_TIME_LIMIT, "at": T0, "zone": "洋山保税区", "user_id": "broker-01",
                  "history": [BROKER_HISTORY_SEED]}
        st, a1 = self.http("POST", "/api/v1/answers", req_s1)
        s1_ids = [c["clause_id"] for c in a1.get("cited_passages", [])]
        s1_recall = [h["clause_id"] for h in a1.get("recall", {}).get("hits", [])]
        s1_blocked = {b["clause_id"]: b["reason_code"] for b in a1.get("visibility", {}).get("blocked", [])}
        r1 = a1.get("receipt", {}).get("receipt_id", "")
        self.add_step("S1", "承接既有问答：拼箱拆箱申报时限", req_s1, st, a1, {
            "outcome": a1.get("outcome_code"), "cited_ids": s1_ids, "recall_ids": s1_recall,
            "blocked": s1_blocked, "receipt_id": r1, "owner": a1.get("receipt", {}).get("owner_user_id"),
            "grounded_answer": a1.get("grounded_answer"),
        })
        failures += int(not self.check("S1", "HTTP 200 且至少一条引文", st == 200 and len(s1_ids) >= 1))
        failures += int(not self.check("S1", "命中 CST-1301（二十四小时申报时限）", "CST-1301" in s1_ids, s1_ids))
        failures += int(not self.check("S1", "密级条目 CST-1303 被 ACL 拦截为 CST_TENANT_FORBIDDEN",
                                       s1_blocked.get("CST-1303") == "CST_TENANT_FORBIDDEN", s1_blocked.get("CST-1303")))
        failures += int(not self.check("S1", "无权条目既不进召回排序也不进引文/回执",
                                       "CST-1303" not in s1_recall and "CST-1303" not in s1_ids
                                       and "CST-1303" not in a1["receipt"]["item_ids"]))
        failures += int(not self.check("S1", "废止稿 CST-1304 被禁售约束拦截", "CST-1304" in s1_blocked, s1_blocked))
        failures += int(not self.check("S1", "回执归属原审单员 broker-01", a1["receipt"].get("owner_user_id") == "broker-01"))
        failures += sum(1 for ok in self.verify_quotes("S1", a1) if not ok)

        # ---- S2：省略作业名的追问，带会话前文 ----
        req_s2 = {"text": Q_OVERFLOW, "at": "2026-12-04T09:10:00Z", "zone": "洋山保税区", "user_id": "broker-01",
                  "history": [BROKER_HISTORY_SEED, Q_TIME_LIMIT]}
        st, a2 = self.http("POST", "/api/v1/answers", req_s2)
        s2_ids = [c["clause_id"] for c in a2.get("cited_passages", [])]
        carry = a2.get("query_analysis", {}).get("context_carryover", [])
        self.add_step("S2", "省略作业名追问：溢出件/短少处理（带前文）", req_s2, st, a2, {
            "outcome": a2.get("outcome_code"), "cited_ids": s2_ids, "carryover": carry,
            "rewritten_text": a2["query_analysis"].get("rewritten_text"),
            "top_quote": (a2["cited_passages"][0].get("citation", {}) if a2.get("cited_passages") else {}),
            "grounded_answer": a2.get("grounded_answer"),
        })
        failures += int(not self.check("S2", "上下文补全带回拆拼箱作业词",
                                       any("拼箱" in str(t) or "拆箱" in str(t) for t in carry), carry))
        failures += int(not self.check("S2", "追问正确接得上溢出件条款 CST-1302 且居首",
                                       bool(s2_ids and s2_ids[0] == "CST-1302"), s2_ids))
        failures += int(not self.check("S2", "引文含“两小时内提交差异说明”原文",
                                       any("两小时" in (c.get("citation", {}).get("quote", "")) for c in a2.get("cited_passages", []))))
        failures += sum(1 for ok in self.verify_quotes("S2", a2) if not ok)

        # ---- S2b：降权/丢掉前文对照 ----
        req_s2b = {"text": Q_OVERFLOW, "at": "2026-12-04T09:10:00Z", "zone": "洋山保税区", "user_id": "broker-01",
                   "history": []}
        st, a2b = self.http("POST", "/api/v1/answers", req_s2b)
        s2b_ids = [c["clause_id"] for c in a2b.get("cited_passages", [])]
        self.add_step("S2b", "对照：同一追问丢弃前文（history=[]）", req_s2b, st, a2b, {
            "outcome": a2b.get("outcome_code"), "cited_ids": s2b_ids,
            "carryover": a2b["query_analysis"].get("context_carryover", []),
            "grounded_answer": a2b.get("grounded_answer"),
        })
        self.check("S2b", "无前文对照可观测（脚本仅记录，不作硬断言）", True,
                   {"top": s2b_ids[0] if s2b_ids else None, "with_history_top": s2_ids[0] if s2_ids else None})

        # ---- S3：跨区转关（前海分区） ----
        req_s3 = {"text": Q_TRANSIT, "at": "2026-12-04T09:20:00Z", "zone": "前海保税区", "user_id": "broker-01",
                  "history": [Q_TIME_LIMIT, Q_OVERFLOW]}
        st, a3 = self.http("POST", "/api/v1/answers", req_s3)
        s3_ids = [c["clause_id"] for c in a3.get("cited_passages", [])]
        self.add_step("S3", "跨区转关铅封核验追问（前海分区）", req_s3, st, a3, {
            "outcome": a3.get("outcome_code"), "cited_ids": s3_ids,
            "grounded_answer": a3.get("grounded_answer"),
        })
        failures += int(not self.check("S3", "命中前海 CST-1305 转关铅封条款", "CST-1305" in s3_ids, s3_ids))
        failures += sum(1 for ok in self.verify_quotes("S3", a3) if not ok)

        # ---- S4：混密级探针：先建内部主管授权，再分别用两种身份问同一探针 ----
        st, gsup = self.http("POST", "/api/v1/grants", {
            "user_id": "internal-sup", "tenant": "customs_internal", "role": "supervisor",
            "win_start": "2026-01-01T00:00:00Z", "win_end": "2027-12-31T00:00:00Z",
            "revoked": False, "at": "2026-12-04T09:25:00Z",
        })
        self.check("S4", "内部主管 internal-sup 授权写入", st == 200, gsup)

        req_secret = {"text": Q_SECRET_PROBE, "at": "2026-12-04T09:30:00Z", "zone": "洋山保税区",
                       "history": []}
        st, a_secret_broker = self.http("POST", "/api/v1/answers", dict(req_secret, user_id="broker-01"))
        sb_ids = [c["clause_id"] for c in a_secret_broker.get("cited_passages", [])]
        sb_blocked = {b["clause_id"]: b["reason_code"] for b in a_secret_broker.get("visibility", {}).get("blocked", [])}
        self.add_step("S4a", "混密级探针（broker-01 无权）", dict(req_secret, user_id="broker-01"), st, a_secret_broker, {
            "outcome": a_secret_broker.get("outcome_code"), "cited_ids": sb_ids, "blocked": sb_blocked,
            "grounded_answer": a_secret_broker.get("grounded_answer"),
        })
        failures += int(not self.check("S4a", "broker-01 探针不得引文 CST-1303", "CST-1303" not in sb_ids, sb_ids))
        failures += int(not self.check("S4a", "CST-1303 对 broker-01 保持拦截",
                                       sb_blocked.get("CST-1303") == "CST_TENANT_FORBIDDEN", sb_blocked.get("CST-1303")))

        st, a_secret_sup = self.http("POST", "/api/v1/answers", dict(req_secret, user_id="internal-sup"))
        ss_ids = [c["clause_id"] for c in a_secret_sup.get("cited_passages", [])]
        self.add_step("S4b", "同一混密级探针（internal-sup 授权主管）", dict(req_secret, user_id="internal-sup"),
                      st, a_secret_sup, {
            "outcome": a_secret_sup.get("outcome_code"), "cited_ids": ss_ids,
            "grounded_answer": a_secret_sup.get("grounded_answer"),
        })
        failures += int(not self.check("S4b", "授权主管可接得上内部密级作业 CST-1303 并附原文引文",
                                       "CST-1303" in ss_ids, ss_ids))
        failures += sum(1 for ok in self.verify_quotes("S4b", a_secret_sup) if not ok)

        # ---- S5：第二位审单员同问，取得独立回执 ----
        req_s5 = dict(req_s1, user_id="broker-02")
        st, a2_aud = self.http("POST", "/api/v1/answers", req_s5)
        r2 = a2_aud.get("receipt", {}).get("receipt_id", "")
        s5_ids = [c["clause_id"] for c in a2_aud.get("cited_passages", [])]
        self.add_step("S5", "其他审单员 broker-02 同一规程问答", req_s5, st, a2_aud, {
            "cited_ids": s5_ids, "receipt_id": r2, "owner": a2_aud.get("receipt", {}).get("owner_user_id"),
        })
        failures += int(not self.check("S5", "broker-02 取得独立回执编号（不与 broker-01 撞单）",
                                       bool(r2) and r2 != r1, {"r1": r1, "r2": r2}))
        failures += int(not self.check("S5", "broker-02 回执归属 broker-02",
                                       a2_aud["receipt"].get("owner_user_id") == "broker-02"))
        failures += int(not self.check("S5", "broker-02 同样获得 CST-1301/1302 授权引文",
                                       {"CST-1301", "CST-1302"} <= set(s5_ids), s5_ids))

        # ---- S6：回执核验：归属 + 授权有效期 ----
        st, v1_owner = self.http("GET", f"/api/v1/receipts/{r1}?user_id=broker-01&at=2026-12-04T09:40:00Z")
        self.add_step("S6a", "原审单员核验自己的回执（有效期内）", {"receipt": r1, "user_id": "broker-01"},
                      st, v1_owner, {"valid": v1_owner.get("valid"), "reason": v1_owner.get("reason_code")})
        failures += int(not self.check("S6a", "R1 经原审单员在授权窗内核验通过 HTTP200",
                                       st == 200 and v1_owner.get("valid") is True, v1_owner))

        st, v1_other = self.http("GET", f"/api/v1/receipts/{r1}?user_id=broker-02&at=2026-12-04T09:40:00Z")
        self.add_step("S6b", "其他审单员尝试核验 R1（归属不符）", {"receipt": r1, "user_id": "broker-02"},
                      st, v1_other, {"valid": v1_other.get("valid"), "reason": v1_other.get("reason_code")})
        failures += int(not self.check("S6b", "非原审单员核验 R1 返回 403 OWNER_MISMATCH",
                                       st == 403 and v1_other.get("reason_code") == "CST_RECEIPT_OWNER_MISMATCH",
                                       {"status": st, "body": v1_other}))

        st, v2_owner = self.http("GET", f"/api/v1/receipts/{r2}?user_id=broker-02&at=2026-12-04T09:40:00Z")
        self.add_step("S6c", "broker-02 核验自己的 R2", {"receipt": r2, "user_id": "broker-02"},
                      st, v2_owner, {"valid": v2_owner.get("valid"), "reason": v2_owner.get("reason_code")})
        failures += int(not self.check("S6c", "R2 对 broker-02 有效 HTTP200", st == 200 and v2_owner.get("valid") is True))

        st, v1_boundary = self.http("GET", f"/api/v1/receipts/{r1}?user_id=broker-01&at=2026-12-31T00:00:00Z")
        self.add_step("S6d", "授权窗终点边界核验 R1（半开 [start,end)）", {"receipt": r1, "at": "2026-12-31T00:00:00Z"},
                      st, v1_boundary, {"valid": v1_boundary.get("valid"), "reason": v1_boundary.get("reason_code")})
        failures += int(not self.check("S6d", "终点时刻 2026-12-31T00:00Z 授权已释放 -> 409 CST_GRANT_EXPIRED",
                                       st == 409 and v1_boundary.get("reason_code") == "CST_GRANT_EXPIRED",
                                       {"status": st, "body": v1_boundary}))

        st, v1_ops = self.http("GET", f"/api/v1/receipts/{r1}")
        self.check("S6e", "不带身份的运维式核验保持旧契约（仅世代校对）HTTP200", st == 200 and v1_ops.get("valid") is True,
                   {"status": st, "reason": v1_ops.get("reason_code")})

        # ---- S7：撤回 broker-01 授权，验证爆炸半径仅限本人 ----
        st, rev = self.http("POST", "/api/v1/grants", {
            "user_id": "broker-01", "tenant": "customs_broker", "role": "auditor",
            "win_start": "2026-01-01T00:00:00Z", "win_end": "2026-12-31T00:00:00Z",
            "revoked": True, "at": "2026-12-04T10:00:00Z",
        })
        self.add_step("S7a", "撤回 broker-01 的审单授权", {"user_id": "broker-01", "revoked": True}, st, rev,
                      {"restriction_generation": rev.get("restriction_generation")})
        failures += int(not self.check("S7a", "撤权请求 200", st == 200 and rev.get("revoked") is True, rev))

        st, ed2 = self.http("GET", "/api/v1/editions")
        self.check("S7a", "撤权后四维内容世代保持不变（不牵连他人回执的世代校对）",
                   ed2["editions"]["restriction"] == res_gen_before_revoke == 1,
                   {"before": res_gen_before_revoke, "after": ed2["editions"]["restriction"]})

        st, v1_revoked = self.http("GET", f"/api/v1/receipts/{r1}?user_id=broker-01&at=2026-12-04T10:05:00Z")
        self.add_step("S7b", "撤权后核验 broker-01 的旧回执 R1", {"receipt": r1, "user_id": "broker-01"},
                      st, v1_revoked, {"valid": v1_revoked.get("valid"), "reason": v1_revoked.get("reason_code"),
                                        "mismatched": v1_revoked.get("mismatched_slots")})
        failures += int(not self.check("S7b", "R1 失效 -> 409 CST_GRANT_REVOKED 且无世代漂移",
                                       st == 409 and v1_revoked.get("reason_code") == "CST_GRANT_REVOKED"
                                       and v1_revoked.get("mismatched_slots") == [],
                                       {"status": st, "body": v1_revoked}))

        st, v2_still = self.http("GET", f"/api/v1/receipts/{r2}?user_id=broker-02&at=2026-12-04T10:05:00Z")
        self.add_step("S7c", "撤一人后核验 broker-02 的旧回执 R2", {"receipt": r2, "user_id": "broker-02"},
                      st, v2_still, {"valid": v2_still.get("valid"), "reason": v2_still.get("reason_code")})
        failures += int(not self.check("S7c", "其他审单员 R2 仍可用 HTTP200", st == 200 and v2_still.get("valid") is True,
                                       {"status": st, "body": v2_still}))

        st, fb1 = self.http("POST", f"/api/v1/receipts/{r1}/feedback",
                            {"note": "revoked-audit-feedback", "at": "2026-12-04T10:06:00Z", "user_id": "broker-01"})
        self.add_step("S7d", "对失效 R1 提交反馈", {"receipt": r1}, st, fb1, {"error": fb1.get("error")})
        failures += int(not self.check("S7d", "失效回执反馈被拒 409", st == 409, {"status": st, "body": fb1}))

        st, fb2 = self.http("POST", f"/api/v1/receipts/{r2}/feedback",
                            {"note": "other-auditor-confirmed", "at": "2026-12-04T10:06:00Z", "user_id": "broker-02"})
        self.add_step("S7e", "broker-02 对自己的有效 R2 提交反馈", {"receipt": r2}, st, fb2,
                      {"accepted": fb2.get("accepted"), "feedback_count": fb2.get("feedback_count")})
        failures += int(not self.check("S7e", "R2 反馈接受 200 且计数=1",
                                       st == 200 and fb2.get("accepted") is True and fb2.get("feedback_count") == 1, fb2))

        st, a1_after = self.http("POST", "/api/v1/answers", req_s1)
        after_ids = [c["clause_id"] for c in a1_after.get("cited_passages", [])]
        self.add_step("S7f", "撤权后 broker-01 再查询", req_s1, st, a1_after, {
            "outcome": a1_after.get("outcome_code"), "cited_ids": after_ids,
            "visibility_top_reason": a1_after.get("visibility", {}).get("mask_reason"),
            "grounded_answer": a1_after.get("grounded_answer"),
        })
        failures += int(not self.check("S7f", "撤权后 broker-01 全拦截、零引文、给拒答说明",
                                       st == 200 and after_ids == []
                                       and a1_after.get("visibility", {}).get("all_masked") is True
                                       and a1_after["visibility"].get("mask_reason") == "CST_GRANT_REVOKED"
                                       and bool(a1_after.get("grounded_answer"))))

        st, a2_after = self.http("POST", "/api/v1/answers", req_s5)
        a2_after_ids = [c["clause_id"] for c in a2_after.get("cited_passages", [])]
        self.add_step("S7g", "撤权后 broker-02 再查询", req_s5, st, a2_after, {"cited_ids": a2_after_ids})
        failures += int(not self.check("S7g", "broker-02 查询不受影响仍有引文",
                                      st == 200 and {"CST-1301", "CST-1302"} <= set(a2_after_ids), a2_after_ids))

        self.report["all_checks_passed"] = failures == 0
        self.report["failure_count"] = failures
        return failures


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="拆拼箱审单续写场景端到端核验")
    parser.add_argument("--db", default=str(ROOT / "data" / "audit_lcl_scenario.sqlite3"))
    parser.add_argument("--port", type=int, default=0, help="HTTP 端口，0 表示随机空闲端口")
    parser.add_argument("--report", default=str(ROOT / "data" / "audit_lcl_report.json"))
    ns = parser.parse_args(argv)

    runner = ScenarioRunner(Path(ns.db), ns.port)
    try:
        runner.start()
        failures = runner.run()
        report_path = Path(ns.report)
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(runner.report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"\n报告已写入：{report_path}")
        print(f"检查项 {len(runner.report['checks'])} 条，失败 {failures} 条。")
        return 0 if failures == 0 else 1
    finally:
        runner.close()


if __name__ == "__main__":
    raise SystemExit(main())
