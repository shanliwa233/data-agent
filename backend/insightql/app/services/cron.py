"""最小 cron 解析（5 段：分 时 日 月 周），只服务看板订阅，不引第三方调度库。

支持 `*`、`*/n`、`a-b`、`a-b/n`、`a,b,c`；周字段 0/7 都表示周日。
日与周同时受限时按标准 cron 语义取「或」，其余字段全部命中才算命中。
时间基准固定 `Asia/Shanghai`：订阅是给人看的，「每天 9 点」指北京时间 9 点。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Asia/Shanghai")
_MAX_LOOKAHEAD_MINUTES = 366 * 24 * 60


def _parse_field(raw: str, low: int, high: int) -> set[int]:
    values: set[int] = set()
    for part in raw.split(","):
        part = part.strip()
        if not part:
            raise ValueError("cron 字段为空")
        step = 1
        if "/" in part:
            part, step_raw = part.split("/", 1)
            step = int(step_raw)
            if step <= 0:
                raise ValueError("cron 步长必须大于 0")
        if part == "*":
            start, end = low, high
        elif "-" in part:
            start_raw, end_raw = part.split("-", 1)
            start, end = int(start_raw), int(end_raw)
        else:
            start = int(part)
            end = high if step > 1 else start
        if start < low or end > high or start > end:
            raise ValueError(f"cron 取值越界：{part}")
        values.update(range(start, end + 1, step))
    return values


def _expand_dow(values: set[int]) -> set[int]:
    return {0 if value == 7 else value for value in values}


def parse(expr: str) -> tuple[set[int], set[int], set[int], set[int], set[int]]:
    fields = expr.split()
    if len(fields) != 5:
        raise ValueError("cron 必须是 5 段：分 时 日 月 周")
    minute = _parse_field(fields[0], 0, 59)
    hour = _parse_field(fields[1], 0, 23)
    dom = _parse_field(fields[2], 1, 31)
    month = _parse_field(fields[3], 1, 12)
    dow = _expand_dow(_parse_field(fields[4], 0, 7))
    return minute, hour, dom, month, dow


def validate(expr: str) -> str | None:
    """返回 None 表示合法；否则返回给用户看的原因（不抛异常，便于接口转 422）。"""
    try:
        parse(expr)
    except ValueError as exc:
        return str(exc)
    return None


def next_run(expr: str, after: datetime | None = None) -> datetime:
    """返回严格晚于 `after` 的下一个触发时刻（UTC）。"""
    minute_set, hour_set, dom_set, month_set, dow_set = parse(expr)
    base = (after or datetime.now(UTC)).astimezone(TZ).replace(second=0, microsecond=0)
    cursor = base + timedelta(minutes=1)
    dom_any = len(dom_set) == 31
    dow_any = len(dow_set) == 7

    for _ in range(_MAX_LOOKAHEAD_MINUTES):
        if cursor.month in month_set and cursor.hour in hour_set and cursor.minute in minute_set:
            day_ok = cursor.day in dom_set
            week_ok = (cursor.isoweekday() % 7) in dow_set
            if dom_any and dow_any:
                matched = True
            elif dom_any:
                matched = week_ok
            elif dow_any:
                matched = day_ok
            else:
                matched = day_ok or week_ok
            if matched:
                return cursor.astimezone(UTC)
        cursor += timedelta(minutes=1)
    raise ValueError("cron 在一年内没有触发时刻")


def describe(expr: str) -> str:
    """给页面看的粗粒度说明；解析失败直接回原文，不猜。"""
    fields = expr.split()
    if len(fields) != 5:
        return expr
    minute, hour, dom, month, dow = fields
    if minute.isdigit() and hour.isdigit() and dom == "*" and month == "*" and dow == "*":
        return f"每天 {int(hour):02d}:{int(minute):02d}"
    if minute.isdigit() and hour.isdigit() and dom == "*" and month == "*" and dow.isdigit():
        names = ["周日", "周一", "周二", "周三", "周四", "周五", "周六"]
        index = int(dow) % 7
        return f"每{names[index]} {int(hour):02d}:{int(minute):02d}"
    return expr
