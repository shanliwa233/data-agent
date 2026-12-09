"""W2 数据源接入与同步（本地工具）：建数据源 → 连通性测试 → 全量同步 → 打印 diff。

用法（在仓库根目录）：
    cd backend/insightql
    uv run python ../../scripts/dev/w2-sync-datasource.py

只用于本地联调；线上走 `POST /api/v1/datasources/{id}/sync`。
"""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend" / "insightql"))

from app.core.config import Settings  # noqa: E402
from app.core.db import build_engine, build_sessionmaker  # noqa: E402
from app.core.kms import LocalKms  # noqa: E402
from app.repositories import datasources as repo  # noqa: E402
from app.schemas.datasource import DatasourceCreate  # noqa: E402
from app.services.datasources import DatasourceService  # noqa: E402

DATASOURCE_CODE = "live_dw"
SECRET_REF = "kms://ds/live_dw_ro"


def _ensure_kms_env() -> None:
    """把数仓连接信息灌进 KMS 替身；已显式配置时不覆盖。"""
    if os.environ.get("KMS_DS_LIVE_DW_RO"):
        return
    user = os.environ.get("DW_RO_USER", "t2sql_ro")
    password = os.environ.get("DW_RO_PASSWORD", "dev_live_dw_ro_pwd")
    os.environ["KMS_DS_LIVE_DW_RO"] = f"{user}:{password}"


async def main() -> int:
    _ensure_kms_env()
    settings = Settings()
    engine = build_engine(settings)
    factory = build_sessionmaker(engine)
    service = DatasourceService(factory, LocalKms())
    try:
        async with factory() as session:
            existing = await repo.get_by_code(session, DATASOURCE_CODE)
        if existing is None:
            row = await service.create(
                DatasourceCreate(
                    code=DATASOURCE_CODE,
                    name="直播电商数仓",
                    db_type="mysql",
                    host=os.environ.get("DW_HOST", "127.0.0.1"),
                    port=int(os.environ.get("DW_PORT", "3307")),
                    db_name=os.environ.get("DW_DB", "live_dw"),
                    account_mode="readonly",
                    secret_ref=SECRET_REF,
                    max_rows=5000,
                    query_timeout_s=30,
                ),
                created_by="sub_10001",
            )
            print(f"[create] id={row.id} code={row.code} secret_ref={row.secret_ref}")
        else:
            row = existing
            print(f"[exists] id={row.id} code={row.code}")

        test = await service.test_connection(row.id)
        print(
            f"[test] ok={test.ok} {test.latency_ms}ms server={test.server_version} "
            f"visible_tables={test.visible_tables}"
        )

        diff = await service.sync(row.id)
        print(
            f"[sync] tables={diff.total_tables} columns={diff.total_columns} "
            f"added={len(diff.added_tables)} removed={len(diff.removed_tables)} "
            f"changed={len(diff.changed_tables)}"
        )

        tables = await service.snapshot(row.id)
        for table in tables:
            print(f"  - {table.table_name:<26} {table.column_count:>3} 列  {table.table_comment or ''}")

        leaked = [table.table_name for table in tables if table.table_name.startswith("dwd_")]
        if leaked:
            print(f"[warn] 只读账号看到了明细层表：{leaked}")
            return 1
        print(f"[scope] 只读账号可见 {len(tables)} 张表，无 dwd_* 明细层")
        return 0
    finally:
        await engine.dispose()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))