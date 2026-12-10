"""编排器依赖端口：真实服务与测试桩件都实现同一组协议，便于单测隔离。

依赖方向：`api → services → repositories/clients`；pipeline 只依赖这些端口，
不直接碰 HTTP 请求对象，也不直接写仓储 SQL。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

from app.clients.authz import DataScope
from app.pipeline.context import QueryContext
from app.services.executor import ExecResult
from app.services.guard import GuardContext, GuardResult
from app.services.intent import IntentResult
from app.services.recall import RecallContext


class AuthzPort(Protocol):
    async def check_ask(self, sub: str, token: str) -> tuple[bool, str]:
        """校验 `chat:ask` 权限点，返回 (是否允许, policy_hash)。"""

    async def data_scope(self, sub: str, datasource_code: str, token: str) -> DataScope:
        """取数据范围快照；失败由实现方抛 `ApiError`，不回退无过滤。"""


class RecallPort(Protocol):
    async def recall(
        self, question: str, scope: DataScope, clarify_round: int = 0
    ) -> RecallContext:
        """两阶段召回（向量 + 关键词 + 术语归一），输出已按权限裁剪的上下文包。"""

    async def visible_schema(self, scope: DataScope) -> tuple[list[str], list[str]]:
        """返回数据范围内全部可见表与列，供 Guard 做白名单。"""


class IntentPort(Protocol):
    def analyze(self, question: str, clarify_round: int) -> IntentResult:
        """规则抽取槽位并判定是否需要澄清（同步纯函数）。"""


@dataclass(frozen=True)
class GeneratedSql:
    """模型产出：SQL 正文 + 归因用的模型编码、模板版本与用量成本。"""

    sql: str
    model_code: str
    prompt_version: str
    tokens_in: int = 0
    tokens_out: int = 0
    cost: float = 0.0


@dataclass(frozen=True)
class RepairRequest:
    """一次自修正的输入：上一版 SQL 与失败原因（Guard 规则或执行错误码）。"""

    sql: str
    error_code: str
    error_message: str
    attempt: int


class SqlGenPort(Protocol):
    async def generate(self, ctx: QueryContext) -> GeneratedSql:
        """按召回上下文与权限条件生成一条只读 SQL。"""

    async def repair(self, ctx: QueryContext, request: RepairRequest) -> GeneratedSql:
        """把失败原因回灌 `sql_fix` 模板，重生成一版；失败由实现方抛 ApiError。"""


class WindowPort(Protocol):
    async def check(self, question: str, datasource_code: str) -> None:
        """数据覆盖区间校验：问句时段与数仓区间不相交时抛 422，放行则返回 None。"""


class GuardPort(Protocol):
    def check(self, sql: str, ctx: GuardContext) -> GuardResult:
        """AST 校验最小集：语句类型、表列白名单、拒绝列、LIMIT 与 row_filter 注入复核。"""


class ExecPort(Protocol):
    async def execute(self, ctx: QueryContext, sql: str) -> ExecResult:
        """只读连接执行，序列化层脱敏，返回列与行。"""


class InsightPort(Protocol):
    def summarize(self, columns: list[str], rows: list[list[Any]]) -> list[str]:
        """生成不超过 3 条事实结论；失败由编排器兜底，不影响表格。"""

    def chart(self, columns: list[str], rows: list[list[Any]]) -> dict[str, Any]:
        """图表配置 `{"type","x","y","reason"}`；无法选型返回 `type=table`。"""


class AuditPort(Protocol):
    async def record_terminal(
        self,
        ctx: QueryContext,
        *,
        status: str,
        error_code: str | None,
    ) -> None:
        """终态同事务回填 `query_log` 并写 `data.query` 审计事件。"""

    async def record_deny(self, ctx: QueryContext, reason: str) -> None:
        """权限拒绝：写 `data.deny` 事件，不泄露禁用字段名。"""

    async def record_blocked(self, ctx: QueryContext, rule: str) -> None:
        """Guard 拦截：写 `sql.blocked` 事件，只带指纹与规则。"""
