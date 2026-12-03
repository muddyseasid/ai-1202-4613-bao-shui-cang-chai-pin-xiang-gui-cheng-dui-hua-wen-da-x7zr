> 本地环境准备见 [RUNNING.md](RUNNING.md)。当前执行环境不提供 Docker，不要先尝试 `docker compose`。

# 保税仓拆拼箱规程对话问答（`customsfaq`）

面向**保税区关务审单专员**的纯 Python 3.11 标准库后端服务，围绕**保税仓拆拼箱操作规范与海关公告片段**提供在线检索、目录暂存发布与回滚、禁售与窗口校验、双时点遥测兼容及回执审计能力，最终输出**经租户角色权限校验并附逐字引文的规程答复**。

## 核心特性

- **零第三方依赖**：全程仅使用 Python 3.11 标准库（`sqlite3`、`http.server.ThreadingHTTPServer`、`dataclasses`、`argparse`、`unittest`），无需联网装包。
- **持久化状态与版本传播**：内置 SQLite WAL 账本与原子 JSON 回执导出，维护 `lexicon`、`catalog`、`restriction`、`telemetry` 四维世代号。
- **双形态交互**：提供结构化 CLI 子命令与 JSON HTTP API，内置 `sample_data/baseline_seed.json` 与 `sample_data/dirty_scenario.json`。

## 模块结构

- **M1 `dialog_rewriter`（多轮指代改写与偏移）**：结合会话历史补全关务省略词并保留原问句字符区间。
- **M2 `clause_corpus`（规程文档增量与修订）**：隔离坏格式条文，支持修订版发布与撤回且单调递增世代。
- **M3 `clearance_acl`（租户密级与授权有效期）**：按租户角色与半开授权窗强过滤文档，全拦截直接拒答。
- **M4 `passage_retriever`（条文片段双路检索）**：在已授权切片上执行 BM25 与章节号通道 RRF 融合。
- **M5 `doc_freshness`（规程修订双时点核对）**：核对修订生效与入库双时点，拦截未生效或已撤销条文。
- **M6 `grounded_synthesizer`（逐字引文答案合成）**：基于授权片段拼接带逐字字符偏移引文的答复，零命中拒答。
- **M7 `session_ledger`（会话引文台账与失效）**：追踪会话引用的文档世代与授权，文档修订或撤权后拒绝续用。

## 快速开始

```bash
# 1. 初始化数据并检查状态
PYTHONPATH=src python3 -m customsfaq init-db
PYTHONPATH=src python3 -m customsfaq status

# 2. 执行常规查询与脏数据退化演示
PYTHONPATH=src python3 -m customsfaq ask-customs --query "拼箱掏箱单 拆箱申报时限" --at "2026-12-02T10:00:00Z"
PYTHONPATH=src python3 -m customsfaq demo-dirty

# 3. 启动 HTTP 服务（默认端口 18252）
PYTHONPATH=src python3 -m customsfaq serve --host 0.0.0.0 --port 18252
```

## 运行测试

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -p "test_*.py" -v
pytest -q
```

## Docker Compose 部署

```bash
docker compose up -d --build
curl -s http://127.0.0.1:18252/healthz
```

更多契约与运维细节请参阅 `docs/SPEC.md`、`docs/DEPTH.md` 与 `docs/RUNBOOK.md`。
