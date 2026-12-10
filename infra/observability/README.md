# 观测栈接入（W11 P2-19 / P2-20 / P2-21 / P2-22）

四路信号各管一件事，互不替代：

| 信号 | 落点 | 端口（本机） | 能回答什么 |
| --- | --- | --- | --- |
| Trace / Span | Tempo | 3201 | 一次问数慢在哪一步 |
| 日志 | Loki | 13101 | 同一 `trace_id` 上发生了什么 |
| 指标 | Prometheus | 19091 | 趋势、告警、SLO |
| LLM 调用 | Langfuse | 3011 | Prompt、补全、token 与成本 |

Collector 进 24327（gRPC）/ 24328（HTTP）、自指标 28889；Grafana 在 3010。

## 1. 启动

```bash
cd infra/observability
docker compose up -d --wait      # 项目名 insightql-observability，与业务容器分开
docker compose ps                 # 12 个容器全 Up 才算起来
```

业务侧只需一个环境变量：

```bash
# backend/insightql/.env
OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:24328
```

业务端口 8080/8081，观测端口整体错开，不与本机另一套观测栈抢 3000/3200/9090。

## 2. Collector 的三个要点

1. **两条 trace 管线用不同的脱敏规则**：`traces/tempo` 走 `attributes/scrub_tempo`（`llm.prompt_raw` 哈希 + 删除 `langfuse.observation.input/output`），`traces/langfuse` 保留原文——Tempo 只留指纹，Langfuse 留内容。
2. **`tail_sampling.decision_wait` 必须大于一次问数耗时**（现为 30s）。取 10s 会让决策先落地，之后到达的业务 span 被丢弃，Tempo 里只剩 `t2sql.http`。
3. **Authorization 头与结果集不进任何一路**：日志只记行数、列名、SQL 指纹。

## 3. 指标与告警

`/metrics` 暴露 10 个 `t2sql_*` 指标（口径以 `/api/v1/observability/config` 为准，页面只展示）：

`t2sql_ask_total`、`t2sql_ask_seconds`、`t2sql_pipeline_step_seconds`、`t2sql_sql_exec_seconds`、`t2sql_llm_tokens_total`、`t2sql_authz_deny_total`、`t2sql_eval_ex_ratio`、`t2sql_audit_outbox_pending`、`t2sql_audit_relay_lag_seconds`、`t2sql_audit_reconcile_diff`。

4 条告警在 `rules/t2sql-alerts.yml`：

- `histogram_quantile(0.95, t2sql_pipeline_step_seconds)` 持续 10 分钟 > 4s → P2
- 5 分钟 `t2sql_authz_deny_total` > 20 → P1（疑似扫描）
- `t2sql_audit_outbox_pending > 5000` 或 `t2sql_audit_relay_lag_seconds > 300` → P1
- `t2sql_audit_reconcile_diff != 0` → P1

**触发验证不进线上**：4 条规则都用 `tests/t2sql-alerts.test.yml` 做单测，构造序列证明「阈值到了就会响」。单测文件放在 `tests/`、不进 `rules/`——`prometheus.yml` 用 `/etc/prometheus/rules/*.yml` 通配加载规则，测试文件的顶层是 `rule_files`/`tests` 而非 `groups`，放进去会让 Prometheus 启动失败：

```bash
docker exec insightql-prometheus promtool test rules /etc/prometheus/tests/t2sql-alerts.test.yml
# SUCCESS
```

## 4. Grafana 三张盘

Provisioning 自动加载（无需手工导入）：

- `t2sql-business` 业务大盘：请求量与成功率、端到端 P95、token 速率、EX、SQL 执行 P95；
- `t2sql-pipeline` 流水线：7 步 P95、步间落差、热力图、Tempo 服务图；
- `t2sql-security` 安全与审计：越权拒绝、outbox 积压、relay 延迟、每日对账差异、当前告警。

面板 SQL 全绿可以用脚本验收（不打开浏览器也能查）：

```bash
python scripts/dev/w11-grafana-check.py     # 16 条查询逐条跑 /api/ds/query，结果写 docs/eval/w11-grafana.json
```

## 5. Langfuse（v4 events_only）

- 项目：org `insightql` / project `text2sql`；public `pk-lf-insightql-local`。
- 读接口只有 `/api/public/v2/observations`；`/api/public/traces*`、`/api/public/observations`（v1）、`/api/public/sessions` 在 events_only 部署下全部 404，**不要按 v2 文档写脚本**。
- v2 读接口的投影里也没有 `input/output/model`：要取证内容只能查 ClickHouse `default.events_core`（`w11-observability-check.py` 就是这么做的）。
- `input` 必须是 JSON 文档（`[{"role":"user","content":...}]`），纯文本会被静默丢弃。

## 6. 一次性的端到端举证

```bash
backend/insightql/.venv/Scripts/python.exe scripts/dev/w11-observability-check.py
# 报告 → docs/eval/w11-observability.json
```

检查项：提问拿到终态 → Tempo 9 个 span 齐全 → `llm.prompt_raw` 是 64 位 hex 且 Tempo 无内容泄漏 → Loki 能按 `trace_id` 捞到日志 → Langfuse 有 GENERATION 且带 input/output → 10 个指标有 series → 4 条告警 health=ok。

## 7. 说明

- 指标标签禁止 `user_id` / `query_id` / `trace_id`（AGENTS.md 红线 10）。
- `t2sql_eval_ex_ratio` 由评测批次结束时回写（`eval_service._execute`），只在跑过批次后才有 series；不伪造数值。
- `t2sql_authz_deny_total` 只在真实越权终态（`status=denied`）自增；被 Guard 拦下后修复失败的走 `failed`，不计入本指标。
- 审计日志不在观测栈：审计进 PostgreSQL（append-only + 哈希链 + 180 天），观测栈只看审计链路的健康度。