"""评测跑批服务（P2-02 / P2-03）：固定 30 题冒烟或全量跑批，逐题落库。

- 逐题走真实问数流水线（`AskService`），记录模型 SQL 与结果，不另写一条「评测专用」链路，
  避免评测通过但线上路径不同；
- gold SQL 由独立只读执行器执行，带 EXPLAIN 预检与超时；结果只用于比对，不回显到日志；
- 单题失败不终止批次；批次级异常把 `eval_run` 置 `failed` 并保留已跑明细；
- 阶段冒烟默认 30 题，样本首次选定后固化到 `eval_dataset.sample_case_nos`，
  同一版本前后两批的 `sample_fingerprint` 一致才允许直接比 EX 差值。
"""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from datetime import UTC, datetime
from time import perf_counter
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.errors import ApiError
from app.core.kms import LocalKms
from app.core.metrics import set_eval_ex_ratio
from app.repositories import datasources as ds_repo
from app.repositories import eval as eval_repo
from app.repositories.datasources import DatasourceRow
from app.services.ask_service import AskService
from app.services.eval_compare import (
    CaseMeta,
    compare_result,
    sample_fingerprint,
    select_smoke_cases,
)
from app.services.executor import ReadOnlyExecutor

#: 单题最长等待秒数；超时记 pipeline 失败并继续下一题。
CASE_TIMEOUT_S = 120.0


def _p95(values: Sequence[int]) -> int | None:
    if not values:
        return None
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, round(0.95 * len(ordered)) - 1))
    return int(ordered[index])


class EvalService:
    """评测跑批与报告；批次在后台任务里顺序执行，接口只返回 run_id。"""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        ask_service: AskService,
        kms: LocalKms,
    ) -> None:
        self._session_factory = session_factory
        self._ask = ask_service
        self._executor = ReadOnlyExecutor(kms)
        self._tasks: set[asyncio.Task[None]] = set()

    async def close(self) -> None:
        for task in list(self._tasks):
            task.cancel()
        await self._executor.dispose_all()

    async def start_run(
        self,
        *,
        dataset_id: int,
        mode: str,
        model_code: str,
        prompt_version: str,
        sub: str,
        token: str,
    ) -> dict[str, Any]:
        """建批次并 spawn 后台任务；只做数据准备，不在这里跑题。"""
        if mode not in {"smoke", "full"}:
            raise ApiError(422, "INVALID_ARGUMENT", "mode 只支持 smoke / full")
        async with self._session_factory() as session:
            dataset = await eval_repo.get_dataset(session, dataset_id)
            if dataset is None:
                raise ApiError(404, "INVALID_ARGUMENT", "评测集不存在")
            cases = await eval_repo.list_cases(session, dataset_id)
            if not cases:
                raise ApiError(422, "INVALID_ARGUMENT", "评测集没有可用用例")

            sample_nos = [case.case_no for case in cases]
            if mode == "smoke":
                size = dataset.sample_size or 30
                if not dataset.sample_case_nos:
                    metas = [
                        CaseMeta(
                            case_no=case.case_no,
                            difficulty=case.difficulty,
                            metric=case.metric,
                            tables=tuple(case.tables),
                        )
                        for case in cases
                    ]
                    sample_nos = select_smoke_cases(metas, size)
                    await eval_repo.freeze_sample(session, dataset_id, sample_nos)
                else:
                    sample_nos = dataset.sample_case_nos
            selected = await eval_repo.cases_by_nos(session, dataset_id, sample_nos)
            if not selected:
                raise ApiError(422, "INVALID_ARGUMENT", "评测样本为空")
            fingerprint = sample_fingerprint([case.case_no for case in selected])
            baseline = await eval_repo.find_baseline(session, dataset_id, fingerprint)
            run = await eval_repo.create_run(
                session,
                dataset_id=dataset_id,
                model_code=model_code or "auto",
                prompt_version=prompt_version or "sql_generate@published",
                mode=mode,
                sample_size=len(selected),
                sample_fingerprint=fingerprint,
                baseline_run_id=baseline.id if baseline else None,
                triggered_by=sub,
                total=len(selected),
            )
            await eval_repo.insert_audit_event(
                session,
                f"eval-run-{run.id}",
                {
                    "event": "eval.run.start",
                    "operator": sub,
                    "run_id": run.id,
                    "dataset_id": dataset_id,
                    "mode": mode,
                    "sample_size": len(selected),
                    "sample_fingerprint": fingerprint,
                    "occurred_at": datetime.now(UTC).isoformat(),
                },
            )
            await session.commit()

        task = asyncio.create_task(
            self._execute(run.id, dataset, selected, sub, token),
            name=f"eval-run-{run.id}",
        )
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return {
            "run_id": run.id,
            "status": run.status,
            "total": run.total,
            "sample_size": run.sample_size,
            "sample_fingerprint": run.sample_fingerprint,
            "baseline_run_id": run.baseline_run_id,
            "mode": run.mode,
        }

    async def _execute(
        self,
        run_id: int,
        dataset: eval_repo.EvalDatasetRow,
        cases: Sequence[eval_repo.EvalCaseRow],
        sub: str,
        token: str,
    ) -> None:
        durations: list[int] = []
        passed = 0
        covered = 0
        covered_known = 0
        shaped = 0
        shaped_known = 0
        table_alt = 0
        try:
            async with self._session_factory() as session:
                datasource = await ds_repo.get_datasource(session, dataset.datasource_id)
            if datasource is None:
                raise ApiError(422, "INVALID_ARGUMENT", "评测集绑定的数据源不存在")

            for case in cases:
                started = perf_counter()
                outcome = await self._run_case(case, datasource, sub, token)
                duration_ms = int((perf_counter() - started) * 1000)
                durations.append(duration_ms)
                if outcome["passed"]:
                    passed += 1
                if outcome["table_alt"]:
                    table_alt += 1
                if outcome["column_covered"] is not None:
                    covered_known += 1
                    covered += 1 if outcome["column_covered"] else 0
                if outcome["shape_ok"] is not None:
                    shaped_known += 1
                    shaped += 1 if outcome["shape_ok"] else 0
                async with self._session_factory() as session:
                    await eval_repo.insert_case_result(
                        session,
                        run_id=run_id,
                        case_id=case.id,
                        passed=outcome["passed"],
                        pred_sql=outcome["pred_sql"],
                        error_type=outcome["error_type"],
                        column_mismatch=outcome["column_mismatch"],
                        expected_rows=outcome["expected_rows"],
                        actual_rows=outcome["actual_rows"],
                        duration_ms=duration_ms,
                        error_message=outcome["error_message"],
                        column_covered=outcome["column_covered"],
                        shape_ok=outcome["shape_ok"],
                        table_alt=outcome["table_alt"],
                    )
                    await eval_repo.update_run_progress(session, run_id, passed=passed)
                    await session.commit()

            async with self._session_factory() as session:
                await eval_repo.finalize_run(
                    session,
                    run_id,
                    passed=passed,
                    total=len(cases),
                    p95_ms=_p95(durations),
                    column_covered=covered,
                    column_known=covered_known,
                    shape_ok=shaped,
                    shape_known=shaped_known,
                    table_alt=table_alt,
                )
                await eval_repo.insert_audit_event(
                    session,
                    f"eval-run-{run_id}-done",
                    {
                        "event": "eval.run.finish",
                        "run_id": run_id,
                        "passed": passed,
                        "total": len(cases),
                        "ex_rate": round(passed * 100.0 / len(cases), 2),
                        "column_rate": round(covered * 100.0 / covered_known, 2)
                        if covered_known
                        else None,
                        "shape_rate": round(shaped * 100.0 / shaped_known, 2)
                        if shaped_known
                        else None,
                        "table_alt": table_alt,
                        "occurred_at": datetime.now(UTC).isoformat(),
                    },
                )
                await session.commit()
                # 指标写在与业务一致的时刻：批次一落定就更新 EX，看板不用等下一次跑批
                set_eval_ex_ratio(dataset.name, passed / len(cases) if cases else 0.0)
        except asyncio.CancelledError:
            async with self._session_factory() as session:
                await eval_repo.finalize_run(
                    session,
                    run_id,
                    passed=passed,
                    total=len(cases),
                    p95_ms=_p95(durations),
                    status="failed",
                    error_message="批次被取消",
                )
                await session.commit()
            raise
        except Exception as exc:
            async with self._session_factory() as session:
                await eval_repo.finalize_run(
                    session,
                    run_id,
                    passed=passed,
                    total=len(cases),
                    p95_ms=_p95(durations),
                    status="failed",
                    error_message=f"{exc.__class__.__name__}: {exc}",
                )
                await session.commit()

    async def _run_case(
        self,
        case: eval_repo.EvalCaseRow,
        datasource: DatasourceRow,
        sub: str,
        token: str,
    ) -> dict[str, Any]:
        """跑一题：先执行 gold，再走真实问数流水线，最后比对。"""
        gold_rows: list[list[Any]] = []
        gold_columns: list[str] = []
        gold_error = ""
        try:
            gold = await self._executor.execute(datasource, case.gold_sql, {})
            gold_rows = gold.rows
            gold_columns = gold.columns
        except ApiError as exc:
            gold_error = f"gold: {exc.code}"

        entry = await self._ask.ask(sub, token, case.question, datasource.code)
        pipeline_status = "failed"
        pipeline_error = ""
        try:
            if entry.task is not None:
                await asyncio.wait_for(asyncio.shield(entry.task), timeout=CASE_TIMEOUT_S)
            pipeline_status = entry.ctx.state.value
            pipeline_error = entry.ctx.error_code or entry.ctx.error_message or ""
        except TimeoutError:
            pipeline_error = "pipeline: timeout"
        except Exception as exc:
            pipeline_error = f"pipeline: {exc.__class__.__name__}"

        result = entry.ctx.result
        pred_sql = entry.ctx.sql_text or ""
        actual_rows = list(result.rows) if result else []
        actual_columns = list(result.columns) if result else []

        if gold_error:
            return {
                "passed": False,
                "pred_sql": pred_sql,
                "error_type": "pipeline",
                "column_mismatch": False,
                "expected_rows": None,
                "actual_rows": len(actual_rows),
                "error_message": gold_error,
                "column_covered": None,
                "shape_ok": None,
                "table_alt": False,
            }

        outcome = compare_result(
            question=case.question,
            gold_sql=case.gold_sql,
            expected_columns=case.expected_columns,
            expected_tables=case.tables,
            gold_rows=gold_rows,
            gold_columns=gold_columns,
            actual_rows=actual_rows,
            actual_columns=actual_columns,
            pred_sql=pred_sql,
            pipeline_status="success" if pipeline_status == "done" else pipeline_status,
            pipeline_error=pipeline_error,
        )
        return {
            "passed": outcome.passed,
            "pred_sql": pred_sql,
            "error_type": outcome.error_type,
            "column_mismatch": outcome.column_mismatch,
            "expected_rows": len(gold_rows),
            "actual_rows": len(actual_rows),
            "error_message": outcome.detail,
            "column_covered": outcome.column_covered,
            "shape_ok": outcome.shape_ok,
            "table_alt": outcome.table_alt,
        }
