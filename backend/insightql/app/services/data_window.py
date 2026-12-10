"""数据覆盖区间前置校验：生成之前先问一句「这段时间数仓里到底有没有数据」。

为什么放在生成前而不是结果为空之后再解释：
- 模型对「10 月华东各品类销售额同比」会老老实实生成一条 `WHERE dt BETWEEN '2026-10-01' AND '2026-10-31'`，
  而数仓只有最近 30 天，这条 SQL 语法正确、权限合规、Guard 也放行，最后返回 0 行——
  用户看到的是「空的表格」，既不知道是口径错还是数据没到，还会反复重问，白烧模型与执行配额；
- `同比` 还多一层：即使当期有数据，上一年同期没有基数，同比也算不出来。
  这类问题应该在生成前就以 422 收口，并说清「数仓覆盖哪一段、你要的哪一段」。

边界（不越权、不猜数据）：
- 覆盖区间只从 `dim_date` 取 `MIN/MAX`，不做任何业务口径推断；探不到（表不存在/无权限/查询失败）
  就放行，宁可让下游按原样失败，也不因为探针故障拦住正常问数；
- 解析不出时间窗（例如「最近表现怎么样」没有具体时段）也放行，交给 Prompt 的近 7 天兜底。
"""

from __future__ import annotations

import calendar
import logging
import re
import time
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Final

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.errors import ApiError
from app.repositories import datasources as ds_repo
from app.services.executor import ReadOnlyExecutor

logger = logging.getLogger(__name__)

#: 覆盖区间探针：`dim_date` 是维度层里唯一与所有事实表对齐的日期表。
BOUNDS_SQL: Final = "SELECT MIN(date_key) AS lo, MAX(date_key) AS hi FROM dim_date"
#: 探针结果缓存秒数：覆盖区间随离线任务变化，分钟级足够，且避免每问一次打一次库。
BOUNDS_TTL_S: Final = 600.0

#: 与「同比」同义的说法；出现任意一个就要检查上一年同期基数。
_YOY_WORDS: Final = ("同比", "同期对比", "较去年同期")

_DATE_FULL: Final = re.compile(r"(\d{4})-(\d{1,2})-(\d{1,2})")
_YEAR_MONTH: Final = re.compile(r"(\d{4})\s*年\s*(\d{1,2})\s*月")
_YEAR_ONLY: Final = re.compile(r"(\d{4})\s*年(?!\s*\d)")
_MONTH_ONLY: Final = re.compile(r"(?<!\d)(\d{1,2})\s*月")
_LAST_N_DAYS: Final = re.compile(r"近\s*(\d+)\s*天")
_LAST_N_WEEKS: Final = re.compile(r"近\s*(\d+)\s*(?:周|个?星期)")


@dataclass(frozen=True)
class DateWindow:
    """一段闭区间的日期范围。"""

    start: date
    end: date

    def label(self) -> str:
        return f"{self.start.isoformat()} 至 {self.end.isoformat()}"


def _shift_year(value: date, delta: int) -> date:
    """按年平移；2 月 29 日落到平年时收成 2 月 28 日，不造不存在的日期。"""
    year = value.year + delta
    day = min(value.day, calendar.monthrange(year, value.month)[1])
    return date(year, value.month, day)


def _month_window(year: int, month: int) -> DateWindow:
    last = calendar.monthrange(year, month)[1]
    return DateWindow(date(year, month, 1), date(year, month, last))


def question_window(question: str, today: date) -> DateWindow | None:
    """把问句里的时间说法解析成具体区间；解析不出来返回 None（不拦）。"""
    text = question.strip()

    match = _DATE_FULL.search(text)
    if match:
        try:
            day = date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
        except ValueError:
            day = None
        if day is not None:
            return DateWindow(day, day)

    match = _YEAR_MONTH.search(text)
    if match:
        year, month = int(match.group(1)), int(match.group(2))
        if 1 <= month <= 12:
            return _month_window(year, month)

    if "去年" in text:
        return DateWindow(date(today.year - 1, 1, 1), date(today.year - 1, 12, 31))
    if "今年" in text:
        return DateWindow(date(today.year, 1, 1), today)

    match = _YEAR_ONLY.search(text)
    if match:
        year = int(match.group(1))
        return DateWindow(date(year, 1, 1), date(year, 12, 31))

    match = _LAST_N_DAYS.search(text)
    if match:
        days = max(1, int(match.group(1)))
        return DateWindow(today - timedelta(days=days - 1), today)

    match = _LAST_N_WEEKS.search(text)
    if match:
        weeks = max(1, int(match.group(1)))
        return DateWindow(today - timedelta(weeks=weeks) + timedelta(days=1), today)
    if "近一周" in text:
        return DateWindow(today - timedelta(days=6), today)

    if "今天" in text or "今日" in text:
        return DateWindow(today, today)
    if "昨天" in text or "昨日" in text:
        yesterday = today - timedelta(days=1)
        return DateWindow(yesterday, yesterday)

    if "本周" in text:
        return DateWindow(today - timedelta(days=today.weekday()), today)
    if "上周" in text:
        end = today - timedelta(days=today.weekday() + 1)
        return DateWindow(end - timedelta(days=6), end)
    if "本月" in text:
        return DateWindow(today.replace(day=1), today)
    if "上月" in text or "上个月" in text:
        first_this_month = today.replace(day=1)
        end = first_this_month - timedelta(days=1)
        return DateWindow(end.replace(day=1), end)

    match = _MONTH_ONLY.search(text)
    if match:
        month = int(match.group(1))
        if 1 <= month <= 12:
            return _month_window(today.year, month)
    return None


def window_verdict(
    question: str,
    window: DateWindow,
    bounds: DateWindow,
    *,
    wants_yoy: bool | None = None,
) -> tuple[str, str, dict[str, str]] | None:
    """返回 (错误码, 用户可读说明, details)；无问题返回 None。

    details 只放日期字符串与口径标签，方便前端提示、也方便排查时复现，
    不含表名、SQL 或行数。
    """
    yoy = any(word in question for word in _YOY_WORDS) if wants_yoy is None else wants_yoy
    if window.end < bounds.start or window.start > bounds.end:
        return (
            "DATA_WINDOW_EMPTY",
            f"数仓目前只有 {bounds.label()} 的数据，问题要的 {window.label()} 不在这个区间里。"
            "把时间改到区间内的日期再问，例如「近 7 天」。",
            {
                "asked_start": window.start.isoformat(),
                "asked_end": window.end.isoformat(),
                "covered_start": bounds.start.isoformat(),
                "covered_end": bounds.end.isoformat(),
            },
        )
    if yoy:
        baseline = DateWindow(
            _shift_year(window.start, -1), _shift_year(window.end, -1)
        )
        if baseline.start < bounds.start or baseline.end > bounds.end:
            return (
                "DATA_WINDOW_NO_BASELINE",
                f"算同比需要 {baseline.label()} 的同期数据，数仓最早只到 {bounds.start.isoformat()}，"
                "这段没有基数，同比算不出来。可以改问环比，或把时间挪到有去年同期数据的区间。",
                {
                    "asked_start": window.start.isoformat(),
                    "asked_end": window.end.isoformat(),
                    "baseline_start": baseline.start.isoformat(),
                    "baseline_end": baseline.end.isoformat(),
                    "covered_start": bounds.start.isoformat(),
                    "covered_end": bounds.end.isoformat(),
                },
            )
    return None


class DataWindowService:
    """对外只暴露 `check()`：有把握拦就抛 422，没把握就放行。"""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        executor: ReadOnlyExecutor,
        ttl_s: float = BOUNDS_TTL_S,
    ) -> None:
        self._session_factory = session_factory
        self._executor = executor
        self._ttl_s = ttl_s
        #: datasource_code → (过期时刻, 覆盖区间或 None)
        self._cache: dict[str, tuple[float, DateWindow | None]] = {}

    async def check(self, question: str, datasource_code: str) -> None:
        window = question_window(question, date.today())
        if window is None:
            return
        bounds = await self._bounds(datasource_code)
        if bounds is None:
            return
        verdict = window_verdict(question, window, bounds)
        if verdict is None:
            return
        code, message, details = verdict
        logger.info(
            "data window rejected",
            extra={
                "event": "ask.window_reject",
                "error_code": code,
                "datasource": datasource_code,
                "asked_start": details.get("asked_start"),
                "covered_start": details.get("covered_start"),
                "covered_end": details.get("covered_end"),
            },
        )
        raise ApiError(422, code, message, details=details)

    async def _bounds(self, datasource_code: str) -> DateWindow | None:
        now = time.monotonic()
        cached = self._cache.get(datasource_code)
        if cached is not None and cached[0] > now:
            return cached[1]
        bounds = await self._probe(datasource_code)
        self._cache[datasource_code] = (now + self._ttl_s, bounds)
        return bounds

    async def _probe(self, datasource_code: str) -> DateWindow | None:
        """探覆盖区间；任何异常都当「探不到」处理，不能因为探针故障挡住问数。"""
        try:
            async with self._session_factory() as session:
                datasource = await ds_repo.get_by_code(session, datasource_code)
        except Exception:  # noqa: BLE001 - 探针失败不影响主链路
            logger.warning("data window probe: datasource lookup failed", exc_info=True)
            return None
        if datasource is None:
            return None
        try:
            row = await self._executor.probe(datasource, BOUNDS_SQL)
        except Exception:  # noqa: BLE001 - 表不存在 / 无权限 / 超时都放行
            logger.info(
                "data window probe skipped",
                extra={"event": "ask.window_probe_skip", "datasource": datasource_code},
            )
            return None
        if not row or len(row) < 2:
            return None
        low, high = _as_date(row[0]), _as_date(row[1])
        if low is None or high is None:
            return None
        return DateWindow(low, high)


def _as_date(value: object) -> date | None:
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value[:10])
        except ValueError:
            return None
    return None