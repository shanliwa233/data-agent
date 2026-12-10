"""评测中心仓储：数据集、用例、批次、明细与对比报告（P2-01 ~ P2-03）。"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, cast

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


@dataclass(frozen=True)
class EvalDatasetRow:
    id: int
    name: str
    version: str
    kind: str
    datasource_id: int
    datasource_code: str
    description: str
    sample_size: int
    sample_case_nos: list[str]
    case_count: int
    created_at: str


@dataclass(frozen=True)
class EvalCaseRow:
    id: int
    case_no: str
    question: str
    gold_sql: str
    tables: list[str]
    metric: str
    difficulty: int
    expected_columns: list[str]
    enabled: bool


@dataclass(frozen=True)
class EvalRunRow:
    id: int
    dataset_id: int
    dataset_name: str
    model_code: str
    prompt_version: str
    mode: str
    sample_size: int
    sample_fingerprint: str | None
    baseline_run_id: int | None
    status: str
    total: int
    passed: int
    ex_rate: float | None
    p95_ms: int | None
    #: 列完整率：期望列一个不缺的题数占比（P2-28 新增，未采集批次为 NULL）
    column_rate: float | None
    #: 形态一致率：列集合与期望完全相等的题数占比
    shape_rate: float | None
    #: 值一致但换了表的题数（替代表），不进 EX，只作诊断
    table_alt: int
    triggered_by: str
    error_message: str | None
    started_at: str
    finished_at: str | None


def _iso(value: Any) -> str | None:
    return value.isoformat() if value is not None else None


def _dataset_row(mapping: dict[str, Any]) -> EvalDatasetRow:
    return EvalDatasetRow(
        id=int(mapping["id"]),
        name=str(mapping["name"]),
        version=str(mapping["version"]),
        kind=str(mapping["kind"]),
        datasource_id=int(mapping["datasource_id"]),
        datasource_code=str(mapping.get("datasource_code") or ""),
        description=str(mapping.get("description") or ""),
        sample_size=int(mapping.get("sample_size") or 0),
        sample_case_nos=[str(x) for x in mapping.get("sample_case_nos") or []],
        case_count=int(mapping.get("case_count") or 0),
        created_at=_iso(mapping["created_at"]) or "",
    )


def _run_row(mapping: dict[str, Any]) -> EvalRunRow:
    return EvalRunRow(
        id=int(mapping["id"]),
        dataset_id=int(mapping["dataset_id"]),
        dataset_name=str(mapping.get("dataset_name") or ""),
        model_code=str(mapping["model_code"]),
        prompt_version=str(mapping["prompt_version"]),
        mode=str(mapping.get("mode") or "smoke"),
        sample_size=int(mapping.get("sample_size") or 0),
        sample_fingerprint=cast(str | None, mapping.get("sample_fingerprint")),
        baseline_run_id=cast(int | None, mapping.get("baseline_run_id")),
        status=str(mapping["status"]),
        total=int(mapping.get("total") or 0),
        passed=int(mapping.get("passed") or 0),
        ex_rate=float(mapping["ex_rate"]) if mapping.get("ex_rate") is not None else None,
        p95_ms=cast(int | None, mapping.get("p95_ms")),
        column_rate=float(mapping["column_rate"])
        if mapping.get("column_rate") is not None
        else None,
        shape_rate=float(mapping["shape_rate"]) if mapping.get("shape_rate") is not None else None,
        table_alt=int(mapping.get("table_alt") or 0),
        triggered_by=str(mapping.get("triggered_by") or ""),
        error_message=cast(str | None, mapping.get("error_message")),
        started_at=_iso(mapping["started_at"]) or "",
        finished_at=_iso(mapping.get("finished_at")),
    )


async def list_datasets(session: AsyncSession) -> list[EvalDatasetRow]:
    result = await session.execute(
        text(
            """
            SELECT d.*, ds.code AS datasource_code,
                   (SELECT count(*) FROM t2sql.eval_case c
                     WHERE c.dataset_id = d.id AND c.enabled) AS case_count
            FROM t2sql.eval_dataset d
            JOIN t2sql.datasource ds ON ds.id = d.datasource_id
            ORDER BY d.id
            """
        )
    )
    return [_dataset_row(cast(dict[str, Any], dict(r._mapping))) for r in result.fetchall()]


async def get_dataset(session: AsyncSession, dataset_id: int) -> EvalDatasetRow | None:
    result = await session.execute(
        text(
            """
            SELECT d.*, ds.code AS datasource_code,
                   (SELECT count(*) FROM t2sql.eval_case c
                     WHERE c.dataset_id = d.id AND c.enabled) AS case_count
            FROM t2sql.eval_dataset d
            JOIN t2sql.datasource ds ON ds.id = d.datasource_id
            WHERE d.id = :dataset_id
            """
        ),
        {"dataset_id": dataset_id},
    )
    row = result.first()
    return _dataset_row(cast(dict[str, Any], dict(row._mapping))) if row else None


async def list_cases(session: AsyncSession, dataset_id: int) -> list[EvalCaseRow]:
    result = await session.execute(
        text(
            """
            SELECT id, case_no, question, gold_sql, tables, metric, difficulty,
                   expected_columns, enabled
            FROM t2sql.eval_case
            WHERE dataset_id = :dataset_id AND enabled
            ORDER BY case_no
            """
        ),
        {"dataset_id": dataset_id},
    )
    return [
        EvalCaseRow(
            id=int(r.id),
            case_no=str(r.case_no),
            question=str(r.question),
            gold_sql=str(r.gold_sql),
            tables=[str(x) for x in r.tables or []],
            metric=str(r.metric or ""),
            difficulty=int(r.difficulty),
            expected_columns=[str(x) for x in r.expected_columns or []],
            enabled=bool(r.enabled),
        )
        for r in result.fetchall()
    ]


async def cases_by_nos(
    session: AsyncSession, dataset_id: int, case_nos: Sequence[str]
) -> list[EvalCaseRow]:
    rows = await list_cases(session, dataset_id)
    wanted = list(dict.fromkeys(case_nos))
    index = {row.case_no: row for row in rows}
    return [index[no] for no in wanted if no in index]


async def freeze_sample(
    session: AsyncSession, dataset_id: int, case_nos: Sequence[str]
) -> None:
    await session.execute(
        text(
            """
            UPDATE t2sql.eval_dataset
            SET sample_case_nos = :case_nos
            WHERE id = :dataset_id
            """
        ),
        {"dataset_id": dataset_id, "case_nos": list(case_nos)},
    )


async def create_run(
    session: AsyncSession,
    *,
    dataset_id: int,
    model_code: str,
    prompt_version: str,
    mode: str,
    sample_size: int,
    sample_fingerprint: str | None,
    baseline_run_id: int | None,
    triggered_by: str,
    total: int,
) -> EvalRunRow:
    inserted = await session.execute(
        text(
            """
            INSERT INTO t2sql.eval_run (
                dataset_id, model_code, prompt_version, mode, sample_size,
                sample_fingerprint, baseline_run_id, status, total, triggered_by
            ) VALUES (
                :dataset_id, :model_code, :prompt_version, :mode, :sample_size,
                :sample_fingerprint, :baseline_run_id, 'running', :total, :triggered_by
            )
            RETURNING id
            """
        ),
        {
            "dataset_id": dataset_id,
            "model_code": model_code,
            "prompt_version": prompt_version,
            "mode": mode,
            "sample_size": sample_size,
            "sample_fingerprint": sample_fingerprint,
            "baseline_run_id": baseline_run_id,
            "triggered_by": triggered_by,
            "total": total,
        },
    )
    run_id = int(inserted.scalar_one())
    run = await get_run(session, run_id)
    assert run is not None
    return run


async def find_baseline(
    session: AsyncSession,
    dataset_id: int,
    sample_fingerprint: str | None,
    *,
    before_run_id: int | None = None,
) -> EvalRunRow | None:
    """同数据集、同样本指纹的最近一次已完成批次；指纹不同不拿来算差值。

    `before_run_id` 必须传当前批次 id：否则批次自己会被选中当基线，
    「不倒退」退化成「和自己比」，任何低分版本都会通过门禁。
    """
    result = await session.execute(
        text(
            """
            SELECT r.*, d.name AS dataset_name
            FROM t2sql.eval_run r
            JOIN t2sql.eval_dataset d ON d.id = r.dataset_id
            WHERE r.dataset_id = :dataset_id
              AND r.status = 'finished'
              AND coalesce(r.sample_fingerprint, '') = coalesce(:fingerprint, '')
              AND (CAST(:before_run_id AS bigint) IS NULL OR r.id < :before_run_id)
            ORDER BY r.id DESC
            LIMIT 1
            """
        ),
        {
            "dataset_id": dataset_id,
            "fingerprint": sample_fingerprint,
            "before_run_id": before_run_id,
        },
    )
    row = result.first()
    return _run_row(cast(dict[str, Any], dict(row._mapping))) if row else None


async def insert_case_result(
    session: AsyncSession,
    *,
    run_id: int,
    case_id: int,
    passed: bool,
    pred_sql: str | None,
    error_type: str,
    column_mismatch: bool,
    expected_rows: int | None,
    actual_rows: int | None,
    duration_ms: int,
    error_message: str,
    column_covered: bool | None = None,
    shape_ok: bool | None = None,
    table_alt: bool = False,
) -> None:
    await session.execute(
        text(
            """
            INSERT INTO t2sql.eval_case_result (
                run_id, case_id, passed, pred_sql, error_type, column_mismatch,
                expected_rows, actual_rows, duration_ms, error_message,
                column_covered, shape_ok, table_alt
            ) VALUES (
                :run_id, :case_id, :passed, :pred_sql, :error_type, :column_mismatch,
                :expected_rows, :actual_rows, :duration_ms, :error_message,
                :column_covered, :shape_ok, :table_alt
            )
            """
        ),
        {
            "run_id": run_id,
            "case_id": case_id,
            "passed": passed,
            "pred_sql": pred_sql,
            "error_type": error_type,
            "column_mismatch": column_mismatch,
            "expected_rows": expected_rows,
            "actual_rows": actual_rows,
            "duration_ms": duration_ms,
            "error_message": error_message[:255],
            "column_covered": column_covered,
            "shape_ok": shape_ok,
            "table_alt": table_alt,
        },
    )


async def update_run_progress(
    session: AsyncSession, run_id: int, *, passed: int
) -> None:
    """跑批过程中刷新通过数，页面轮询能看到进度；终态由 finalize_run 收口。"""
    await session.execute(
        text("UPDATE t2sql.eval_run SET passed = :passed WHERE id = :run_id"),
        {"run_id": run_id, "passed": passed},
    )


async def finalize_run(
    session: AsyncSession,
    run_id: int,
    *,
    passed: int,
    total: int,
    p95_ms: int | None,
    status: str = "finished",
    error_message: str | None = None,
    column_covered: int = 0,
    column_known: int = 0,
    shape_ok: int = 0,
    shape_known: int = 0,
    table_alt: int = 0,
) -> None:
    ex_rate = round(passed * 100.0 / total, 2) if total else None
    column_rate = round(column_covered * 100.0 / column_known, 2) if column_known else None
    shape_rate = round(shape_ok * 100.0 / shape_known, 2) if shape_known else None
    await session.execute(
        text(
            """
            UPDATE t2sql.eval_run
            SET status = :status, passed = :passed, ex_rate = :ex_rate,
                p95_ms = :p95_ms, error_message = :error_message, finished_at = now(),
                column_rate = :column_rate, shape_rate = :shape_rate,
                table_alt = :table_alt
            WHERE id = :run_id
            """
        ),
        {
            "run_id": run_id,
            "status": status,
            "passed": passed,
            "ex_rate": ex_rate,
            "p95_ms": p95_ms,
            "error_message": (error_message or "")[:255] or None,
            "column_rate": column_rate,
            "shape_rate": shape_rate,
            "table_alt": table_alt,
        },
    )


async def get_run(session: AsyncSession, run_id: int) -> EvalRunRow | None:
    result = await session.execute(
        text(
            """
            SELECT r.*, d.name AS dataset_name
            FROM t2sql.eval_run r
            JOIN t2sql.eval_dataset d ON d.id = r.dataset_id
            WHERE r.id = :run_id
            """
        ),
        {"run_id": run_id},
    )
    row = result.first()
    return _run_row(cast(dict[str, Any], dict(row._mapping))) if row else None


async def list_runs(
    session: AsyncSession, dataset_id: int | None = None, limit: int = 20
) -> list[EvalRunRow]:
    result = await session.execute(
        text(
            """
            SELECT r.*, d.name AS dataset_name
            FROM t2sql.eval_run r
            JOIN t2sql.eval_dataset d ON d.id = r.dataset_id
            WHERE (CAST(:dataset_id AS bigint) IS NULL OR r.dataset_id = :dataset_id)
            ORDER BY r.id DESC
            LIMIT :limit
            """
        ),
        {"dataset_id": dataset_id, "limit": limit},
    )
    return [_run_row(cast(dict[str, Any], dict(r._mapping))) for r in result.fetchall()]


def failure_row(item: dict[str, Any]) -> dict[str, Any]:
    """失败明细投影；字段必须覆盖 `CaseDetailOut`，否则响应模型校验会 503。"""
    return {
        "case_no": item["case_no"],
        "question": item["question"],
        "metric": item["metric"],
        "difficulty": item["difficulty"],
        "passed": False,
        "error_type": item["error_type"],
        "error_message": item["error_message"],
        "pred_sql": item["pred_sql"],
        "column_mismatch": item["column_mismatch"],
        "expected_rows": item["expected_rows"],
        "actual_rows": item["actual_rows"],
        "duration_ms": item["duration_ms"],
        "column_covered": item.get("column_covered"),
        "shape_ok": item.get("shape_ok"),
        "table_alt": bool(item.get("table_alt")),
    }


def detail_row(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "case_no": item["case_no"],
        "question": item["question"],
        "metric": item["metric"],
        "difficulty": item["difficulty"],
        "passed": bool(item["passed"]),
        "error_type": item["error_type"],
        "error_message": item["error_message"],
        "pred_sql": item["pred_sql"],
        "column_mismatch": bool(item["column_mismatch"]),
        "expected_rows": item["expected_rows"],
        "actual_rows": item["actual_rows"],
        "duration_ms": item["duration_ms"],
        "column_covered": item.get("column_covered"),
        "shape_ok": item.get("shape_ok"),
        "table_alt": bool(item.get("table_alt")),
    }


async def report(session: AsyncSession, run_id: int) -> dict[str, Any] | None:
    """批次报告：EX、P95、六类错误聚类、按难度/表/指标的失败分布、与基线差值。"""
    run = await get_run(session, run_id)
    if run is None:
        return None
    baseline = None
    if run.baseline_run_id:
        baseline = await get_run(session, run.baseline_run_id)
    elif run.sample_fingerprint:
        baseline = await find_baseline(
            session, run.dataset_id, run.sample_fingerprint, before_run_id=run.id
        )

    rows = await session.execute(
        text(
            """
            SELECT cr.case_id, cr.passed, cr.pred_sql, cr.error_type, cr.column_mismatch,
                   cr.expected_rows, cr.actual_rows, cr.duration_ms, cr.error_message,
                   cr.column_covered, cr.shape_ok, cr.table_alt,
                   c.case_no, c.question, c.metric, c.tables, c.difficulty
            FROM t2sql.eval_case_result cr
            JOIN t2sql.eval_case c ON c.id = cr.case_id
            WHERE cr.run_id = :run_id
            ORDER BY c.case_no
            """
        ),
        {"run_id": run_id},
    )
    details = [dict(r._mapping) for r in rows.fetchall()]

    cluster: dict[str, int] = {}
    by_difficulty: dict[str, dict[str, int]] = {}
    by_table: dict[str, dict[str, int]] = {}
    by_metric: dict[str, dict[str, int]] = {}
    for item in details:
        error_type = str(item["error_type"] or "none")
        cluster[error_type] = cluster.get(error_type, 0) + 1
        difficulty = str(item["difficulty"])
        bucket = by_difficulty.setdefault(difficulty, {"total": 0, "passed": 0})
        bucket["total"] += 1
        bucket["passed"] += 1 if item["passed"] else 0
        metric = str(item["metric"] or "未标注")
        mbucket = by_metric.setdefault(metric, {"total": 0, "passed": 0})
        mbucket["total"] += 1
        mbucket["passed"] += 1 if item["passed"] else 0
        for table in item["tables"] or []:
            tbucket = by_table.setdefault(str(table), {"total": 0, "passed": 0})
            tbucket["total"] += 1
            tbucket["passed"] += 1 if item["passed"] else 0

    delta = None
    if baseline is not None and baseline.ex_rate is not None and run.ex_rate is not None:
        delta = round(run.ex_rate - baseline.ex_rate, 2)

    return {
        "run": {
            "id": run.id,
            "dataset_id": run.dataset_id,
            "dataset_name": run.dataset_name,
            "model_code": run.model_code,
            "prompt_version": run.prompt_version,
            "mode": run.mode,
            "sample_size": run.sample_size,
            "sample_fingerprint": run.sample_fingerprint,
            "status": run.status,
            "total": run.total,
            "passed": run.passed,
            "ex_rate": run.ex_rate,
            "p95_ms": run.p95_ms,
            "column_rate": run.column_rate,
            "shape_rate": run.shape_rate,
            "table_alt": run.table_alt,
            "started_at": run.started_at,
            "finished_at": run.finished_at,
        },
        "baseline": {
            "id": baseline.id,
            "ex_rate": baseline.ex_rate,
            "sample_fingerprint": baseline.sample_fingerprint,
            "started_at": baseline.started_at,
        }
        if baseline
        else None,
        "ex_delta": delta,
        "cluster": cluster,
        "by_difficulty": by_difficulty,
        "by_table": by_table,
        "by_metric": by_metric,
        "failures": [failure_row(item) for item in details if not item["passed"]],
        "details": [detail_row(item) for item in details],
    }


async def insert_audit_event(
    session: AsyncSession, event_id: str, payload: dict[str, Any]
) -> None:
    await session.execute(
        text(
            """
            INSERT INTO t2sql.audit_outbox (event_id, payload, status)
            VALUES (:event_id, CAST(:payload AS jsonb), 'pending')
            ON CONFLICT (event_id) DO NOTHING
            """
        ),
        {"event_id": event_id, "payload": json.dumps(payload, ensure_ascii=False)},
    )
