"""Prometheus 指标定义（docs/03 §8.4）。

标签只允许低基数维度：`status` / `datasource` / `step` / `reason` / `model`，
禁止 `user_id`、`query_id`、`trace_id`（红线 10）。指标名与标签是观测契约，
新增或改名必须同步 `docs/03` 与看板。
"""

from __future__ import annotations

from prometheus_client import Counter, Gauge, Histogram

ASK_TOTAL = Counter(
    "t2sql_ask_total",
    "问数请求终态计数",
    ["status", "datasource"],
)

PIPELINE_STEP_SECONDS = Histogram(
    "t2sql_pipeline_step_seconds",
    "七步流水线单步耗时",
    ["step"],
    buckets=(0.01, 0.05, 0.1, 0.25, 0.5, 1, 2, 4, 8, 15, 30),
)

#: 端到端耗时（第 10 个指标）：一次问数从进来到终态的墙钟时间。
#: 只有它才能直接回答「P95 ≤ 4s」这个 SLO；把七个 step 的 P95 拼起来不等于端到端 P95。
ASK_SECONDS = Histogram(
    "t2sql_ask_seconds",
    "一次问数的端到端耗时",
    ["status"],
    buckets=(0.1, 0.25, 0.5, 1, 2, 3, 4, 6, 8, 12, 20, 30, 60),
)

SQL_EXEC_SECONDS = Histogram(
    "t2sql_sql_exec_seconds",
    "只读 SQL 执行耗时",
    ["datasource"],
    buckets=(0.01, 0.05, 0.1, 0.25, 0.5, 1, 2, 4, 8, 15, 30),
)

AUTHZ_DENY_TOTAL = Counter(
    "t2sql_authz_deny_total",
    "权限拒绝次数",
    ["reason", "app"],
)

LLM_TOKENS_TOTAL = Counter(
    "t2sql_llm_tokens_total",
    "LLM token 消耗",
    ["model", "direction"],
)

AUDIT_OUTBOX_PENDING = Gauge(
    "t2sql_audit_outbox_pending",
    "平台审计 outbox 待投递条数",
)

EVAL_EX_RATIO = Gauge(
    "t2sql_eval_ex_ratio",
    "评测执行准确率",
    ["dataset"],
)

AUDIT_RELAY_LAG_SECONDS = Gauge(
    "t2sql_audit_relay_lag_seconds",
    "最老待投递审计事件的积压秒数",
)

AUDIT_RECONCILE_DIFF = Gauge(
    "t2sql_audit_reconcile_diff",
    "每日审计对账差异条数",
)

_STEPS = frozenset(
    {"authz", "schema_link", "prompt_render", "generate", "guard", "exec", "insight"}
)


def observe_step(raw_name: str, seconds: float) -> None:
    """span 名转 step 标签；只接受七个固定值，其他名字直接丢弃。"""
    step = raw_name.removeprefix("t2sql.")
    if step in _STEPS:
        PIPELINE_STEP_SECONDS.labels(step=step).observe(max(seconds, 0.0))


def observe_sql_exec(datasource: str | None, seconds: float) -> None:
    SQL_EXEC_SECONDS.labels(datasource=datasource or "unknown").observe(max(seconds, 0.0))


def record_ask(status: str, datasource: str | None) -> None:
    ASK_TOTAL.labels(status=status or "unknown", datasource=datasource or "unknown").inc()


def record_ask_duration(seconds: float, status: str) -> None:
    """终态时才记一次端到端耗时；中途失败也记，否则 P95 只统计「成功的慢」。"""
    ASK_SECONDS.labels(status=status or "unknown").observe(max(seconds, 0.0))


def record_deny(reason: str) -> None:
    AUTHZ_DENY_TOTAL.labels(reason=reason or "unknown", app="text2sql").inc()


def record_tokens(model: str | None, tokens_in: int | None, tokens_out: int | None) -> None:
    if model and tokens_in and tokens_in > 0:
        LLM_TOKENS_TOTAL.labels(model=model, direction="input").inc(tokens_in)
    if model and tokens_out and tokens_out > 0:
        LLM_TOKENS_TOTAL.labels(model=model, direction="output").inc(tokens_out)


def set_audit_pending(count: int) -> None:
    AUDIT_OUTBOX_PENDING.set(max(count, 0))


def set_audit_relay_lag(seconds: float) -> None:
    AUDIT_RELAY_LAG_SECONDS.set(max(seconds, 0.0))


def set_audit_reconcile_diff(count: int) -> None:
    AUDIT_RECONCILE_DIFF.set(count)


def set_eval_ex_ratio(dataset: str, ratio: float) -> None:
    EVAL_EX_RATIO.labels(dataset=dataset or "unknown").set(min(max(ratio, 0.0), 1.0))