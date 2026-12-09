# 观测栈接入（P1-36 / P0 第 5、6 项）

后端在 `app/core/metrics.py` 暴露 9 个 `t2sql_*` 指标，`/metrics` 每次现查审计 outbox 的积压与最老事件延迟。Trace 通过 OTLP HTTP 推到 collector，再到 Tempo；LLM 调用记录在 Langfuse。

## 1. Prometheus

把 `prometheus.yml` 里的 `insightql` job 合并进现有 Prometheus 配置，或单独起一个：

```bash
docker run -d --name insightql-prometheus \
  -p 19090:9090 \
  -v "$PWD/infra/observability/prometheus.yml:/etc/prometheus/prometheus.yml:ro" \
  prom/prometheus:v2.54.1
```

Windows Docker Desktop 用 `host.docker.internal:8080`；Linux 宿主机改成 `172.17.0.1:8080`。抓取目标就是本机 `uvicorn` 的 `/metrics`，无需额外 exporter。

验证：

```bash
curl -s http://localhost:8080/metrics | findstr t2sql_
curl -s http://localhost:19090/api/v1/targets | findstr insightql
```

## 2. Grafana

导入 `grafana-dashboard.json`，数据源 UID 用 `prometheus`（或导入后改面板数据源）。面板覆盖：请求速率、七步 P95、SQL 执行 P95、Token 速率、越权拒绝、outbox 积压/延迟、评测 EX 与对账差异。

## 3. Tempo / Langfuse

后端 `.env` 配 `OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:24318`（collector 的 OTLP HTTP 端口），重启后 span 进入 Tempo：

```bash
curl -s "http://localhost:3200/api/search?tags=service.name%3Dinsightql&limit=5"
```

当前 7 个 span 名固定为 `t2sql.authz`、`t2sql.schema_link`、`t2sql.prompt_render`、`t2sql.generate`、`t2sql.guard`、`t2sql.exec`、`t2sql.insight`，同时写入 `t2sql_pipeline_step_seconds{step}`。

## 4. 告警口径（docs/03 §8.4）

- `histogram_quantile(0.95, t2sql_pipeline_step_seconds)` 持续 10 分钟 > 4s → P2
- 单用户 5 分钟 `t2sql_authz_deny_total` > 20 → P1（疑似扫描）
- `t2sql_audit_outbox_pending > 5000` 或 `t2sql_audit_relay_lag_seconds > 300` → P1
- `t2sql_audit_reconcile_diff != 0` → P1

## 5. 说明

- 指标标签禁止 `user_id` / `query_id` / `trace_id`（AGENTS.md 红线 10）。
- `t2sql_eval_ex_ratio` 由评测脚本回写；尚无 120 题 gold 集时该序列为空，不伪造数值。
- 外部 Prometheus 属于另一个项目时，只合并 job，不改对方全局配置。