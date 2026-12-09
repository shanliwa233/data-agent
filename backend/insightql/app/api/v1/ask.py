"""问数路由：受理、SSE 流式推送、澄清续跑、结果只读视图（docs/02 §2.2–2.3）。

路径对齐冻结契约：`/ask`、`/ask/{id}/stream`、`/queries/{id}`、`/clarify/{id}`。
SSE 帧：`event` + `data: {json}`；JSON 为 `{event, stage, seq, elapsed_ms, payload}`。
断线按 `Last-Event-ID` 回放，不重跑流水线。
"""

from __future__ import annotations

import json
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse

from app.api.deps import get_ask_service, get_auth
from app.core.middleware import AuthContext
from app.schemas.ask import (
    AskAccepted,
    AskRequest,
    ClarifyAnswer,
    QueryLogDetailOut,
    QueryLogItem,
    QueryLogListOut,
)
from app.services.ask_service import AskService

router = APIRouter(tags=["问数"])

_Auth = Annotated[AuthContext, Depends(get_auth)]
_AskService = Annotated[AskService, Depends(get_ask_service)]


def _parse_last_event_id(request: Request) -> int:
    raw = request.headers.get("Last-Event-ID")
    if not raw:
        return 0
    try:
        value = int(raw)
    except ValueError:
        return 0
    return max(value, 0)


def _sse_frame(event: str, payload: dict[str, Any], seq: int, elapsed_ms: int) -> str:
    body = json.dumps(
        {
            "event": event,
            "stage": event,
            "seq": seq,
            "elapsed_ms": elapsed_ms,
            "payload": payload,
        },
        ensure_ascii=False,
        default=str,
    )
    return f"event: {event}\r\ndata: {body}\r\n\r\n"


@router.post("/api/v1/ask", response_model=AskAccepted, status_code=202)
async def ask(
    body: AskRequest,
    auth: _Auth,
    ask_service: _AskService,
) -> AskAccepted:
    entry = await ask_service.ask(
        sub=auth.sub,
        token=auth.token,
        question=body.question,
        datasource_code=body.datasource_id,
    )
    return AskAccepted(
        query_id=entry.ctx.query_id,
        stream_url=f"/api/v1/ask/{entry.ctx.query_id}/stream",
    )


@router.get("/api/v1/ask/{query_id}/stream")
async def stream(
    query_id: str,
    request: Request,
    auth: _Auth,
    ask_service: _AskService,
) -> StreamingResponse:
    last_seq = _parse_last_event_id(request)

    async def event_stream() -> Any:
        async for frame in ask_service.stream(query_id, last_seq):
            yield _sse_frame(frame.event, frame.payload, frame.seq, frame.elapsed_ms)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/api/v1/clarify/{query_id}", response_model=AskAccepted, status_code=202)
async def clarify(
    query_id: str,
    body: ClarifyAnswer,
    auth: _Auth,
    ask_service: _AskService,
) -> AskAccepted:
    entry = await ask_service.clarify(query_id, body.answer, body.option_id)
    return AskAccepted(
        query_id=entry.ctx.query_id,
        stream_url=f"/api/v1/ask/{entry.ctx.query_id}/stream",
    )


@router.get("/api/v1/queries", response_model=QueryLogListOut)
async def query_list(
    auth: _Auth,
    ask_service: _AskService,
    limit: int = 20,
    before_id: int | None = None,
) -> QueryLogListOut:
    rows = await ask_service.history_list(auth.sub, limit=limit, before_id=before_id)
    items = [
        QueryLogItem(
            query_id=row["id"],
            question=row["question"],
            status=row["status"],
            error_code=row["error_code"],
            row_count=row["rows_returned"],
            elapsed_ms=row["duration_ms"],
            sql_fingerprint=row["sql_fingerprint"],
            policy_hash=row["policy_hash"],
            model_code=row["model_code"],
            created_at=row["created_at"],
        )
        for row in rows
    ]
    return QueryLogListOut(items=items)


@router.get("/api/v1/queries/{query_id}", response_model=QueryLogDetailOut)
async def query_result(
    query_id: str,
    auth: _Auth,
    ask_service: _AskService,
) -> QueryLogDetailOut:
    detail = await ask_service.history_detail(auth.sub, query_id)
    return QueryLogDetailOut(**detail)
