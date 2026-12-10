"""统一错误语义：响应体固定 {code, message, trace_id, details}，不泄堆栈与内部地址。"""

from typing import Any, Final

from fastapi.responses import JSONResponse

ERROR_CODES: Final[frozenset[str]] = frozenset(
    {
        "AUTH_REQUIRED",
        "AUTHZ_DENIED",
        "SEMANTIC_VERSION_CONFLICT",
        "BADCASE_STATE_CONFLICT",
        "INVALID_ARGUMENT",
        "QUERY_NOT_FOUND",
        "SQL_REJECTED",
        "RATE_LIMITED",
        "UPSTREAM_UNAVAILABLE",
        # 模型把输出预算全用在推理上，正文为空：与「上游坏了」分开，前端给不同的建议
        "MODEL_TOKEN_EXHAUSTED",
        # 问句时段与数仓覆盖区间不相交 / 同比缺上一年的基数：生成前就该拦住
        "DATA_WINDOW_EMPTY",
        "DATA_WINDOW_NO_BASELINE",
    }
)


class ApiError(Exception):
    """业务异常：code 必须取自 ERROR_CODES，status_code 与 docs/03 §4.5 对齐。"""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        if code not in ERROR_CODES:
            raise ValueError(f"未登记的错误码: {code}")
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details or {}


def error_response(
    status_code: int,
    code: str,
    message: str,
    trace_id: str,
    details: dict[str, Any] | None = None,
) -> JSONResponse:
    """构造统一错误响应；message 面向用户，禁止回显堆栈、SQL 与内部地址。"""
    return JSONResponse(
        status_code=status_code,
        content={
            "code": code,
            "message": message,
            "trace_id": trace_id,
            "details": details or {},
        },
        headers={"X-Trace-Id": trace_id},
    )
