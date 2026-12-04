# 拆拼箱审单续写场景核验记录（2026-12-04 轮）

本文件记录审单员「从既有规程问答接着查拆拼箱」的端到端动线、系统行为与证据。
一键复现（纯标准库，零第三方依赖）：

```bash
PYTHONPATH=src python3 scripts/audit_lcl_scenario.py
# 退出码 0 = 39 项断言全部通过；结构化证据写入 data/audit_lcl_report.json
PYTHONPATH=src python3 -m unittest discover -s tests -p "test_*.py" -v
```

回归测试另见 `tests/test_audit_scenario_guards.py`（6 项，覆盖密级过滤、逐字引文、回执归属、
授权窗边界与撤权爆炸半径的 HTTP/管道双层契约）。

## 1. 场景动线与当轮引文

评估时钟统一为 `2026-12-04`，分区 `洋山保税区`（跨区转关步用 `前海保税区`）。
基线种子含 5 条目录：`CST-1301/1302`（customs_broker，clerk/auditor/supervisor）、
`CST-1303`（customs_internal，仅 supervisor，密级内部监管）、`CST-1304`（已废止且有
`REGULATION_REVOKED` 禁售窗）、`CST-1305`（前海，auditor/supervisor）。

| 步骤 | 审单员输入（省略号为实际追问） | 召回/引文结果 | 关键证据 |
| --- | --- | --- | --- |
| S1 承接前轮 | `拼箱掏箱单 拆箱申报时限`，history=`["保税仓拼箱分拨核注清单怎么报"]`，用户 `broker-01`（auditor） | 引 `CST-1301`、`CST-1302`；回执 `SES-F5046BD2DFDF`（owner=broker-01） | 改写命中高优先级词 Q-01（prio 24）→「保税仓拼箱分拨核注清单」；重叠告警 `拼箱掏箱单 Q-01/Q-02`（低优先级 Q-02 指向「一般贸易散货出库单」，被优先级压制） |
| S2 省略作业名追问 | `那溢出件或短少要怎么处理？`，history=`[前轮问法, S1 原句]` | 居首 `CST-1302`，引文为完整原文句；context_carryover 补回 `拼箱掏箱单/拆箱申报时限/保税仓拼箱分拨核注清单怎么报` | 证明丢掉显式作业名时，M1 仍把追问接回拆拼箱作业 |
| S2b 丢前文对照 | 同句，`history=[]` | 仅 `CST-1302` 命中（标签「溢出件」词面足够强），carryover 为空 | 上下文丢弃时本语料仍未答偏，但对话锚定信号消失；S2 的 carry 轨迹是防偏的显式保障 |
| S3 跨区转关 | `跨区转关分拨的铅封核验怎么做？`，zone=`前海保税区` | 唯一引文 `CST-1305`（[0:34] 全句） | 分区通道与角色（auditor 含 1305）同时放行 |
| S4a 混密级探针（无权） | `拼箱分拨 冷链封志 密钥 布控抽检比例`，broker-01 | 仅得授权作业 `CST-1301/1302`；`CST-1303` 决策为 `CST_TENANT_FORBIDDEN`，不进召回、不进引文、不进回执 | 无权条目在检索前即从候选池剔除，不参与 BM25/IDF 与 RRF 排序 |
| S4b 同一探针（授权主管） | 同句，新授权 `internal-sup`（customs_internal/supervisor） | 唯一可见且引文 `CST-1303`（[0:44] 全句）；broker 租户四条全部 `CST_TENANT_FORBIDDEN/REGULATION_REVOKED` | 密级边界按租户+角色+授权窗身份生效，而非关键词屏蔽 |

当轮可用的逐字引文（与 `cited_passages[].citation` 的 `[start:end]` 切片逐字一致，
脚本对每条引文回查目录原文校验）：

- **CST-1301（CUS-LCL-01，洋山）**：「保税仓拼箱分拨核注清单须在集装箱入区后二十四小时内完成电子申报，
  未核放货物不得先行拆箱分拣。」
- **CST-1302（CUS-LCL-02，洋山）**：「拆箱理货发现件数溢出或短少时，仓管员应当在理货完毕两小时内
  提交差异说明并隔离存放待复核。」
- **CST-1305（CUS-TRN-05，前海）**：「跨保税区转关分拨货物须核验电子关锁施封记录并与核注清单毛重逐项一致。」
- **CST-1303（CUS-SEC-03，洋山，内部密级，仅 customs_internal/supervisor）**：
  「海关监管封志核验密钥及布控抽检比例仅限监管科长及以上岗位在专网查阅，严禁向外部货代披露。」
  —— broker-01 的任何回答与回执均不含此条。

## 2. 回执归属、有效期与撤权隔离（S5–S7）

第二位审单员 `broker-02`（customs_broker/auditor，授权窗至 2027-12-31）就 S1 同问取得独立回执
`SES-A6D07AC96D13`（owner=broker-02），与 R1 不撞单（回执种子已加入 owner）。

| 核验/操作 | 调用 | 结果 |
| --- | --- | --- |
| S6a R1 本人有效期内核验 | `GET /receipts/SES-F5046BD2DFDF?user_id=broker-01&at=2026-12-04T09:40Z` | `200` valid，`CST_RECEIPT_VALID` |
| S6b 他人核验 R1 | 同上 `user_id=broker-02` | `403` `CST_RECEIPT_OWNER_MISMATCH` |
| S6c R2 本人核验 | `?user_id=broker-02` | `200` valid |
| S6d 授权窗终点边界 | R1 `at=2026-12-31T00:00:00Z`（半开 `[start,end)` 终点） | `409` `CST_GRANT_EXPIRED` |
| S6e 不带身份运维核验 | `GET /receipts/R1` | `200`（保留仅校对四维世代的旧契约，既有 E2E 测试不破） |
| S7a 撤回 broker-01 | `POST /grants {user_id:broker-01, revoked:true}` | `200`；四维世代仍为 `{lexicon:1,catalog:1,restriction:1,telemetry:1}` |
| S7b 撤权后验 R1 | R1 + broker-01 + `at=10:05` | `409` `CST_GRANT_REVOKED`，`mismatched_slots=[]`（非世代漂移，是授权失效） |
| S7c 撤一人后验 R2 | R2 + broker-02 + `at=10:05` | `200` valid —— 其他审单员旧回执仍可用 |
| S7d 对 R1 反馈 | `POST /receipts/R1/feedback`（broker-01） | `409` 陈旧/失效拦截 |
| S7e 对 R2 反馈 | 同端点（broker-02） | `200`，`feedback_count=1` |
| S7f 撤权后 broker-01 再查询 | `/answers` | `200` 业务响应但 `cited_passages=[]`、`all_masked=true`、`mask_reason=CST_GRANT_REVOKED`，附拒答说明 |
| S7g 撤权后 broker-02 再查询 | `/answers` | 仍引 `CST-1301/1302` |

设计要点：授权凭据按用户存于 `cst_runtime_state`（键 `cst_grant:<user_id>`），
`/grants` 只更新该凭据、不推进四维内容世代；回执核验顺序为
「回执存在 → 四维世代校对 → 调用方归属 → 归属人授权窗/撤权状态」。
因此撤权的失效半径精确到本人回执，不会像全局 `restriction` 世代递增那样连坐其他审单员。
词典/目录/禁售规则/遥测等内容维度变更仍按 TRAP-35/53 让所有绑定旧世代的回执 `409`。

## 3. 本轮修复的接线缺口（相对初始快照）

1. `seed_loader.py`：基线种子把 `passage/tenant/roles` 放在行顶层，旧装载只取 `extra_meta`，
   导致运行时 ACL 读不到密级、引文退化为标题。现并入 `clause_meta_json` 与一代快照。
2. `cst_issued_receipts` 增加 `cst_owner_user_id`（DDL + 旧库 `ALTER TABLE` 迁移）；
   回执 ID 种子加入 owner，避免两审单员同问撞单覆盖。
3. `session_ledger` 核验/反馈支持 `actor_user_id` 与核验时刻 `at`，新增
   `CST_RECEIPT_OWNER_MISMATCH`（HTTP 403）与授权窗/撤权实时判定
   （`CST_GRANT_EXPIRED` / `CST_GRANT_REVOKED`，HTTP 409）。
4. `clearance_acl` 的 `upsert_cst_grant` 不再递增全局 `restriction` 世代；
   HTTP/CLI 回执端点与 `verify-receipt`/`feedback` 子命令贯通身份与时刻参数。
5. 新增 `scripts/audit_lcl_scenario.py` 与 `tests/test_audit_scenario_guards.py`。

验证：`unittest` 56 项全部通过（原 50 + 新增 6），`pytest` 56 passed；
场景脚本 39 项断言全部 PASS；`demo-dirty` 退化路径输出不变。
