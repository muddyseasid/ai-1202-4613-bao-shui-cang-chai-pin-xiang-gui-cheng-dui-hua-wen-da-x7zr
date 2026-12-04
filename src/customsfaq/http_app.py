"""保税仓拆拼箱规程对话问答标准库 ThreadingHTTPServer HTTP API 服务。"""

from __future__ import annotations

import json
import urllib.parse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List, Optional, Tuple

from customsfaq.pipeline import (
    BondedClausePipelineConflictError,
    BondedClausePipelineReceiptForbiddenError,
    BondedClausePipelineStaleReceiptError,
    CustomsQaPipeline,
)

CST_ROUTES: Tuple[Dict[str, str], ...] = (
    {"method": "GET", "path": "/healthz", "summary": "服务健康检查与四维世代快照"},
    {"method": "GET", "path": "/routes", "summary": "列出全部已注册 HTTP 路由"},
    {"method": "GET", "path": "/api/v1/editions", "summary": "查询词典、目录、限制与遥测世代"},
    {"method": "GET", "path": "/api/v1/answers", "summary": "按查询参数执行保税仓拆拼箱规程对话问答"},
    {"method": "POST", "path": "/api/v1/answers", "summary": "按 JSON 请求体执行保税仓拆拼箱规程对话问答"},
    {"method": "GET", "path": "/api/v1/lexicon", "summary": "列出当前词典规则"},
    {"method": "POST", "path": "/api/v1/lexicon", "summary": "新增或更新词典规则并推进世代"},
    {"method": "GET", "path": "/api/v1/catalog", "summary": "列出在线主目录记录"},
    {"method": "POST", "path": "/api/v1/catalog/stage", "summary": "暂存目录变更批次并隔离坏行"},
    {"method": "POST", "path": "/api/v1/catalog/publish", "summary": "按乐观锁签发暂存批次"},
    {"method": "POST", "path": "/api/v1/catalog/restore", "summary": "按乐观锁回滚至历史目录世代"},
    {"method": "POST", "path": "/api/v1/restrictions", "summary": "设置或解除禁售/停权约束"},
    {"method": "POST", "path": "/api/v1/grants", "summary": "更新或撤销会话/文档访问授权"},
    {"method": "POST", "path": "/api/v1/telemetry", "summary": "写入双时点遥测或实验指标读数"},
    {"method": "POST", "path": "/api/v1/breaker/trip", "summary": "手工触发保护熔断"},
    {"method": "POST", "path": "/api/v1/breaker/reset", "summary": "重置保护熔断开关"},
    {"method": "GET", "path": "/api/v1/receipts/<receipt_id>", "summary": "核验历史回执是否仍与在线世代一致"},
    {"method": "POST", "path": "/api/v1/receipts/<receipt_id>/feedback", "summary": "提交绑定回执的业务反馈（陈旧回执返回 409）"},
)


class BondedClauseHttpServer(ThreadingHTTPServer):
    """持有保税仓拆拼箱规程对话问答管道实例的多线程标准库 HTTP 服务器。"""

    allow_reuse_address = True

    def __init__(self, server_address: Tuple[str, int], pipeline: CustomsQaPipeline) -> None:
        self.cst_pipeline = pipeline
        super().__init__(server_address, BondedClauseRequestHandler)


class BondedClauseRequestHandler(BaseHTTPRequestHandler):
    """处理保税仓拆拼箱规程对话问答全部 JSON HTTP 请求并统一映射业务状态码。"""

    server_version = "customsfaq-stdlib/1.0"

    def log_message(self, format: str, *args: Any) -> None:
        return

    def _send_cst_json(self, status: int, body: Dict[str, Any]) -> None:
        raw = json.dumps(body, ensure_ascii=False, indent=2).encode("utf-8")
        self.send_response(int(status))
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("X-Service-Package", "customsfaq")
        self.end_headers()
        self.wfile.write(raw)

    def _read_cst_body(self) -> Dict[str, Any]:
        raw_len = self.headers.get("Content-Length", "0").strip()
        try:
            size = int(raw_len)
        except ValueError as exc:
            raise ValueError("CST_INVALID_CONTENT_LENGTH") from exc
        if size <= 0:
            return {}
        if size > 1_048_576:
            raise ValueError("CST_PAYLOAD_TOO_LARGE")
        blob = self.rfile.read(size)
        try:
            parsed = json.loads(blob.decode("utf-8"))
        except Exception as exc:
            raise ValueError("CST_INVALID_JSON") from exc
        if not isinstance(parsed, dict):
            raise ValueError("CST_BODY_MUST_BE_OBJECT")
        return parsed

    @property
    def _pipe(self) -> CustomsQaPipeline:
        return self.server.cst_pipeline  # type: ignore[attr-defined]

    def do_GET(self) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        route = parsed.path.rstrip("/") or "/"
        qs = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)

        if route == "/healthz":
            status = self._pipe.read_cst_status()
            status["status"] = "ok"
            self._send_cst_json(HTTPStatus.OK, status)
            return

        if route == "/routes":
            self._send_cst_json(
                HTTPStatus.OK,
                {"service": "customsfaq", "routes": list(CST_ROUTES)},
            )
            return

        if route == "/api/v1/editions":
            status = self._pipe.read_cst_status()
            self._send_cst_json(
                HTTPStatus.OK,
                {
                    "service": "customsfaq",
                    "editions": status["editions"],
                    "active_schema": status["active_schema"],
                    "breaker_tripped": status["breaker_tripped"],
                },
            )
            return

        if route == "/api/v1/lexicon":
            self._send_cst_json(
                HTTPStatus.OK,
                {"rules": self._pipe.list_cst_lexicon_rules()},
            )
            return

        if route == "/api/v1/catalog":
            self._send_cst_json(
                HTTPStatus.OK,
                {"clauses": self._pipe.list_cst_catalog_items()},
            )
            return

        if route == "/api/v1/answers":
            q_text = qs.get("q", qs.get("query", [""]))[0]
            at = qs.get("at", ["2026-12-02T10:00:00Z"])[0] or "2026-12-02T10:00:00Z"
            zone = qs.get("zone", qs.get("bonded_zone", [""]))[0]
            user_id = qs.get("user_id", [""])[0] or None
            subject_id = qs.get("subject_id", [""])[0]
            layer = qs.get("layer", [""])[0]
            try:
                limit = max(1, min(20, int(qs.get("limit", ["5"])[0])))
            except ValueError:
                limit = 5
            result = self._pipe.execute_cst_query(
                query_text=q_text,
                at=at,
                zone=zone,
                limit=limit,
                user_id=user_id,
                subject_id=subject_id,
                layer=layer,
            )
            self._send_cst_json(HTTPStatus.OK, result)
            return

        if route.startswith("/api/v1/receipts/"):
            rid = urllib.parse.unquote(route[len("/api/v1/receipts/"):])
            if "/" not in rid and rid:
                actor = (
                    qs.get("user_id", qs.get("actor_user_id", qs.get("actor", [""])))[0]
                    or self.headers.get("X-Actor-User-Id", "")
                ).strip()
                check_at = qs.get("at", [""])[0].strip() or None
                chk = self._pipe.verify_cst_receipt(rid, user_id=actor or None, at=check_at)
                if chk["reason_code"] == "CST_RECEIPT_NOT_FOUND":
                    code = HTTPStatus.NOT_FOUND
                elif chk["valid"]:
                    code = HTTPStatus.OK
                elif chk["reason_code"] == "CST_RECEIPT_OWNER_MISMATCH":
                    code = HTTPStatus.FORBIDDEN
                else:
                    code = HTTPStatus.CONFLICT
                self._send_cst_json(code, chk)
                return

        self._send_cst_json(
            HTTPStatus.NOT_FOUND,
            {"error": "CST_ROUTE_NOT_FOUND", "path": route},
        )

    def do_POST(self) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        route = parsed.path.rstrip("/") or "/"
        try:
            body = self._read_cst_body()
        except ValueError as exc:
            self._send_cst_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return

        at = str(body.get("at", "2026-12-02T10:00:00Z"))
        try:
            if route == "/api/v1/answers":
                hist_raw = body.get("history")
                hist_list: Optional[List[str]] = [str(x) for x in hist_raw] if isinstance(hist_raw, list) else None
                res = self._pipe.execute_cst_query(
                    query_text=str(body.get("query", body.get("text", ""))),
                    at=at,
                    zone=str(body.get("zone", body.get("bonded_zone", ""))),
                    limit=max(1, min(20, int(body.get("limit", 5)))),
                    user_id=str(body["user_id"]) if body.get("user_id") else None,
                    subject_id=str(body.get("subject_id", "")),
                    layer=str(body.get("layer", "")),
                    history=hist_list,
                )
                self._send_cst_json(HTTPStatus.OK, res)
                return

            if route == "/api/v1/lexicon":
                res = self._pipe.upsert_cst_lexicon_rule(body, at=at)
                self._send_cst_json(HTTPStatus.OK, res)
                return

            if route == "/api/v1/catalog/stage":
                rows = body.get("rows", [])
                if not isinstance(rows, list):
                    raise ValueError("CST_ROWS_MUST_BE_LIST")
                res = self._pipe.stage_cst_catalog_batch(
                    batch_id=str(body.get("batch_id", "")),
                    rows=rows,
                    at=at,
                )
                self._send_cst_json(HTTPStatus.OK, res)
                return

            if route == "/api/v1/catalog/publish":
                res = self._pipe.publish_cst_catalog_batch(
                    batch_id=str(body.get("batch_id", "")),
                    expected_generation=int(body.get("expected_generation", 0)),
                    at=at,
                )
                self._send_cst_json(HTTPStatus.OK, res)
                return

            if route == "/api/v1/catalog/restore":
                res = self._pipe.restore_cst_catalog_generation(
                    target_generation=int(body.get("target_generation", 0)),
                    expected_generation=int(body.get("expected_generation", 0)),
                    at=at,
                )
                self._send_cst_json(HTTPStatus.OK, res)
                return

            if route == "/api/v1/restrictions":
                res = self._pipe.set_cst_restriction(body, at=at)
                self._send_cst_json(HTTPStatus.OK, res)
                return

            if route == "/api/v1/grants":
                res = self._pipe.upsert_cst_grant(body, at=at)
                self._send_cst_json(HTTPStatus.OK, res)
                return

            if route == "/api/v1/telemetry":
                res = self._pipe.ingest_cst_telemetry(body, at=at)
                self._send_cst_json(HTTPStatus.OK, res)
                return

            if route == "/api/v1/breaker/trip":
                res = self._pipe.trip_cst_breaker(str(body.get("reason", "CST_MANUAL_TRIP")), at=at)
                self._send_cst_json(HTTPStatus.OK, res)
                return

            if route == "/api/v1/breaker/reset":
                res = self._pipe.reset_cst_breaker(at=at)
                self._send_cst_json(HTTPStatus.OK, res)
                return

            if route.startswith("/api/v1/receipts/") and route.endswith("/feedback"):
                rid = urllib.parse.unquote(route[len("/api/v1/receipts/"):-len("/feedback")])
                actor = str(
                    body.get("user_id", body.get("actor_user_id", ""))
                    or self.headers.get("X-Actor-User-Id", "")
                ).strip() or None
                res = self._pipe.submit_cst_feedback(
                    receipt_id=rid,
                    note=str(body.get("note", "verified")),
                    at=at,
                    user_id=actor,
                )
                self._send_cst_json(HTTPStatus.OK, res)
                return

            self._send_cst_json(
                HTTPStatus.NOT_FOUND,
                {"error": "CST_ROUTE_NOT_FOUND", "path": route},
            )
        except BondedClausePipelineConflictError as exc:
            self._send_cst_json(HTTPStatus.CONFLICT, {"error": str(exc), "conflict": True})
        except BondedClausePipelineReceiptForbiddenError as exc:
            self._send_cst_json(
                HTTPStatus.FORBIDDEN,
                {
                    "error": "CST_RECEIPT_OWNER_FORBIDDEN",
                    "check": exc.cst_check.serialize_cst_check(),
                },
            )
        except BondedClausePipelineStaleReceiptError as exc:
            self._send_cst_json(
                HTTPStatus.CONFLICT,
                {
                    "error": "CST_STALE_RECEIPT",
                    "check": exc.cst_check.serialize_cst_check(),
                },
            )
        except (ValueError, KeyError, TypeError) as exc:
            self._send_cst_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})


def create_cst_http_server(host: str, port: int, pipeline: CustomsQaPipeline) -> BondedClauseHttpServer:
    """构造可立即 serve_forever 或由测试线程托管的 HTTP 服务器实例。"""
    return BondedClauseHttpServer((host, int(port)), pipeline)
