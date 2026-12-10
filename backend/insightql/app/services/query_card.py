"""历史结果卡：把一次问数的快照还原成「与刚执行完一致」的卡片。

控制台问数页左栏与小程序结果页读同一份 `t2sql.query_snapshot`，
口径只有一处：结论 ≤3 条、图表 spec、前 20 行（裁剪规则见 `services/mp_card.py`）。
全量结果集从不落库（红线 11、docs/02 §12.2.12），因此卡片带 `total_rows` 与
`truncated`，前端据此提示「还有 N 行，重跑才能看全量」，不能假装是当时的全量数据。
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories import mini as mini_repo
from app.schemas.ask import QueryCardOut


async def load_card(
    session: AsyncSession, *, query_id: str, subject_id: str, ttl_days: int
) -> QueryCardOut | None:
    """只按本人、且 TTL 内返回；过期与越权都返回 `None`。

    调用方统一收敛成 404：区分「过期」与「不是你的」会泄露别人有没有问过这条。
    """
    snapshot = await mini_repo.load_snapshot(
        session, query_id=query_id, subject_id=subject_id, ttl_days=ttl_days
    )
    if snapshot is None:
        return None
    return QueryCardOut(
        query_id=snapshot.query_id,
        question=snapshot.question,
        headline=snapshot.headline,
        columns=snapshot.columns,
        rows=snapshot.rows,
        chart=snapshot.chart,
        total_rows=snapshot.total_rows,
        truncated=snapshot.total_rows > len(snapshot.rows),
        created_at=snapshot.created_at,
    )
