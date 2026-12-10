"""反馈与归因：规则版 v1（docs/02 §8.1）。

归因只回答「这条 badcase 该补哪一层」，不做根因证明：
- 结果为空且 SQL 成功 → knowledge（缺值样例/术语）
- 选表不同 → semantic（注释、同义词、join 路径）
- 同表同列聚合不同 → semantic（指标口径）
- 都能跑通但表达不满意 → prompt（结论组织）
- 执行失败 → model；权限拒绝 → 不归因，转权限运营
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.errors import ApiError
from app.repositories import badcase as badcase_repo
from app.repositories import feedback as repo
from app.repositories import queries as query_repo
from app.repositories.queries import resolve_query_ref
from app.schemas.feedback import FeedbackCreate, FeedbackOut


@dataclass(frozen=True)
class QuerySnapshot:
    """归因只看三列：状态、错误码、返回行数。"""

    status: str
    error_code: str | None
    rows_returned: int | None


def attribute_feedback(
    *, kind: str, reason_code: str | None, query: QuerySnapshot
) -> tuple[str | None, str]:
    """返回 `(attributed_to, rule)`；规则顺序即优先级，改顺序必须同步改测试。"""
    if kind == "useful":
        return None, "NO_ATTRIBUTION"

    if reason_code == "NO_PERM" or query.status == "denied":
        # 权限类不是模型质量问题：不写归因，交给权限运营改策略。
        return None, "PERMISSION_SCOPE"

    if query.status != "success" or query.error_code:
        return "model", "EXECUTION_FAILED"

    if reason_code == "WRONG_TABLE":
        return "semantic", "TABLE_SELECTION"

    if reason_code == "WRONG_METRIC":
        return "semantic", "METRIC_CALIBER"

    if reason_code == "EMPTY":
        if (query.rows_returned or 0) == 0:
            return "knowledge", "EMPTY_RESULT"
        # 用户认为空但我们返回了行：先怀疑过滤条件/口径收窄。
        return "semantic", "EMPTY_MISMATCH"

    # 无原因码的「无用/错」只说明表达不被接受，SQL 与数据都跑通了。
    return "prompt", "ANSWER_PRESENTATION"


class FeedbackService:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def submit(self, subject_id: str, payload: FeedbackCreate) -> FeedbackOut:
        if payload.type != "useful" and not payload.reason_code:
            raise ApiError(
                422,
                "INVALID_ARGUMENT",
                "点踩或纠错必须选择原因码",
                details={"field": "reason_code"},
            )

        async with self._session_factory() as session:
            # 反馈只认「自己的提问」：两种 id 形态都先归一到同一条 query_log
            ref_kind, ref_key = resolve_query_ref(str(payload.query_id))
            if ref_kind == "id":
                query = await query_repo.get_query_log(
                    session, query_id=int(ref_key), subject_id=subject_id
                )
            else:
                query = await query_repo.get_query_log_by_public_id(
                    session, public_id=ref_key, subject_id=subject_id
                )
            if query is None:
                raise ApiError(404, "QUERY_NOT_FOUND", "提问不存在或不属于当前用户")
            query_id = int(query["id"])

            snapshot = QuerySnapshot(
                status=str(query["status"]),
                error_code=query["error_code"],
                rows_returned=query["rows_returned"],
            )
            attributed_to, rule = attribute_feedback(
                kind=payload.type,
                reason_code=payload.reason_code,
                query=snapshot,
            )
            row = await repo.upsert_feedback(
                session,
                query_id=query_id,
                type_=payload.type,
                reason_code=payload.reason_code,
                comment=payload.comment,
                attributed_to=attributed_to,
                attribution_rule=rule,
                created_by=subject_id,
            )
            # 有归因的负反馈即待办：与反馈同事务入池，避免「踩了但没进池」。
            if attributed_to is not None:
                await badcase_repo.insert_from_feedback(
                    session,
                    query_id=query_id,
                    feedback_id=int(row["id"]),
                    subject_id=subject_id,
                    question=str(query["question"]),
                    sql_fingerprint=query["sql_fingerprint"],
                    error_code=query["error_code"],
                    attributed_to=attributed_to,
                    attribution_rule=rule,
                )
            await session.commit()
        return FeedbackOut(**repo.to_out(row))

    async def list_for_query(
        self, subject_id: str, query_id: int | str
    ) -> list[FeedbackOut]:
        """按提问取我的反馈；`query_id` 两种形态都收，未知提问返回空列表。"""
        ref_kind, ref_key = resolve_query_ref(str(query_id))
        async with self._session_factory() as session:
            row_id: int | None
            if ref_kind == "id":
                row_id = int(ref_key)
            else:
                query = await query_repo.get_query_log_by_public_id(
                    session, public_id=ref_key, subject_id=subject_id
                )
                row_id = int(query["id"]) if query is not None else None
            if row_id is None:
                return []
            rows = await repo.list_by_query(
                session, query_id=row_id, subject_id=subject_id
            )
        return [FeedbackOut(**repo.to_out(row)) for row in rows]

    async def revoke(self, subject_id: str, feedback_id: int) -> None:
        async with self._session_factory() as session:
            # 反馈可能已生成待办，先断开引用再删，否则外键冲突会变成 503
            await badcase_repo.detach_feedback(
                session, feedback_id=feedback_id, actor=subject_id
            )
            deleted = await repo.delete_feedback(
                session, feedback_id=feedback_id, subject_id=subject_id
            )
            await session.commit()
        if not deleted:
            raise ApiError(404, "QUERY_NOT_FOUND", "反馈不存在或不属于当前用户")


def snapshot_from_dict(row: dict[str, Any]) -> QuerySnapshot:
    """测试与脚本复用：把 `get_query_log` 的行转成归因快照。"""
    return QuerySnapshot(
        status=str(row["status"]),
        error_code=row.get("error_code"),
        rows_returned=row.get("rows_returned"),
    )
