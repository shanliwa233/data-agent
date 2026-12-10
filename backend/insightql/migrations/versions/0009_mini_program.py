"""小程序：微信绑定表与结果卡快照（P3-09~P3-11）

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-10 21:00:00

两件事，都只加表、不改既有列：

- `mp_binding`：`openid` → `subject_id` 的绑定关系。平台库不建 user 表（红线 1），
  这里只存认证中心签发过的 `sub` 字符串，微信号本身不参与授权判定。
- `query_snapshot`：小程序结果页与分享卡片要能「按 query_id 回看」，而结果集从不落库，
  因此单独存一份裁剪后的快照（结论 + 一张图 spec + 前 20 行），按 `mp_card_ttl_days` 过期。
  快照不进日志、不进链路（红线 11），也不参与审计对账。
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UPGRADE = """
CREATE TABLE t2sql.mp_binding (
  id            bigserial PRIMARY KEY,
  provider      text        NOT NULL DEFAULT 'wechat',
  openid        text        NOT NULL,
  subject_id    varchar(64) NOT NULL,
  created_at    timestamptz NOT NULL DEFAULT now(),
  last_login_at timestamptz,
  CONSTRAINT uq_mp_binding_openid UNIQUE (provider, openid)
);

CREATE INDEX ix_mp_binding_subject ON t2sql.mp_binding (subject_id);

CREATE TABLE t2sql.query_snapshot (
  query_id     varchar(64) PRIMARY KEY,
  query_log_id bigint,
  subject_id   varchar(64) NOT NULL,
  question     text        NOT NULL,
  headline     jsonb       NOT NULL DEFAULT '[]'::jsonb,
  columns      jsonb       NOT NULL DEFAULT '[]'::jsonb,
  rows         jsonb       NOT NULL DEFAULT '[]'::jsonb,
  chart        jsonb,
  total_rows   int         NOT NULL DEFAULT 0,
  created_at   timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX ix_query_snapshot_subject ON t2sql.query_snapshot (subject_id, created_at DESC);

COMMENT ON TABLE  t2sql.mp_binding IS '小程序微信 openid 与认证中心 sub 的绑定；只存 sub，不存用户名';
COMMENT ON COLUMN t2sql.mp_binding.openid IS '微信小程序 openid（同一 appid 内唯一）';
COMMENT ON COLUMN t2sql.mp_binding.subject_id IS '认证中心 sub（如 sub_10002），授权判定只认这个';
COMMENT ON TABLE  t2sql.query_snapshot IS '小程序结果卡快照：结论 + 图表 spec + 前 20 行，按 TTL 过期';
COMMENT ON COLUMN t2sql.query_snapshot.query_id IS '对外 query_id（uuid hex），SSE 与分享链接用的就是它';
COMMENT ON COLUMN t2sql.query_snapshot.query_log_id IS '对应的 query_log 自增 ID，仅用于回溯，不对外';
COMMENT ON COLUMN t2sql.query_snapshot.rows IS '裁剪后的行（最多 20 行），不存全量结果集';
COMMENT ON COLUMN t2sql.query_snapshot.total_rows IS '结果集总行数，用于「还有 N 行」提示';
"""

DOWNGRADE = """
DROP TABLE IF EXISTS t2sql.query_snapshot;
DROP TABLE IF EXISTS t2sql.mp_binding;
"""


def upgrade() -> None:
    op.execute(UPGRADE)


def downgrade() -> None:
    op.execute(DOWNGRADE)