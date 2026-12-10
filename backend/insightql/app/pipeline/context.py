"""一次问数的流水线上下文：状态、各阶段产物、计时与事件日志。

上下文在编排器内可变；跨层传递只读取需要的字段，不把整个上下文塞进 Prompt。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

from app.clients.authz import DataScope
from app.pipeline.events import EventLog
from app.pipeline.states import State
from app.services.executor import ExecResult
from app.services.guard import GuardResult
from app.services.intent import IntentResult
from app.services.recall import RecallContext


@dataclass
class QueryContext:
    """流水线运行态；终态后由仓储回填 `query_log`。"""

    query_id: str
    trace_id: str
    sub: str
    token: str
    question: str
    datasource_id: int | None = None
    datasource_code: str | None = None
    datasource_dialect: str = "mysql"
    query_log_id: int | None = None
    state: State = State.RECEIVED
    clarify_round: int = 0
    clarify_answer: str | None = None

    scope: DataScope | None = None
    allowed_tables: list[str] = field(default_factory=list)
    allowed_columns: list[str] = field(default_factory=list)
    intent: IntentResult | None = None
    recall: RecallContext | None = None

    sql_text: str | None = None
    sql_fingerprint: str | None = None
    model_code: str | None = None
    prompt_version: str | None = None
    mdl_version: str | None = None
    datasource_max_rows: int | None = None
    tokens_in: int | None = None
    tokens_out: int | None = None
    cost: float | None = None

    guard: GuardResult | None = None
    guard_retries: int = 0
    result: ExecResult | None = None
    #: 命中结果缓存（同 SQL + 同 policy_hash，5 分钟内）；响应里必须标注「缓存」
    cache_hit: bool = False
    bullets: list[str] = field(default_factory=list)
    #: 0 行结果的可读解释：空表格不该让用户自己猜是口径错还是确实没数据
    empty_hint: str | None = None
    chart: dict[str, Any] | None = None

    error_code: str | None = None
    error_message: str | None = None
    error_details: dict[str, Any] = field(default_factory=dict)
    step_ms: dict[str, int] = field(default_factory=dict)
    audit_recorded: bool = False

    events: EventLog = field(default_factory=EventLog)
    _started: float = field(default_factory=time.perf_counter)

    def elapsed_ms(self) -> int:
        return int((time.perf_counter() - self._started) * 1000)

    def record_step(self, key: str, duration_ms: int) -> None:
        """回填 `step_ms` 固定 5 键之一；新键直接拒绝，避免口径漂移。"""
        from app.pipeline.states import STEP_MS_KEYS

        if key not in STEP_MS_KEYS:
            raise ValueError(f"未登记的 step_ms 键：{key}")
        self.step_ms[key] = duration_ms
