"""OpenTelemetry 初始化与 span / 日志工具（docs/03 §8.2–8.3）。

导出是可选能力：配置了 `OTEL_EXPORTER_OTLP_ENDPOINT` 才挂 OTLP 批量导出，
本地开发不配就只在本进程内采集，不往控制台刷日志。span 名固定七个，
禁止按表名、用户、SQL 指纹动态拼名（高基数会打爆后端索引）。

日志走 OTel Logs → Collector → Loki：body 是脱敏后的消息，`trace_id` 作为
属性随日志一起走（Loki 里是 structured metadata，**不做 label**）。
SDK 1.46 已把 `LoggingHandler` 移出核心包，这里用十几行的适配器代替，
不额外引入 `opentelemetry-instrumentation-logging`。
"""

from __future__ import annotations

import functools
import json
import logging
import time
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from typing import Any, TypeVar

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.trace import Status, StatusCode

from app.core.metrics import observe_step

_SERVICE_NAME = "insightql"
_initialized = False
_log_initialized = False

_LEVEL_TO_SEVERITY = {
    logging.DEBUG: 5,
    logging.INFO: 9,
    logging.WARNING: 13,
    logging.ERROR: 17,
    logging.CRITICAL: 21,
}

_LOG_EXTRA_FIELDS = ("trace_id", "sub", "event", "duration_ms", "error_code")


def _resource(env: str) -> Resource:
    return Resource.create(
        {
            "service.name": _SERVICE_NAME,
            "deployment.environment": env or "local",
        }
    )


def setup_telemetry(
    endpoint: str = "", sample_ratio: float = 1.0, env: str = "local"
) -> None:
    """进程启动时调用一次；重复调用保持幂等。

    OTel SDK 只做头部采样：`sample_ratio` 控制常态采样率，错误链路靠 Collector
    的 tail sampling 保住（`infra/observability/otel-collector.yaml`）。
    """
    global _initialized
    if _initialized:
        return
    from opentelemetry.sdk.trace.sampling import ParentBased, TraceIdRatioBased

    provider = TracerProvider(
        resource=_resource(env),
        sampler=ParentBased(TraceIdRatioBased(max(0.0, min(1.0, sample_ratio)))),
    )
    if endpoint:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

        provider.add_span_processor(
            BatchSpanProcessor(OTLPSpanExporter(endpoint=f"{endpoint.rstrip('/')}/v1/traces"))
        )
    trace.set_tracer_provider(provider)
    _initialized = True


class _OtelLogHandler(logging.Handler):
    """把 logging 记录转成 OTel LogRecord：保留消息、级别、业务字段与 trace 上下文。"""

    def __init__(self, provider: Any) -> None:
        super().__init__()
        self._logger = provider.get_logger(_SERVICE_NAME)

    def emit(self, record: logging.LogRecord) -> None:  # pragma: no cover - 依赖导出端
        try:
            span_context = trace.get_current_span().get_span_context()
            attributes: dict[str, Any] = {
                "log.level": record.levelname,
                "service.name": _SERVICE_NAME,
            }
            if span_context.is_valid:
                attributes["trace_id"] = format(span_context.trace_id, "032x")
                attributes["span_id"] = format(span_context.span_id, "016x")
            for key in _LOG_EXTRA_FIELDS:
                value = getattr(record, key, None)
                if value is not None and key not in attributes:
                    attributes[key] = value
            self._logger.emit(
                severity_text=record.levelname,
                severity_number=_LEVEL_TO_SEVERITY.get(record.levelno, 9),
                body=self.format(record) if self.formatter else record.getMessage(),
                attributes=attributes,
            )
        except Exception:  # noqa: BLE001 - 观测链路故障不能把业务打挂
            return


def setup_logs(endpoint: str, env: str = "local") -> None:
    """挂 OTLP 日志导出：`endpoint` 为空则什么都不做（保持纯本地开发形态）。"""
    global _log_initialized
    if not endpoint or _log_initialized:
        return
    from opentelemetry.exporter.otlp.proto.http.log_exporter import OTLPLogExporter
    from opentelemetry.sdk.logs import LoggerProvider
    from opentelemetry.sdk.logs.export import BatchLogRecordProcessor

    provider = LoggerProvider(resource=_resource(env))
    provider.add_log_record_processor(
        BatchLogRecordProcessor(OTLPLogExporter(endpoint=f"{endpoint.rstrip('/')}/v1/logs"))
    )
    handler = _OtelLogHandler(provider)
    handler.setFormatter(logging.Formatter("%(message)s"))
    from app.core.logging import ScrubFilter

    handler.addFilter(ScrubFilter())
    handler._insightql_otel = True  # type: ignore[attr-defined]
    root = logging.getLogger()
    if any(getattr(item, "_insightql_otel", False) for item in root.handlers):
        return
    root.addHandler(handler)
    _log_initialized = True


def get_tracer() -> trace.Tracer:
    return trace.get_tracer(_SERVICE_NAME)


def current_trace_id() -> str | None:
    """当前 span 的 OTel trace id（32 位十六进制）。

    业务的 `trace_id` 必须和链路里的 trace id 是同一个值：否则用户在页面上看到
    错误码附带的 trace_id，拿去 Tempo / Loki 一搜什么都搜不到。
    """
    span_context = trace.get_current_span().get_span_context()
    if not span_context.is_valid:
        return None
    return format(span_context.trace_id, "032x")


@contextmanager
def span(name: str, **attributes: Any) -> Iterator[trace.Span]:
    """业务 span：异常时自动记录异常并把状态置为 ERROR；正常/异常都记 step 耗时。"""
    started = time.perf_counter()
    try:
        with get_tracer().start_as_current_span(name) as current:
            for key, value in attributes.items():
                if value is not None:
                    current.set_attribute(key, value)
            try:
                yield current
            except Exception as exc:
                current.record_exception(exc)
                current.set_status(Status(StatusCode.ERROR, str(exc)))
                raise
    finally:
        observe_step(name, time.perf_counter() - started)


def mark_error(current: trace.Span, code: str) -> None:
    """业务失败（非异常）也要让 span 可检索：错误码只作属性，不做 span 名。"""
    current.set_attribute("t2sql.error_code", code)
    current.set_status(Status(StatusCode.ERROR, code))


def annotate_llm(
    *,
    provider: str,
    model_name: str,
    tokens_in: int,
    tokens_out: int,
    subject: str,
    session_id: str,
    degraded: bool = False,
    prompt: str | None = None,
    completion: str | None = None,
    reasoning_tokens: int = 0,
) -> None:
    """给当前 span 补 `gen_ai.*` 与 Langfuse 语义字段。

    - `gen_ai.*`：不算就出不了成本，也串不起会话；
    - `langfuse.observation.*`：Langfuse 靠这几个属性把 span 变成
      「generation」并展示 prompt / 补全（Grafana 只看趋势，不看内容）；
    - `llm.prompt_raw`：原文照写，由 Collector 的 `attributes/scrub` 哈希后再落 Tempo，
      这样「Tempo 留指纹、Langfuse 留内容」，各取所需且不泄漏到链路库。
    """
    current = trace.get_current_span()
    if not current.is_recording():
        return
    attributes: dict[str, Any] = {
        "gen_ai.system": provider or "openai",
        "gen_ai.request.model": model_name,
        "gen_ai.usage.input_tokens": tokens_in,
        "gen_ai.usage.output_tokens": tokens_out,
        "user.id": subject,
        "session.id": session_id,
        "langfuse.user.id": subject,
        "langfuse.session.id": session_id,
        "langfuse.observation.type": "generation",
        "langfuse.observation.model.name": model_name,
        "gen_ai.operation.name": "chat",
    }
    if prompt is not None:
        # Langfuse 把这两个属性当 JSON 文档解析：给纯文本会被静默丢弃，内容就丢了
        attributes["langfuse.observation.input"] = json.dumps(
            [{"role": "user", "content": prompt}], ensure_ascii=False
        )
        attributes["llm.prompt_raw"] = prompt
    if completion is not None:
        attributes["langfuse.observation.output"] = json.dumps(completion, ensure_ascii=False)
    if degraded:
        attributes["t2sql.degraded"] = True
    if reasoning_tokens:
        # 推理 token 单独记：它算钱但不产出正文，混在 output_tokens 里看不出是哪一类成本。
        attributes["gen_ai.usage.reasoning_tokens"] = reasoning_tokens
    for key, value in attributes.items():
        current.set_attribute(key, value)


_Fn = TypeVar("_Fn", bound=Callable[..., Awaitable[Any]])


def traced(name: str) -> Callable[[_Fn], _Fn]:
    """给编排节点加固定 span；节点把状态推进到 failed/denied 时标记为错误。"""

    def decorator(func: _Fn) -> _Fn:
        @functools.wraps(func)
        async def wrapper(*args: Any, **kwargs: Any) -> Any:
            with span(name) as current:
                result = await func(*args, **kwargs)
                owner = args[0] if args else None
                ctx = getattr(owner, "_ctx", None)
                state = getattr(getattr(ctx, "state", None), "value", "")
                if state in {"failed", "denied"}:
                    mark_error(current, getattr(ctx, "error_code", None) or state)
                return result

        return wrapper  # type: ignore[return-value]

    return decorator