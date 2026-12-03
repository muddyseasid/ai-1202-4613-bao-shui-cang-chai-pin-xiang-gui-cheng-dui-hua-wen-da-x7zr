# 保税仓拆拼箱规程对话问答架构与工程深度登记

- **所属领域**：AI/ML — 搜索与推荐（对话检索 RAG 与文档权限-版本失效）
- **服务角色**：面向保税区关务审单专员，承接保税仓拆拼箱操作规范与海关公告片段并输出经租户角色权限校验并附逐字引文的规程答复
- **运行依赖**：Python 3.11 纯标准库（零第三方依赖），持久化基于 SQLite WAL 与原子 JSON 导出
- **跨模块版本传播**：词典（lexicon）、目录（catalog）、限制/授权（restriction）、遥测（telemetry）四维世代号经 SQLite 台账单调推进，并在回执核验与反馈提交时严格校对

## 功能模块

| 编号 | 模块名称 | 职责摘要 | 核心文件 | 验证测试 |
| --- | --- | --- | --- | --- |
| M1 | 多轮指代改写与偏移 | 结合会话历史补全关务省略词并保留原问句字符区间。 | `src/customsfaq/dialog_rewriter/contracts.py`, `src/customsfaq/dialog_rewriter/turn_resolver.py`, `src/customsfaq/dialog_rewriter/service.py` | `tests/test_dialog_rewriter.py` |
| M2 | 规程文档增量与修订 | 隔离坏格式条文，支持修订版发布与撤回且单调递增世代。 | `src/customsfaq/clause_corpus/contracts.py`, `src/customsfaq/clause_corpus/doc_editions.py`, `src/customsfaq/clause_corpus/service.py` | `tests/test_clause_corpus.py` |
| M3 | 租户密级与授权有效期 | 按租户角色与半开授权窗强过滤文档，全拦截直接拒答。 | `src/customsfaq/clearance_acl/contracts.py`, `src/customsfaq/clearance_acl/tenant_guard.py`, `src/customsfaq/clearance_acl/service.py` | `tests/test_clearance_acl.py` |
| M4 | 条文片段双路检索 | 在已授权切片上执行 BM25 与章节号通道 RRF 融合。 | `src/customsfaq/passage_retriever/contracts.py`, `src/customsfaq/passage_retriever/chunk_index.py`, `src/customsfaq/passage_retriever/service.py` | `tests/test_passage_retriever.py` |
| M5 | 规程修订双时点核对 | 核对修订生效与入库双时点，拦截未生效或已撤销条文。 | `src/customsfaq/doc_freshness/contracts.py`, `src/customsfaq/doc_freshness/revision_feed.py`, `src/customsfaq/doc_freshness/service.py` | `tests/test_doc_freshness.py` |
| M6 | 逐字引文答案合成 | 基于授权片段拼接带逐字字符偏移引文的答复，零命中拒答。 | `src/customsfaq/grounded_synthesizer/contracts.py`, `src/customsfaq/grounded_synthesizer/citation_builder.py`, `src/customsfaq/grounded_synthesizer/service.py` | `tests/test_grounded_synthesizer.py` |
| M7 | 会话引文台账与失效 | 追踪会话引用的文档世代与授权，文档修订或撤权后拒绝续用。 | `src/customsfaq/session_ledger/contracts.py`, `src/customsfaq/session_ledger/qa_invalidation.py`, `src/customsfaq/session_ledger/service.py` | `tests/test_session_ledger.py` |

## 深度陷阱登记表

| 陷阱编号 | 业务边界与故障场景 | 处理位置 | 验证测试 |
| --- | --- | --- | --- |
| TRAP-19 | 禁售与授权有效窗口严格按左闭右开 [start, end) 判定，起止边界不误放也不误杀 | `src/customsfaq/clearance_acl/tenant_guard.py` | `tests/test_clearance_acl.py::TestBondedClauseRestriction::test_half_open_window_boundary` |
| TRAP-23 | 目录发布与回滚校验预期世代号（乐观锁），冲突返回冲突异常，回滚时世代继续单调递增 | `src/customsfaq/clause_corpus/service.py` | `tests/test_clause_corpus.py::TestBondedClauseCatalog::test_optimistic_lock_and_monotonic_restore` |
| TRAP-25 | 输入含全角字符或 Unicode 组合音标时先做规范化匹配，并精确回溯原始字符偏移区间 | `src/customsfaq/dialog_rewriter/turn_resolver.py` | `tests/test_dialog_rewriter.py::TestBondedClauseLexicon::test_unicode_nfkc_preserves_char_spans` |
| TRAP-26 | 回执与审计快照经临时文件刷盘后原子替换写入，服务重启后可完整回读状态 | `src/customsfaq/session_ledger/qa_invalidation.py` | `tests/test_session_ledger.py::TestBondedClauseAudit::test_atomic_receipt_export_and_reload` |
| TRAP-35 | 回执绑定词典/目录/限制/遥测四维世代摘要，任一上游变更后沿用旧回执立即拦截 | `src/customsfaq/session_ledger/service.py` | `tests/test_session_ledger.py::TestBondedClauseAudit::test_stale_receipt_rejected_after_mutation` |
| TRAP-42 | 结合词条倒排与代码编码双路召回并采用倒数秩融合（RRF）生成稳定候选集 | `src/customsfaq/passage_retriever/chunk_index.py` | `tests/test_passage_retriever.py::TestBondedClauseRecall::test_dual_channel_rrf_fusion` |
| TRAP-43 | 禁售/停权规则独立于目录快照持久化，目录回滚至旧世代后不会复活已禁售项 | `src/customsfaq/clearance_acl/service.py` | `tests/test_clearance_acl.py::TestBondedClauseRestriction::test_restriction_survives_catalog_restore` |
| TRAP-45 | 严格匹配无命中时按预设层级记录放宽轨迹或返回明确零结果/拒答状态码 | `src/customsfaq/passage_retriever/chunk_index.py` | `tests/test_passage_retriever.py::TestBondedClauseRecall::test_zero_result_or_relaxation_trace` |
| TRAP-50 | 监测实验分组流量配比偏斜（SRM）及异常失败率，超阈值立即触发护栏告警与熔断 | `src/customsfaq/doc_freshness/revision_feed.py` | `tests/test_doc_freshness.py::TestBondedClauseTelemetry::test_srm_guardrail_breach_detection` |
| TRAP-53 | 上游词典、目录、禁售或遥测任一变更均推进对应世代位并向回执与审计模块实时传播 | `src/customsfaq/session_ledger/service.py` | `tests/test_session_ledger.py::TestBondedClauseAudit::test_edition_vector_propagation` |
| TRAP-54 | 脏查询、空白字符或过期凭据进入请求链时优雅退化并返回清晰可观测状态，不崩溃 | `src/customsfaq/dialog_rewriter/service.py` | `tests/test_dialog_rewriter.py::TestBondedClauseLexicon::test_dirty_query_graceful_degradation` |
