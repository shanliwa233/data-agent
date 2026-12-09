"""给本地开发库灌一批 query_log 演示数据（仅 dev，勿在生产执行）。

用途：让工作台 P0-16 的「今日提问 / 成功率 / 最近失败」有真实聚合可看。
脚本可重复执行：先删掉自己造的 `trace_id` 前缀为 `dev-demo-` 的行，再插入。

用法（在 backend/insightql 下）：
    uv run python ../../scripts/dev/seed-query-log.py
"""

from __future__ import annotations

import asyncio
import os
import random
from datetime import UTC, datetime, timedelta

import asyncpg

DSN = os.environ.get(
    "DATABASE_DSN", "postgresql://t2sql_owner:dev_t2sql_pwd@localhost:5432/t2sql"
)
DATASOURCE_ID = 1
PREFIX = "dev-demo-"

QUESTIONS = [
    ("昨天全天直播 GMV 是多少", "success", None, 1820, 1),
    ("华东大区近 7 天退款率", "success", None, 2140, 1),
    ("各主播场均观看人数排名前 5", "success", None, 2680, 1),
    ("本月类目 GMV 占比", "success", None, 3320, 1),
    ("昨天新增粉丝数", "success", None, 1210, 1),
    ("直播间平均停留时长按小时分布", "success", None, 2950, 1),
    ("上周加购转化率", "success", None, 2480, 1),
    ("昨天客单价中位数", "success", None, 1560, 1),
    ("近 30 天复购率趋势", "success", None, 4120, 1),
    ("昨天各小时成交金额", "failed", "DB_TIMEOUT", 30000, 1),
    ("帮我对比抖音和快手的退货率", "failed", "GUARD_BLOCK", 900, 1),
    ("看看竞品的成交额", "denied", "AUTHZ_DENIED", 120, 1),
    ("导出昨天全部订单明细", "timeout", "DB_TIMEOUT", 30000, 1),
    ("昨天直播间人气峰值", "success", None, 1980, 2),
    ("华东主播带货榜", "success", None, 2260, 2),
    ("昨天新增粉丝数", "success", None, 1340, 2),
    ("退款原因分布", "failed", "TABLE_NOT_FOUND", 860, 2),
]


async def main() -> None:
    conn = await asyncpg.connect(DSN)
    try:
        deleted = await conn.execute(
            "DELETE FROM t2sql.query_log WHERE trace_id LIKE $1", f"{PREFIX}%"
        )
        print("cleaned:", deleted)
        now = datetime.now(UTC)
        rng = random.Random(20261209)
        rows: list[tuple[object, ...]] = []
        for index, (question, status, error_code, duration, owner) in enumerate(QUESTIONS):
            subject = "sub_10001" if owner == 1 else "sub_10002"
            # 一条放到昨天，用来证明「今日」窗口真的在按 Asia/Shanghai 切日
            created = now - timedelta(days=1) if index == len(QUESTIONS) - 1 else now - timedelta(
                minutes=45 - index * 3
            )
            rows.append(
                (
                    f"{PREFIX}{index:03d}",
                    subject,
                    DATASOURCE_ID,
                    question,
                    status,
                    error_code,
                    duration,
                    created,
                )
            )
        await conn.executemany(
            """
            INSERT INTO t2sql.query_log (
                trace_id, subject_id, datasource_id, question, status,
                error_code, rows_returned, duration_ms, created_at
            ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)
            """,
            [(*row[:6], rng.randint(0, 240), row[6], row[7]) for row in rows],
        )
        total = await conn.fetchval("SELECT count(*) FROM t2sql.query_log WHERE trace_id LIKE $1", f"{PREFIX}%")
        print("inserted:", total)
    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(main())