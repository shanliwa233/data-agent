"""评测口径拆分（P2-28）

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-10 18:00:00

EX 只判「数对不对」，另立两个形态指标：「列完整率」与「形态一致率」。
三列都允许 NULL：口径拆分前的历史批次（run ≤ 8）确实没采集过，写 false 等于伪造数据，
查询侧按 `IS NOT NULL` 求分母。

- `eval_case_result.column_covered`：期望列一个不缺（允许多带辅助列）
- `eval_case_result.shape_ok`：实际列集合与期望列集合完全相等（忽略顺序）
- `eval_case_result.table_alt`：值一致但用了另一张表——只作诊断，不影响 passed
- `eval_run.column_rate` / `shape_rate`：批次级汇总百分比
- `eval_run.table_alt`：本批「替代表」题数
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UPGRADE = """
ALTER TABLE t2sql.eval_case_result
  ADD COLUMN column_covered boolean,
  ADD COLUMN shape_ok       boolean,
  ADD COLUMN table_alt      boolean NOT NULL DEFAULT false;

ALTER TABLE t2sql.eval_run
  ADD COLUMN column_rate numeric(5,2),
  ADD COLUMN shape_rate  numeric(5,2),
  ADD COLUMN table_alt   int NOT NULL DEFAULT 0;

COMMENT ON COLUMN t2sql.eval_case_result.passed IS 'EX 判定：只看结果集（值）是否一致，不看列形态与表来源';
COMMENT ON COLUMN t2sql.eval_case_result.column_covered IS '列完整：expected_columns 一个不缺（允许多带辅助列）；NULL=未采集';
COMMENT ON COLUMN t2sql.eval_case_result.shape_ok IS '形态一致：实际列集合与期望列集合完全相等（忽略顺序）；NULL=未采集';
COMMENT ON COLUMN t2sql.eval_case_result.table_alt IS '替代表：值一致但 FROM/JOIN 的表与期望不重叠，仅诊断用';
COMMENT ON COLUMN t2sql.eval_run.column_rate IS '列完整率（%）：column_covered 为真的题数 / 已采集题数';
COMMENT ON COLUMN t2sql.eval_run.shape_rate IS '形态一致率（%）：shape_ok 为真的题数 / 已采集题数';
COMMENT ON COLUMN t2sql.eval_run.table_alt IS '本批「替代表」题数：值对但换了表，不计入扣分';
"""

DOWNGRADE = """
ALTER TABLE t2sql.eval_run
  DROP COLUMN IF EXISTS table_alt,
  DROP COLUMN IF EXISTS shape_rate,
  DROP COLUMN IF EXISTS column_rate;

ALTER TABLE t2sql.eval_case_result
  DROP COLUMN IF EXISTS table_alt,
  DROP COLUMN IF EXISTS shape_ok,
  DROP COLUMN IF EXISTS column_covered;

COMMENT ON COLUMN t2sql.eval_case_result.passed IS '是否通过（列名归一后行集一致；别名差异记 column_mismatch）';
"""


def upgrade() -> None:
    op.execute(UPGRADE)


def downgrade() -> None:
    op.execute(DOWNGRADE)