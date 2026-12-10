"""反馈路由：点赞/点踩/纠错入库、查询与撤销（docs/02 §8.1、P1-32）。"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response

from app.api.deps import get_auth
from app.core.errors import ApiError
from app.core.middleware import AuthContext
from app.schemas.feedback import FeedbackCreate, FeedbackListOut, FeedbackOut
from app.services.feedback import FeedbackService

router = APIRouter(prefix="/api/v1/feedback", tags=["反馈"])

_Auth = Annotated[AuthContext, Depends(get_auth)]


def get_feedback_service(request: Request) -> FeedbackService:
    service: FeedbackService | None = getattr(request.app.state, "feedback_service", None)
    if service is None:
        raise ApiError(503, "UPSTREAM_UNAVAILABLE", "反馈服务未初始化")
    return service


_Service = Annotated[FeedbackService, Depends(get_feedback_service)]


@router.post(
    "",
    response_model=FeedbackOut,
    status_code=201,
    summary="提交反馈：同提问同人只保留一条，改判覆盖",
)
async def submit(
    payload: FeedbackCreate, auth: _Auth, service: _Service
) -> FeedbackOut:
    return await service.submit(auth.sub, payload)


@router.get(
    "",
    response_model=FeedbackListOut,
    summary="查看某条提问下我的反馈（用于刷新后回显）",
)
async def list_feedback(
    auth: _Auth,
    service: _Service,
    query_id: Annotated[
        str,
        Query(
            min_length=1,
            description="提问主键（数字）或 SSE 下发的 query_id（32 位 hex / 带连字符 uuid）",
        ),
    ],
) -> FeedbackListOut:
    return FeedbackListOut(items=await service.list_for_query(auth.sub, query_id))


@router.delete(
    "/{feedback_id}",
    status_code=204,
    summary="撤销反馈",
)
async def revoke(feedback_id: int, auth: _Auth, service: _Service) -> Response:
    await service.revoke(auth.sub, feedback_id)
    return Response(status_code=204)