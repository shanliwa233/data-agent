"""OpenTelemetry 初始化与 span 工具（docs/03 §8.3 的 7 个固定 span）。

导出是可选能力：配置了 `OTEL_EXPORTER_OTLP_ENDPOINT` 才挂 OTLP 批量导出，
本地开发不配就只在本进程内采集，不往控制台刷日志。span 名固定七个，
禁止按表名、用户、SQL 指纹动态拼名（高基数会打爆后端索引）。
"""

from __future__ import annotations

import functools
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


def setup_telemetry(endpoint: str = "") -> None:
    """进程启动时调用一次；重复调用保持幂等。"""
    global _initialized
    if _initialized:
        return
    provider = TracerProvider(resource=Resource.create({"service.name": _SERVICE_NAME}))
    if endpoint:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

        provider.add_span_processor(
            BatchSpanProcessor(OTLPSpanExporter(endpoint=f"{endpoint.rstrip('/')}/v1/traces"))
        )
    trace.set_tracer_provider(provider)
    _initialized = True


def get_tracer() -> trace.Tracer:
    return trace.get_tracer(_SERVICE_NAME)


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
