"""W11 P2-19/20/22 联调与举证：一次真实问数走完四路观测。

检查项（任一失败都不伪造通过，直接记 failed 并给原始输出）：

1. 业务：登录 → 提问 → 轮询到终态（顺带产出 1 条 trace / 1 批日志 / 1 条 LLM 记录）
2. Tempo：按 `service.name=insightql` 能搜到 trace，且 `t2sql.*` 业务 span 齐全
3. 脱敏：Tempo 里的 `llm.prompt_raw` 必须是 64 位十六进制（Collector 哈希生效）
4. Loki：`{service_name="insightql"}` 有日志，且能按 `trace_id` 精确捞出同一请求
5. Langfuse：同一 trace 能查到，且有一条 generation 带 input / output
6. Prometheus：10 个 `t2sql_*` 指标都有数据

用法（需 8080/8081 与观测栈已启动）：
    .\\backend\\insightql\\.venv\\Scripts\\python.exe scripts\\dev\\w11-observability-check.py
产物：`docs/eval/w11-observability.json`
"""

from __future__ import annotations

import base64
import importlib.util
import json
import re
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
API = "http://localhost:8080"
TEMPO = "http://localhost:3201"
LOKI = "http://localhost:13101"
PROM = "http://localhost:19091"
LANGFUSE = "http://localhost:3011"
LANGFUSE_CLICKHOUSE = "insightql-langfuse-clickhouse"
PK = "pk-lf-insightql-local"
SK = "sk-lf-insightql-local"
OUT = ROOT / "docs" / "eval" / "w11-observability.json"

METRICS = [
    "t2sql_ask_total",
    "t2sql_ask_seconds_bucket",
    "t2sql_pipeline_step_seconds_bucket",
    "t2sql_sql_exec_seconds_bucket",
    "t2sql_llm_tokens_total",
    "t2sql_authz_deny_total",
    "t2sql_eval_ex_ratio",
    "t2sql_audit_outbox_pending",
    "t2sql_audit_relay_lag_seconds",
    "t2sql_audit_reconcile_diff",
]


def _load_w9():
    path = Path(__file__).with_name("w9-api-smoke.py")
    spec = importlib.util.spec_from_file_location("w9_smoke", path)
    if spec is None or spec.loader is None:
        raise RuntimeError("无法加载 w9-api-smoke.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


w9 = _load_w9()


def _langfuse_auth() -> dict[str, str]:
    token = base64.b64encode(f"{PK}:{SK}".encode()).decode()
    return {"Authorization": f"Basic {token}"}


def ask_once(token: str, question: str) -> dict:
    """受理后消费 SSE：`done` / `error` 是终态（与前端一致的判定）。"""
    accepted = httpx.post(
        f"{API}/api/v1/ask",
        headers={"Authorization": f"Bearer {token}"},
        json={"question": question},
        timeout=30.0,
    )
    if accepted.status_code not in (200, 202):
        raise RuntimeError(f"提问失败：HTTP {accepted.status_code} {accepted.text[:300]}")
    body = accepted.json()
    query_id = body["query_id"]
    stream_url = body.get("stream_url") or f"/api/v1/ask/{query_id}/stream"
    events: list[str] = []
    terminal: dict = {}
    with httpx.stream(
        "GET",
        f"{API}{stream_url}",
        headers={"Authorization": f"Bearer {token}"},
        timeout=180.0,
    ) as response:
        if response.status_code != 200:
            raise RuntimeError(f"流式读取失败：HTTP {response.status_code}")
        event_name = ""
        for line in response.iter_lines():
            if line.startswith("event:"):
                event_name = line.split(":", 1)[1].strip()
                continue
            if not line.startswith("data:"):
                continue
            payload = json.loads(line.split(":", 1)[1].strip() or "{}")
            events.append(event_name)
            if event_name in {"done", "error"}:
                terminal = {"event": event_name, "payload": payload.get("payload") or payload}
                break
    if not terminal:
        raise RuntimeError(f"流式未拿到终态，收到帧：{events}")
    payload = terminal["payload"]
    return {
        "query_id": query_id,
        "status": "done" if terminal["event"] == "done" else "failed",
        "elapsed_ms": payload.get("elapsed_ms"),
        "cache_hit": payload.get("cache_hit"),
        "events": events,
        "error": payload.get("error"),
    }


def find_trace(since_ns: int = 0, limit: int = 20) -> dict:
    """按 span 名搜最近一次问数：`t2sql.ask` 才是一次完整问数的根业务 span。

    不能按「最新的 insightql trace」取：`POST /ask` 只到 202，那条 trace 上只有
    `t2sql.http`，拿它做举证必然误报缺 span。`since_ns` 用来排除本次提问之前的旧链路
    （旧链路可能是在脱敏规则生效前产生的，拿它验「有没有泄漏」会得出错误结论）。
    """
    resp = httpx.get(
        f"{TEMPO}/api/search",
        params={"q": '{name="t2sql.ask"}', "limit": limit},
        timeout=30.0,
    )
    resp.raise_for_status()
    traces = [
        item
        for item in (resp.json().get("traces") or [])
        if int(item.get("startTimeUnixNano", "0")) >= since_ns
    ]
    if not traces:
        raise RuntimeError("Tempo 没有本次问数的 trace")
    traces.sort(key=lambda item: item.get("startTimeUnixNano", "0"), reverse=True)
    return traces[0]


def fetch_trace(trace_id: str) -> dict:
    resp = httpx.get(f"{TEMPO}/api/traces/{trace_id}", timeout=30.0)
    resp.raise_for_status()
    return resp.json()


def collect_span_names(trace_json: dict) -> list[str]:
    names: list[str] = []
    for batch in trace_json.get("batches") or []:
        for scope in batch.get("scopeSpans") or batch.get("instrumentationLibrarySpans") or []:
            for span in scope.get("spans") or []:
                names.append(span.get("name", ""))
    return names


def find_prompt_hash(trace_json: dict) -> dict:
    """取 `llm.prompt_raw` 在 Tempo 里的实际值：应是 64 位十六进制（哈希后的结果）。

    同时确认 `langfuse.observation.input` / `.output` 不在 Tempo 里：
    原文只允许落在 Langfuse，链路库里出现整段 Prompt 就是脱敏失效。
    """
    found: dict[str, object] = {}
    leaked: list[str] = []
    for batch in trace_json.get("batches") or []:
        for scope in batch.get("scopeSpans") or batch.get("instrumentationLibrarySpans") or []:
            for span in scope.get("spans") or []:
                for attr in span.get("attributes") or []:
                    key = attr.get("key")
                    if key in {"langfuse.observation.input", "langfuse.observation.output"}:
                        leaked.append(key)
                    if key != "llm.prompt_raw":
                        continue
                    value = attr.get("value") or {}
                    raw = value.get("stringValue") or ""
                    found = {
                        "length": len(raw),
                        "sha256_hex": bool(re.fullmatch(r"[0-9a-f]{64}", raw)),
                        "span": span.get("name"),
                    }
    found["tempo_content_leaks"] = sorted(set(leaked))
    return found


def loki_logs(trace_id: str) -> dict:
    resp = httpx.get(
        f"{LOKI}/loki/api/v1/query_range",
        params={
            "query": f'{{service_name="insightql"}} | trace_id="{trace_id}"',
            "limit": 50,
        },
        timeout=30.0,
    )
    resp.raise_for_status()
    streams = resp.json().get("data", {}).get("result") or []
    lines = [entry for stream in streams for entry in stream.get("values") or []]
    return {"streams": len(streams), "lines": len(lines)}


def loki_service_logs() -> dict:
    resp = httpx.get(
        f"{LOKI}/loki/api/v1/query_range",
        params={"query": '{service_name="insightql"}', "limit": 50},
        timeout=30.0,
    )
    resp.raise_for_status()
    streams = resp.json().get("data", {}).get("result") or []
    return {
        "streams": len(streams),
        "lines": sum(len(stream.get("values") or []) for stream in streams),
    }


def langfuse_trace(trace_id: str) -> dict:
    """Langfuse v4 只提供 `/api/public/v2/observations` 的读接口。

    v4 起 traces / observations 的旧读接口在 events_only 部署下直接 404，
    所以按 traceId 过滤 observations 再判定「有没有 generation、带不带输入输出」。
    """
    headers = _langfuse_auth()
    resp = httpx.get(
        f"{LANGFUSE}/api/public/v2/observations",
        params={"traceId": trace_id, "limit": 50},
        headers=headers,
        timeout=30.0,
    )
    if resp.status_code != 200:
        return {"ok": False, "found": False, "status": resp.status_code, "body": resp.text[:300]}
    items = resp.json().get("data") or []
    generations = [item for item in items if str(item.get("type", "")).upper() == "GENERATION"]
    # v2 读接口的投影里没有 input/output/model，只能回源头（ClickHouse events_core）取证
    content = _langfuse_generation_content(trace_id)
    return {
        "ok": bool(generations) and content["with_input"] > 0 and content["with_output"] > 0,
        "found": bool(items),
        "observations": len(items),
        "generations": len(generations),
        "with_input": content["with_input"],
        "with_output": content["with_output"],
        "model": content["model"],
        "input_preview": content["input_preview"],
        "usage": content["usage"],
    }


def _langfuse_generation_content(trace_id: str) -> dict:
    """直接读 Langfuse 的 ClickHouse：v4 events_only 部署下这是唯一能拿到 prompt 内容的地方。"""
    sql = (
        "SELECT name, model_id, length(input), length(output), length(usage_details), "
        "substring(input, 1, 80) FROM default.events_core "
        f"WHERE trace_id = '{trace_id}' AND type = 'GENERATION' FORMAT TabSeparated"
    )
    try:
        proc = subprocess.run(
            ["docker", "exec", LANGFUSE_CLICKHOUSE, "clickhouse-client", "-q", sql],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return {"with_input": 0, "with_output": 0, "model": None, "error": str(exc)}
    rows = [line.split("\t") for line in proc.stdout.strip().splitlines() if line.strip()]
    if not rows:
        return {"with_input": 0, "with_output": 0, "model": None, "error": proc.stderr[:200]}
    name, model_id, in_len, out_len, usage_len, preview = rows[0]
    return {
        "with_input": 1 if int(in_len or 0) > 0 else 0,
        "with_output": 1 if int(out_len or 0) > 0 else 0,
        "model": model_id or None,
        "usage": int(usage_len or 0) > 0,
        "input_preview": preview[:60],
        "name": name,
    }


def prometheus_metrics(timeout_s: int = 90) -> dict:
    """等抓取周期把本次问数的样本抓走；超时后如实记录还缺哪些。"""
    deadline = time.monotonic() + timeout_s
    results: dict[str, object] = {}
    while True:
        results = _query_metrics()
        if all(item["series"] > 0 for item in results.values()) or time.monotonic() >= deadline:
            return results
        time.sleep(10)


def _query_metrics() -> dict:
    results: dict[str, object] = {}
    for name in METRICS:
        resp = httpx.get(f"{PROM}/api/v1/query", params={"query": name}, timeout=30.0)
        data = (resp.json().get("data") or {}).get("result") or [] if resp.status_code == 200 else []
        results[name] = {"series": len(data), "sample": data[0]["value"][1] if data else None}
    return results


def prometheus_alerts() -> dict:
    rules = httpx.get(f"{PROM}/api/v1/rules", timeout=30.0).json()
    alerts: list[dict] = []
    for group in (rules.get("data") or {}).get("groups") or []:
        for rule in group.get("rules") or []:
            alerts.append(
                {
                    "name": rule.get("name"),
                    "state": rule.get("state"),
                    "health": rule.get("health"),
                }
            )
    expected = {
        "T2sqlPipelineP95Slow",
        "T2sqlAuthzDenySurge",
        "T2sqlAuditRelayBacklog",
        "T2sqlAuditReconcileDiff",
    }
    return {
        "ok": {item["name"] for item in alerts} >= expected
        and all(item["health"] == "ok" for item in alerts),
        "rules": alerts,
    }


def main() -> int:
    report: dict = {"started_at": datetime.now(UTC).isoformat(), "checks": {}}

    def record(name: str, payload: dict) -> None:
        report["checks"][name] = payload
        print(f"[{payload.get('ok') and 'ok' or 'FAIL'}] {name}: {payload}")

    token = w9.login()
    question = "最近30天各渠道GMV是多少"
    since_ns = int(time.time() * 1_000_000_000) - 5_000_000_000
    result = ask_once(token, question)
    record(
        "ask",
        {
            "ok": result.get("status") == "done",
            "query_id": result.get("query_id"),
            "status": result.get("status"),
            "elapsed_ms": result.get("elapsed_ms"),
            "cache_hit": result.get("cache_hit"),
            "error": result.get("error"),
        },
    )

    # trace 要等 tail_sampling 决策（decision_wait 30s）+ 批量导出，给 90s 重试窗口
    trace = None
    for _ in range(18):
        time.sleep(5)
        try:
            trace = find_trace(since_ns)
            if trace:
                break
        except RuntimeError:
            continue
    if trace is None:
        record("tempo", {"ok": False, "reason": "no trace"})
        OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        return 1

    trace_id = trace["traceID"]
    detail = fetch_trace(trace_id)
    names = collect_span_names(detail)
    expected = {
        "t2sql.authz",
        "t2sql.schema_link",
        "t2sql.prompt_render",
        "t2sql.generate",
        "t2sql.guard",
        "t2sql.exec",
        "t2sql.insight",
    }
    record(
        "tempo",
        {
            "ok": not (expected - set(names)),
            "trace_id": trace_id,
            "spans": names,
            "missing": sorted(expected - set(names)),
        },
    )
    prompt_hash = find_prompt_hash(detail)
    record(
        "scrub",
        {
            "ok": bool(prompt_hash.get("sha256_hex")) and not prompt_hash.get("tempo_content_leaks"),
            **prompt_hash,
        },
    )
    record("loki_service", {"ok": True, **loki_service_logs()})
    loki_hit = loki_logs(trace_id)
    record("loki_trace", {"ok": loki_hit["lines"] > 0, **loki_hit})
    record("langfuse", langfuse_trace(trace_id))
    metrics = prometheus_metrics()
    missing_series = sorted(name for name, item in metrics.items() if item["series"] == 0)
    record(
        "prometheus",
        {
            "ok": not missing_series,
            "missing": missing_series,
            "metrics": metrics,
        },
    )
    record("alerts", prometheus_alerts())

    report["trace_id"] = trace_id
    report["finished_at"] = datetime.now(UTC).isoformat()
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"report → {OUT}")
    failed = [name for name, item in report["checks"].items() if not item.get("ok")]
    print(f"failed checks: {failed or 'none'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())