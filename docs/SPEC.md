# 保税仓拆拼箱规程对话问答接口与数据契约规范

## 1. 服务定位

- **包名**：`customsfaq`
- **使用角色**：保税区关务审单专员
- **主业务对象**：保税仓拆拼箱操作规范与海关公告片段
- **主业务结果**：经租户角色权限校验并附逐字引文的规程答复
- **核心指标字段**：`clause_trust_score`（标准单位 `score`，兼容辅助单位 `pct`，换算倍率 `0.01`）
- **业务分区字段**：`bonded_zone`

## 2. SQLite WAL 数据表清单

| 表名 | 角色 | 主键 / 唯一约束 |
| --- | --- | --- |
| `cst_edition_ledger` | 四维世代台账（lexicon/catalog/restriction/telemetry） | `PRIMARY KEY (cst_domain_slot)` |
| `cst_lexicon_rules` | 词典映射与生效时间窗规则 | `PRIMARY KEY (cst_rule_id)` |
| `cst_active_clauses` | 在线主目录记录 | `PRIMARY KEY (clause_id)` |
| `cst_staged_clauses` | 暂存待发布批次（坏行已隔离） | `PRIMARY KEY (cst_batch_id, clause_id)` |
| `cst_catalog_snapshots` | 历史目录世代全量快照 | `PRIMARY KEY (cst_generation)` |
| `cst_restriction_rules` | 禁售/停权独立约束表（不随目录回滚覆盖） | `PRIMARY KEY (clause_id, cst_win_start)` |
| `cst_telemetry_feed` | 双时点（采样/到达）遥测与实验观测流水 | 索引 `(clause_id, cst_sampled_at)` |
| `cst_issued_receipts` | 已签发回执与四维世代摘要台账 | `PRIMARY KEY (cst_receipt_id)` |
| `cst_runtime_state` | 授权凭据、Schema 版本与熔断开关状态 | `PRIMARY KEY (cst_state_key)` |

## 3. HTTP API 端点与状态码

- `GET /healthz` → `200 OK`：返回 WAL 模式、各表计数、四维世代与熔断状态。
- `GET /routes` → `200 OK`：返回全部已注册路由清单。
- `GET /api/v1/editions` → `200 OK`：返回当前四维世代号与有效 Schema。
- `GET|POST /api/v1/answers` → `200 OK`：执行主查询，返回 `cited_passages`、词典解析、可见性决策、召回轨迹、遥测摘要及绑定世代的 `receipt`。
- `POST /api/v1/lexicon` → `200 OK` / `400 Bad Request`：写入或更新词典规则并递增 `lexicon` 世代。
- `POST /api/v1/catalog/stage` → `200 OK`：校验待发布批次，合法行写入暂存表，非法行原样返回至 `rejected`。
- `POST /api/v1/catalog/publish` → `200 OK` / `409 Conflict`：校验 `expected_generation` 乐观锁后签发新世代。
- `POST /api/v1/catalog/restore` → `200 OK` / `409 Conflict`：按历史快照恢复主目录并继续递增目录世代号，保留独立禁售约束。
- `POST /api/v1/restrictions` / `POST /api/v1/grants` / `POST /api/v1/telemetry` → `200 OK`：分别推进 `restriction`（禁售规则）/ `telemetry` 世代。`/grants` 写入 `cst_runtime_state` 中按用户隔离的授权凭据（密级租户、角色与半开授权窗），**不推进四维内容世代**；授权失效（撤权或越窗）在该用户回执核验时按最新凭据判定，爆炸半径仅限回执归属人。
- `GET /api/v1/receipts/<receipt_id>` → `200 OK`（有效） / `403 Forbidden`（核验调用方与回执归属 `owner_user_id` 不一致，可经 `?user_id=`/`?actor=` 或 `X-Actor-User-Id` 声明） / `409 Conflict`（世代已漂移，或归属审单员授权已撤销/超出 `[start,end)` 窗，核验时刻可经 `?at=` 指定） / `404 Not Found`。不带身份的核验保留仅校对四维世代的运维兼容行为。
- `POST /api/v1/receipts/<receipt_id>/feedback` → `200 OK` / `403 Forbidden`（代他人回执反馈） / `409 Conflict`（陈旧回执或授权失效拦截，请求体可带 `user_id`）。

## 4. CLI 子命令约定

- `python3 -m customsfaq init-db [--force]`：建表并幂等装载 `sample_data/baseline_seed.json`。
- `python3 -m customsfaq status`：打印当前数据库状态与四维世代。
- `python3 -m customsfaq ask-customs --query "..." [--at ...] [--zone ...]`：执行单次查询并输出结构化 JSON。
- `python3 -m customsfaq demo-dirty`：一键演示脏查询退化、零结果轨迹与坏行隔离。
- `python3 -m customsfaq stage / publish / restore / verify-receipt / feedback`：直接从终端验证目录发布、回滚与回执防漂移。`verify-receipt` 支持 `--user-id`/`--at` 做归属与授权窗核验，`feedback` 支持 `--user-id`。
- `python3 scripts/audit_lcl_scenario.py`：一键回放“审单员续写拆拼箱”完整动线（多轮指代、混密级过滤、逐字引文、回执归属与撤权隔离），39 项断言全部通过时退出码为 0，并写出 `data/audit_lcl_report.json`。
