"""问数记录对外 ID（P3-11 前置）

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-10 22:00:00

为什么需要它：SSE 的 `query_id` 是进程内生成的 uuid，`query_log.id` 是自增 int，
两者之前没有任何关联。小程序「历史 → 结果卡」与「分享链接」都按 SSE 的 query_id 取，
而历史接口只能给出 id，于是老记录再也打不开。

- `query_log.public_id`：对外可见的 uuid，受理时写入，等于 SSE 下发的 `query_id`
- 唯一索引保证可被当作幂等键；历史行回填随机值（不需要回滚重放）
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UPGRADE = """
ALTER TABLE t2sql.query_log
  ADD COLUMN public_id uuid NOT NULL DEFAULT gen_random_uuid();

CREATE UNIQUE INDEX uq_query_log_public_id ON t2sql.query_log (public_id);

COMMENT ON COLUMN t2sql.query_log.public_id IS '对外 query_id（uuid），与 SSE 下发的 query_id 一致；自增 id 不对外';
"""

DOWNGRADE = """
DROP INDEX IF EXISTS t2sql.uq_query_log_public_id;
ALTER TABLE t2sql.query_log DROP COLUMN IF EXISTS public_id;
"""


def upgrade() -> None:
    op.execute(UPGRADE)


def downgrade() -> None:
    op.execute(DOWNGRADE)