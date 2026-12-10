#!/usr/bin/env python3
"""直播电商数仓数据生成器（P0 首个数据源）。

用法（默认生成 30 天、3000 单）：

    uv run --python 3.12 --with pymysql python scripts/gen_dw_data.py
    uv run --python 3.12 --with pymysql python scripts/gen_dw_data.py --orders 20000 --days 60
    uv run --python 3.12 --with pymysql python scripts/gen_dw_data.py --reset --orders 5000 --seed 42

设计原则：
1. 只造明细，汇总靠聚合。dws_* / ads_* 全部由 dwd_* 明细在内存里算出来，
   保证「大盘 GMV = 场次 GMV 之和 = 订单实付之和」，不给后续评测埋不一致的坑。
2. 口径按 docs/02 §12.4.2：支付 GMV 不扣退款；退款按申请日期归属（场次汇总除外，
   场次只有一行，取「累计已退款」）；UV 按 user_id 去重。
3. 可重复：同一个 --seed + --orders + --days 生成的数据完全一致；--reset 先清空 21 张表。
4. 不生成真实用户信息：昵称是「姓+**」，没有手机号、身份证、地址。

依赖：pymysql（仅此一个）+ MySQL 8.0。
"""

from __future__ import annotations

import argparse
import datetime as dt
import random
import re
import sys
from collections import defaultdict

try:
    import pymysql
except ImportError:  # pragma: no cover - 只在漏装依赖时触发
    sys.exit(
        "缺少 pymysql。请用：uv run --python 3.12 --with pymysql python scripts/gen_dw_data.py ..."
    )


# ---------------------------------------------------------------------------
# 业务字典（改这里就能换一套商品/主播/类目，不用动生成逻辑）
# ---------------------------------------------------------------------------

CATEGORY_TREE: dict[str, dict[str, list[str]]] = {
    "美妆": {
        "面部护肤": ["精华液", "面霜", "面膜"],
        "彩妆": ["口红", "粉底液", "眼影盘"],
        "香水": ["淡香水", "香氛喷雾"],
    },
    "食品": {
        "休闲零食": ["坚果礼盒", "肉脯", "曲奇饼干"],
        "饮料冲调": ["挂耳咖啡", "气泡水", "茶包"],
        "生鲜": ["车厘子", "牛排", "海鲜礼盒"],
    },
    "服饰": {
        "女装": ["连衣裙", "针织衫", "羽绒服"],
        "男装": ["夹克", "卫衣", "休闲裤"],
        "内衣": ["家居服", "文胸", "袜子"],
    },
    "数码": {
        "手机通讯": ["智能手机", "充电宝", "数据线"],
        "影音娱乐": ["蓝牙耳机", "蓝牙音箱", "投影仪"],
        "智能设备": ["智能手表", "扫地机器人", "摄像头"],
    },
    "家居": {
        "厨房用品": ["空气炸锅", "不粘锅", "餐具套装"],
        "家纺": ["四件套", "记忆枕", "毛毯"],
        "清洁": ["洗衣液", "除螨仪", "垃圾袋"],
    },
}

BRANDS: dict[str, list[str]] = {
    "美妆": ["花漾", "瓷肌", "澜诗"],
    "食品": ["山野集", "食光社", "小满"],
    "服饰": ["有间", "南屿", "织言"],
    "数码": ["极感", "声谷", "青禾"],
    "家居": ["宅野", "拾光", "木白"],
}

ANCHOR_NAMES = [
    "小鹿",
    "阿蓝",
    "桃子",
    "老周",
    "柚子",
    "可可",
    "大鹏",
    "七七",
    "阿雅",
    "丸子",
    "南风",
    "九月",
    "米粒",
    "阿彬",
    "小满",
    "青柠",
    "哈哈",
    "阿哲",
    "圆圆",
    "白露",
]

SURNAMES = list("赵钱孙李周吴郑王冯陈褚卫蒋沈韩杨朱秦尤许何吕施张孔曹严华金魏陶姜")

AGE_RANGES = ["18-24", "25-34", "35-44", "45-54"]
CITY_LEVELS = ["一线", "二线", "三线及以下"]
REGIONS = ["华东", "华南", "华北", "西南"]

# 2026 年节假日示例，只影响 dim_date.is_holiday，不参与任何指标计算
HOLIDAYS_2026 = {
    **{dt.date(2026, 2, day): "春节" for day in range(17, 24)},
    dt.date(2026, 1, 1): "元旦",
    **{dt.date(2026, 4, day): "清明" for day in range(4, 7)},
    **{dt.date(2026, 5, day): "劳动节" for day in range(1, 6)},
    dt.date(2026, 6, 19): "端午",
    dt.date(2026, 9, 25): "中秋",
    **{dt.date(2026, 10, day): "国庆" for day in range(1, 8)},
}

TABLES_IN_RESET_ORDER = [
    "dwd_live_interact",
    "dwd_live_view_log",
    "dwd_live_session",
    "dwd_refund",
    "dwd_pay_flow",
    "dwd_order_item",
    "dwd_order",
    "dws_live_session_stat",
    "dws_anchor_day",
    "dws_product_day",
    "dws_room_hour",
    "dws_funnel_day",
    "ads_gmv_overview_day",
    "ads_anchor_rank_day",
    "ads_category_rank_day",
    "dim_sku",
    "dim_product",
    "dim_room",
    "dim_anchor",
    "dim_user",
    "dim_date",
]

COLUMNS: dict[str, list[str]] = {
    "dim_date": [
        "date_key",
        "year_no",
        "quarter_no",
        "month_no",
        "week_no",
        "day_of_week",
        "is_weekend",
        "is_holiday",
        "holiday_name",
    ],
    "dim_user": [
        "user_id",
        "nickname_mask",
        "gender",
        "age_range",
        "city_level",
        "region",
        "register_at",
        "first_order_at",
        "member_level",
        "is_new_user",
    ],
    "dim_anchor": [
        "anchor_id",
        "anchor_name",
        "anchor_level",
        "region",
        "agency_id",
        "agency_name",
        "follow_cnt",
        "live_days",
        "join_date",
    ],
    "dim_room": [
        "room_id",
        "room_name",
        "anchor_id",
        "room_type",
        "category_l1",
        "status",
        "created_at",
    ],
    "dim_product": [
        "product_id",
        "product_name",
        "category_l1",
        "category_l2",
        "category_l3",
        "brand_id",
        "brand_name",
        "supplier_id",
        "list_price",
        "status",
        "created_at",
    ],
    "dim_sku": ["sku_id", "product_id", "sku_name", "spec", "price", "stock", "status"],
    "dwd_order": [
        "order_id",
        "order_no",
        "user_id",
        "room_id",
        "session_id",
        "anchor_id",
        "channel",
        "order_status",
        "total_amount",
        "discount_amount",
        "freight_amount",
        "pay_amount",
        "coupon_id",
        "created_at",
        "paid_at",
        "dt",
    ],
    "dwd_order_item": [
        "item_id",
        "order_id",
        "product_id",
        "sku_id",
        "quantity",
        "item_price",
        "item_amount",
        "discount_amount",
        "pay_amount",
        "is_gift",
        "dt",
    ],
    "dwd_pay_flow": [
        "pay_id",
        "order_id",
        "user_id",
        "pay_channel",
        "amount",
        "status",
        "transaction_no",
        "paid_at",
        "dt",
    ],
    "dwd_refund": [
        "refund_id",
        "order_id",
        "refund_no",
        "refund_type",
        "amount",
        "reason_code",
        "status",
        "applied_at",
        "finished_at",
        "dt",
    ],
    "dwd_live_session": [
        "session_id",
        "room_id",
        "anchor_id",
        "title",
        "start_time",
        "end_time",
        "duration_min",
        "live_status",
        "goods_count",
        "dt",
    ],
    "dwd_live_view_log": [
        "log_id",
        "session_id",
        "room_id",
        "user_id",
        "device_id",
        "event_type",
        "event_time",
        "stay_seconds",
        "source",
        "device_type",
        "dt",
    ],
    "dwd_live_interact": [
        "interact_id",
        "session_id",
        "user_id",
        "interact_type",
        "product_id",
        "event_time",
        "dt",
    ],
    "dws_live_session_stat": [
        "session_id",
        "room_id",
        "anchor_id",
        "region",
        "dt",
        "uv",
        "enter_cnt",
        "peak_online",
        "avg_stay_sec",
        "comment_cnt",
        "like_cnt",
        "follow_cnt",
        "add_cart_cnt",
        "order_cnt",
        "pay_order_cnt",
        "pay_user_cnt",
        "gmv",
        "refund_amount",
        "conversion_rate",
        "gpm",
    ],
    "dws_anchor_day": [
        "anchor_id",
        "region",
        "dt",
        "session_cnt",
        "live_minutes",
        "uv",
        "peak_online",
        "gmv",
        "pay_order_cnt",
        "pay_user_cnt",
        "refund_amount",
        "refund_rate",
        "avg_price",
    ],
    "dws_product_day": [
        "product_id",
        "dt",
        "exposure_cnt",
        "click_cnt",
        "add_cart_cnt",
        "pay_item_cnt",
        "gmv",
        "refund_amount",
        "refund_rate",
    ],
    "dws_room_hour": [
        "room_id",
        "region",
        "dt",
        "hour_no",
        "uv",
        "enter_cnt",
        "order_cnt",
        "gmv",
    ],
    "dws_funnel_day": [
        "dt",
        "exposure_uv",
        "enter_uv",
        "interact_uv",
        "add_cart_uv",
        "order_uv",
        "pay_uv",
        "enter_rate",
        "pay_rate",
    ],
    "ads_gmv_overview_day": [
        "dt",
        "region",
        "gmv",
        "pay_order_cnt",
        "pay_user_cnt",
        "avg_order_value",
        "refund_amount",
        "refund_rate",
        "live_gmv",
        "shelf_gmv",
        "live_gmv_ratio",
        "dau",
    ],
    "ads_anchor_rank_day": [
        "dt",
        "region",
        "rank_no",
        "anchor_id",
        "anchor_name",
        "gmv",
        "pay_order_cnt",
        "uv",
        "gpm",
    ],
    "ads_category_rank_day": [
        "dt",
        "rank_no",
        "category_l1",
        "category_l2",
        "gmv",
        "order_cnt",
        "refund_rate",
    ],
}


# ---------------------------------------------------------------------------
# 小工具
# ---------------------------------------------------------------------------


def weighted_pick(rng: random.Random, items: list, weights: list[float]):
    return rng.choices(items, weights=weights, k=1)[0]


def money(value: float) -> float:
    return round(value + 1e-9, 2)


def ratio(numerator: float, denominator: float, digits: int = 4) -> float | None:
    if not denominator:
        return None
    return round(numerator / denominator, digits)


class Bulk:
    """按表缓冲、分批 executemany，避免一次性把几十万行压进内存。"""

    def __init__(self, cursor, batch: int) -> None:
        self.cursor = cursor
        self.batch = batch
        self.buffers: dict[str, list[tuple]] = defaultdict(list)
        self.counts: dict[str, int] = defaultdict(int)

    def add(self, table: str, row: tuple) -> None:
        buffer = self.buffers[table]
        buffer.append(row)
        if len(buffer) >= self.batch:
            self.flush(table)

    def flush(self, table: str) -> None:
        rows = self.buffers[table]
        if not rows:
            return
        columns = COLUMNS[table]
        sql = (
            f"INSERT INTO {table} ({', '.join(columns)}) "
            f"VALUES ({', '.join(['%s'] * len(columns))})"
        )
        self.cursor.executemany(sql, rows)
        self.counts[table] += len(rows)
        self.buffers[table] = []

    def flush_all(self) -> None:
        for table in list(self.buffers):
            self.flush(table)


# ---------------------------------------------------------------------------
# 各层生成
# ---------------------------------------------------------------------------


def build_dims(
    rng: random.Random, bulk: Bulk, args: argparse.Namespace, days: list[dt.date]
) -> dict:
    """维度层：日期、主播、直播间、商品、SKU、用户。"""

    for day in days:
        iso = day.isocalendar()
        holiday = HOLIDAYS_2026.get(day)
        bulk.add(
            "dim_date",
            (
                day,
                day.year,
                (day.month - 1) // 3 + 1,
                day.month,
                iso[1],
                day.isoweekday(),
                1 if day.isoweekday() >= 6 else 0,
                1 if holiday else 0,
                holiday,
            ),
        )

    anchors: list[dict] = []
    level_weights = {"S": 0.15, "A": 0.35, "B": 0.35, "C": 0.15}
    for index, name in enumerate(ANCHOR_NAMES, start=1):
        level = weighted_pick(rng, list(level_weights), list(level_weights.values()))
        is_self = index % 3 == 0
        anchors.append(
            {
                "anchor_id": index,
                "anchor_name": name,
                "anchor_level": level,
                "region": weighted_pick(rng, REGIONS, [0.38, 0.27, 0.23, 0.12]),
                "follow_cnt": int(
                    rng.uniform(50_000, 6_000_000) * (1.6 if level == "S" else 1.0)
                ),
                "weight": {"S": 6.0, "A": 3.0, "B": 1.5, "C": 0.8}[level],
            }
        )
        bulk.add(
            "dim_anchor",
            (
                index,
                name,
                level,
                anchors[-1]["region"],
                None if is_self else rng.randint(1, 8),
                "" if is_self else f"星耀机构{rng.randint(1, 8)}",
                anchors[-1]["follow_cnt"],
                rng.randint(30, 900),
                days[0] - dt.timedelta(days=rng.randint(90, 1200)),
            ),
        )

    rooms: list[dict] = []
    for index in range(1, args.rooms + 1):
        anchor = anchors[(index - 1) % len(anchors)]
        is_self = index % 2 == 1
        category = list(CATEGORY_TREE)[(index - 1) % len(CATEGORY_TREE)]
        room_name = (
            f"{BRANDS[category][0]}官方旗舰店直播间"
            if is_self
            else f"{anchor['anchor_name']}的带货直播间"
        )
        rooms.append(
            {
                "room_id": index,
                "room_name": room_name,
                "anchor_id": anchor["anchor_id"],
                "room_type": "self" if is_self else "talent",
                "category_l1": category,
                "weight": anchor["weight"] * rng.uniform(0.7, 1.3),
            }
        )
        bulk.add(
            "dim_room",
            (
                index,
                room_name,
                anchor["anchor_id"],
                rooms[-1]["room_type"],
                category,
                1,
                days[0] - dt.timedelta(days=rng.randint(120, 700)),
            ),
        )

    products: list[dict] = []
    skus: dict[int, list[dict]] = {}
    sku_id = 0
    product_id = 0
    per_category = max(1, args.products // len(CATEGORY_TREE))
    price_band = {
        "美妆": (59, 899),
        "食品": (19, 399),
        "服饰": (79, 1299),
        "数码": (99, 4999),
        "家居": (29, 899),
    }
    for category_l1, l2_map in CATEGORY_TREE.items():
        for offset in range(per_category):
            product_id += 1
            category_l2 = list(l2_map)[offset % len(l2_map)]
            category_l3 = l2_map[category_l2][offset % len(l2_map[category_l2])]
            brand_name = BRANDS[category_l1][offset % len(BRANDS[category_l1])]
            low, high = price_band[category_l1]
            list_price = money(rng.uniform(low, high))
            products.append(
                {
                    "product_id": product_id,
                    "product_name": f"{brand_name}{category_l2}{category_l3}",
                    "category_l1": category_l1,
                    "category_l2": category_l2,
                    "category_l3": category_l3,
                    "list_price": list_price,
                    "weight": 1.0 / ((offset + 1) ** 0.55) * rng.uniform(0.6, 1.6),
                }
            )
            bulk.add(
                "dim_product",
                (
                    product_id,
                    products[-1]["product_name"],
                    category_l1,
                    category_l2,
                    category_l3,
                    (list(CATEGORY_TREE).index(category_l1) + 1) * 100
                    + (offset % 3 + 1),
                    brand_name,
                    rng.randint(1, 40),
                    list_price,
                    1,
                    days[0] - dt.timedelta(days=rng.randint(30, 600)),
                ),
            )
            skus[product_id] = []
            for spec_index in range(1, rng.randint(1, 3) + 1):
                sku_id += 1
                sku_price = money(list_price * rng.uniform(0.85, 1.15))
                skus[product_id].append(
                    {"sku_id": sku_id, "price": sku_price, "weight": 1.0 / spec_index}
                )
                bulk.add(
                    "dim_sku",
                    (
                        sku_id,
                        product_id,
                        f"{products[-1]['product_name']} {spec_index}件装",
                        f"规格:0{spec_index};容量:{rng.choice([30, 50, 100, 250])}ml",
                        sku_price,
                        rng.randint(100, 5000),
                        1,
                    ),
                )

    user_regions: dict[int, str] = {}
    for user_id in range(1, args.users + 1):
        region = weighted_pick(rng, REGIONS, [0.38, 0.27, 0.23, 0.12])
        user_regions[user_id] = region
        bulk.add(
            "dim_user",
            (
                user_id,
                f"{rng.choice(SURNAMES)}**",
                weighted_pick(rng, [1, 2, 0], [0.45, 0.5, 0.05]),
                rng.choice(AGE_RANGES),
                weighted_pick(rng, CITY_LEVELS, [0.25, 0.4, 0.35]),
                region,
                days[0]
                - dt.timedelta(days=rng.randint(0, 1000), minutes=rng.randint(0, 1440)),
                None,
                weighted_pick(
                    rng, [0, 1, 2, 3, 4, 5], [0.4, 0.25, 0.15, 0.1, 0.06, 0.04]
                ),
                1 if rng.random() < 0.1 else 0,
            ),
        )

    return {
        "anchors": anchors,
        "rooms": rooms,
        "products": products,
        "skus": skus,
        "user_regions": user_regions,
    }


def build_sessions(
    rng: random.Random, bulk: Bulk, dims: dict, days: list[dt.date]
) -> list[dict]:
    """直播场次：每间直播间每天按概率开播，约 12% 一天两场；每场固定一份可售商品池。"""
    sessions: list[dict] = []
    session_id = 0
    hour_choices = [10, 14, 19, 20]
    hour_weights = [0.10, 0.15, 0.40, 0.35]

    for day in days:
        for room in dims["rooms"]:
            probability = 0.72 if room["room_type"] == "self" else 0.62
            if rng.random() > probability:
                continue
            starts = [weighted_pick(rng, hour_choices, hour_weights)]
            if rng.random() < 0.12:
                starts.append(rng.choice([9, 15, 21]))
            for hour in starts:
                session_id += 1
                start_time = dt.datetime.combine(
                    day, dt.time(hour, rng.choice([0, 30]))
                )
                duration = rng.choice([90, 120, 150, 180, 210, 240])
                goods_count = rng.randint(8, 60)
                pool = rng.sample(
                    dims["products"], k=min(len(dims["products"]), goods_count)
                )
                sessions.append(
                    {
                        "session_id": session_id,
                        "room_id": room["room_id"],
                        "anchor_id": room["anchor_id"],
                        "room_weight": room["weight"],
                        "start_time": start_time,
                        "end_time": start_time + dt.timedelta(minutes=duration),
                        "duration_min": duration,
                        "dt": day,
                        "goods_count": goods_count,
                        "pool": pool,
                    }
                )
                bulk.add(
                    "dwd_live_session",
                    (
                        session_id,
                        room["room_id"],
                        room["anchor_id"],
                        f"{day:%m月%d日} {room['room_name']}好物专场",
                        start_time,
                        sessions[-1]["end_time"],
                        duration,
                        2,
                        goods_count,
                        day,
                    ),
                )
    return sessions


def build_traffic(
    rng: random.Random, bulk: Bulk, args: argparse.Namespace, sessions: list[dict]
) -> tuple[dict, dict]:
    """观看日志与互动：返回场次级承接指标 + 日级去重集合。"""
    session_traffic: dict[int, dict] = {}
    day_sets: dict[dt.date, dict[str, set]] = defaultdict(
        lambda: {"enter": set(), "interact": set(), "add_cart": set()}
    )
    log_id = 0
    interact_id = 0

    for session in sessions:
        uv_target = int(args.uv_base * session["room_weight"] * rng.uniform(0.75, 1.35))
        uv_target = max(40, min(uv_target, min(args.users, 900)))
        viewers = rng.sample(range(1, args.users + 1), uv_target)
        stays: list[int] = []
        hourly_users: dict[int, set] = defaultdict(set)

        for user_id in viewers:
            offset = rng.randint(0, max(1, session["duration_min"] * 60 - 60))
            enter_time = session["start_time"] + dt.timedelta(seconds=offset)
            stay_seconds = int(
                min(rng.uniform(20, 1800), session["duration_min"] * 60 - offset + 600)
            )
            stay_seconds = max(stay_seconds, 10)
            leave_time = enter_time + dt.timedelta(seconds=stay_seconds)
            stays.append(stay_seconds)
            hourly_users[enter_time.hour].add(user_id)
            day_sets[session["dt"]]["enter"].add(user_id)

            source = weighted_pick(
                rng, ["feed", "follow", "share", "search"], [0.55, 0.2, 0.15, 0.1]
            )
            device = weighted_pick(rng, ["ios", "android", "pc"], [0.45, 0.45, 0.1])

            log_id += 1
            bulk.add(
                "dwd_live_view_log",
                (
                    log_id,
                    session["session_id"],
                    session["room_id"],
                    user_id,
                    None,
                    "enter",
                    enter_time,
                    None,
                    source,
                    device,
                    session["dt"],
                ),
            )
            log_id += 1
            bulk.add(
                "dwd_live_view_log",
                (
                    log_id,
                    session["session_id"],
                    session["room_id"],
                    user_id,
                    None,
                    "leave",
                    leave_time,
                    stay_seconds,
                    source,
                    device,
                    session["dt"],
                ),
            )

        # 互动：约 1/3 观众产生一次互动
        interact_target = int(uv_target * rng.uniform(0.22, 0.42))
        interact_users = rng.sample(viewers, min(interact_target, len(viewers)))
        comment_cnt = like_cnt = follow_cnt = add_cart_cnt = 0
        pool = session["pool"]
        pool_ids = [product["product_id"] for product in pool]
        pool_weights = [product["weight"] for product in pool]

        for user_id in interact_users:
            interact_type = weighted_pick(
                rng,
                ["like", "comment", "add_cart", "follow", "share"],
                [0.45, 0.25, 0.18, 0.07, 0.05],
            )
            product_id = None
            if interact_type == "add_cart":
                product_id = weighted_pick(rng, pool_ids, pool_weights)
                add_cart_cnt += 1
                day_sets[session["dt"]]["add_cart"].add(user_id)
            elif interact_type == "comment":
                comment_cnt += 1
            elif interact_type == "like":
                like_cnt += 1
            elif interact_type == "follow":
                follow_cnt += 1

            interact_id += 1
            event_time = session["start_time"] + dt.timedelta(
                seconds=rng.randint(0, session["duration_min"] * 60)
            )
            bulk.add(
                "dwd_live_interact",
                (
                    interact_id,
                    session["session_id"],
                    user_id,
                    interact_type,
                    product_id,
                    event_time,
                    session["dt"],
                ),
            )
            day_sets[session["dt"]]["interact"].add(user_id)

        session_traffic[session["session_id"]] = {
            "uv": uv_target,
            "enter_cnt": uv_target,
            "peak_online": max(1, int(uv_target * rng.uniform(0.15, 0.35))),
            "avg_stay_sec": int(sum(stays) / len(stays)) if stays else 0,
            "comment_cnt": comment_cnt,
            "like_cnt": like_cnt,
            "follow_cnt": follow_cnt,
            "add_cart_cnt": add_cart_cnt,
            "hourly_users": hourly_users,
        }
    return session_traffic, day_sets


def build_orders(
    rng: random.Random,
    bulk: Bulk,
    args: argparse.Namespace,
    sessions: list[dict],
    dims: dict,
) -> tuple[list[dict], list[dict]]:
    """订单、明细、支付流水、退款。返回订单与退款列表供汇总层使用。"""
    sessions_by_day: dict[dt.date, list[dict]] = defaultdict(list)
    for session in sessions:
        sessions_by_day[session["dt"]].append(session)

    all_products = dims["products"]
    product_weights = [product["weight"] for product in all_products]
    days = sorted(sessions_by_day)
    day_weights = [1.25 if day.isoweekday() >= 6 else 1.0 for day in days]
    # 退款申请时间不出区间，否则这部分退款进不了 ads 日汇总，口径对不上
    cutoff = dt.datetime.combine(days[-1], dt.time(23, 59, 59))

    orders: list[dict] = []
    refunds: list[dict] = []
    item_id = 0
    pay_id = 0
    refund_id = 0

    for order_id in range(1, args.orders + 1):
        day = weighted_pick(rng, days, day_weights)
        is_live = rng.random() < 0.7 and bool(sessions_by_day[day])
        if is_live:
            session = weighted_pick(
                rng,
                sessions_by_day[day],
                [item["room_weight"] for item in sessions_by_day[day]],
            )
            created_at = session["start_time"] + dt.timedelta(
                seconds=rng.randint(0, session["duration_min"] * 60)
            )
            room_id, session_id, anchor_id = (
                session["room_id"],
                session["session_id"],
                session["anchor_id"],
            )
            channel = "live"
            pool = session["pool"]
            pool_weights = [product["weight"] for product in pool]
        else:
            created_at = dt.datetime.combine(
                day, dt.time(rng.randint(0, 23), rng.randint(0, 59))
            )
            room_id = session_id = anchor_id = None
            channel = weighted_pick(
                rng, ["video", "search", "other"], [0.45, 0.35, 0.2]
            )
            pool, pool_weights = all_products, product_weights

        item_count = weighted_pick(rng, [1, 2, 3], [0.62, 0.28, 0.10])
        # 下单时间不越过当天 23:20，避免支付时间跨到第二天、把 GMV 记到区间外
        created_at = min(created_at, dt.datetime.combine(day, dt.time(23, 20)))
        chosen: list[dict] = []
        while len(chosen) < item_count and len(chosen) < len(pool):
            product = weighted_pick(rng, pool, pool_weights)
            if product["product_id"] not in {item["product_id"] for item in chosen}:
                chosen.append(product)
        if not chosen:
            chosen = [pool[0]]

        user_id = rng.randint(1, args.users)
        item_rows: list[dict] = []
        total_amount = 0.0
        for product in chosen:
            sku_options = dims["skus"][product["product_id"]]
            sku = weighted_pick(
                rng, sku_options, [option["weight"] for option in sku_options]
            )
            quantity = weighted_pick(rng, [1, 2, 3], [0.72, 0.22, 0.06])
            item_price = money(sku["price"] * rng.uniform(0.80, 1.0))
            item_amount = money(item_price * quantity)
            total_amount = money(total_amount + item_amount)
            item_rows.append(
                {
                    "product_id": product["product_id"],
                    "category_l1": product["category_l1"],
                    "category_l2": product["category_l2"],
                    "sku_id": sku["sku_id"],
                    "quantity": quantity,
                    "item_price": item_price,
                    "item_amount": item_amount,
                }
            )

        discount_amount = money(total_amount * rng.uniform(0.0, 0.12))
        freight_amount = (
            0.0
            if total_amount - discount_amount >= 99
            else float(rng.choice([0, 6, 8, 10]))
        )
        pay_amount = money(total_amount - discount_amount + freight_amount)

        status_roll = rng.random()
        if status_roll < 0.86:
            order_status = weighted_pick(rng, [2, 3, 4], [0.15, 0.20, 0.65])
            paid_at = created_at + dt.timedelta(minutes=rng.randint(1, 30))
        elif status_roll < 0.93:
            order_status, paid_at = 1, None
        else:
            order_status, paid_at = 5, None

        orders.append(
            {
                "order_id": order_id,
                "user_id": user_id,
                "room_id": room_id,
                "session_id": session_id,
                "anchor_id": anchor_id,
                "channel": channel,
                "order_status": order_status,
                "pay_amount": pay_amount,
                "created_at": created_at,
                "paid_at": paid_at,
                "dt": day,
                "items": item_rows,
            }
        )

        bulk.add(
            "dwd_order",
            (
                order_id,
                f"SO{day:%Y%m%d}{order_id:08d}",
                user_id,
                room_id,
                session_id,
                anchor_id,
                channel,
                order_status,
                total_amount,
                discount_amount,
                freight_amount,
                pay_amount,
                None,
                created_at,
                paid_at,
                day,
            ),
        )

        # 优惠按行金额占比分摊，最后一行吸收四舍五入误差
        allocated = 0.0
        for index, item in enumerate(item_rows, start=1):
            if index == len(item_rows):
                item_discount = money(discount_amount - allocated)
            else:
                item_discount = money(
                    discount_amount * item["item_amount"] / total_amount
                )
                allocated = money(allocated + item_discount)
            item["pay_amount"] = money(item["item_amount"] - item_discount)
            item_id += 1
            bulk.add(
                "dwd_order_item",
                (
                    item_id,
                    order_id,
                    item["product_id"],
                    item["sku_id"],
                    item["quantity"],
                    item["item_price"],
                    item["item_amount"],
                    item_discount,
                    item["pay_amount"],
                    0,
                    day,
                ),
            )

        if paid_at is None:
            continue

        pay_id += 1
        bulk.add(
            "dwd_pay_flow",
            (
                pay_id,
                order_id,
                user_id,
                weighted_pick(
                    rng,
                    ["wechat", "alipay", "union", "balance"],
                    [0.55, 0.3, 0.1, 0.05],
                ),
                pay_amount,
                1,
                f"TXN{pay_id:016d}",
                paid_at,
                paid_at.date(),
            ),
        )

        # 退款：约 9% 的支付单，7 成当天申请，其余 2 天内
        if rng.random() < 0.09:
            refund_id += 1
            applied_at = paid_at + dt.timedelta(
                minutes=rng.randint(10, 600)
                if rng.random() < 0.7
                else rng.randint(600, 2880)
            )
            applied_at = max(paid_at, min(applied_at, cutoff))
            refund_amount = money(pay_amount * rng.uniform(0.3, 1.0))
            refund_status = weighted_pick(rng, [2, 1, 3], [0.85, 0.10, 0.05])
            finished_at = (
                applied_at + dt.timedelta(hours=rng.randint(1, 48))
                if refund_status == 2
                else None
            )
            refunds.append(
                {
                    "order_id": order_id,
                    "user_id": user_id,
                    "amount": refund_amount,
                    "applied_at": applied_at,
                    "dt": applied_at.date(),
                    "status": refund_status,
                    "session_id": session_id,
                    "anchor_id": anchor_id,
                    "items": item_rows,
                    "pay_amount": pay_amount,
                }
            )
            bulk.add(
                "dwd_refund",
                (
                    refund_id,
                    order_id,
                    f"RF{refund_id:014d}",
                    weighted_pick(rng, ["refund_only", "return"], [0.65, 0.35]),
                    refund_amount,
                    weighted_pick(
                        rng,
                        ["quality", "size", "logistics", "no_reason"],
                        [0.3, 0.25, 0.15, 0.3],
                    ),
                    refund_status,
                    applied_at,
                    finished_at,
                    applied_at.date(),
                ),
            )

    return orders, refunds


def build_aggregates(
    bulk: Bulk,
    args: argparse.Namespace,
    days: list[dt.date],
    dims: dict,
    sessions: list[dict],
    session_traffic: dict,
    day_sets: dict,
    orders: list[dict],
    refunds: list[dict],
    rng: random.Random,
) -> None:
    """由明细聚合 DWS / ADS，保证各层口径自洽。"""

    anchor_region = {
        anchor["anchor_id"]: anchor["region"] for anchor in dims["anchors"]
    }
    room_region = {
        room["room_id"]: anchor_region[room["anchor_id"]] for room in dims["rooms"]
    }

    empty_anchor_slot = {
        "pay_order_cnt": 0,
        "pay_users": set(),
        "gmv": 0.0,
        "refund": 0.0,
        "session_cnt": 0,
        "live_minutes": 0,
        "peak_online": 0,
    }

    per_session: dict[int, dict] = {}
    for session in sessions:
        traffic = session_traffic.get(session["session_id"])
        if not traffic:
            continue
        per_session[session["session_id"]] = {
            "traffic": traffic,
            "order_cnt": 0,
            "pay_order_cnt": 0,
            "pay_users": set(),
            "gmv": 0.0,
            "refund": 0.0,
        }

    per_anchor_day: dict[tuple, dict] = defaultdict(
        lambda: dict(empty_anchor_slot, pay_users=set())
    )
    per_product_day: dict[tuple, dict] = defaultdict(
        lambda: {
            "pay_item_cnt": 0,
            "order_cnt": 0,
            "gmv": 0.0,
            "refund": 0.0,
            "add_cart": 0,
        }
    )
    per_room_hour: dict[tuple, dict] = defaultdict(
        lambda: {"uv": set(), "enter_cnt": 0, "order_cnt": 0, "gmv": 0.0}
    )
    per_day: dict[dt.date, dict] = defaultdict(
        lambda: {
            "gmv": 0.0,
            "pay_order_cnt": 0,
            "pay_users": set(),
            "refund": 0.0,
            "live_gmv": 0.0,
            "shelf_gmv": 0.0,
            "order_users": set(),
        }
    )
    user_regions = dims["user_regions"]
    per_day_region: dict[tuple[dt.date, str], dict] = defaultdict(
        lambda: {
            "gmv": 0.0,
            "pay_order_cnt": 0,
            "pay_users": set(),
            "refund": 0.0,
            "live_gmv": 0.0,
            "shelf_gmv": 0.0,
            "order_users": set(),
        }
    )

    # ---------- 订单侧
    for order in orders:
        session_id = order["session_id"]
        if session_id and session_id in per_session:
            per_session[session_id]["order_cnt"] += 1

        if order["room_id"]:
            created = order["created_at"]
            per_room_hour[(order["room_id"], created.date(), created.hour)][
                "order_cnt"
            ] += 1

        per_day[order["created_at"].date()]["order_users"].add(order["user_id"])
        region = user_regions[order["user_id"]]
        per_day_region[(order["created_at"].date(), region)]["order_users"].add(
            order["user_id"]
        )
        if order["paid_at"] is None:
            continue

        paid_day = order["paid_at"].date()
        amount = order["pay_amount"]
        bucket = per_day[paid_day]
        bucket["gmv"] = money(bucket["gmv"] + amount)
        bucket["pay_order_cnt"] += 1
        bucket["pay_users"].add(order["user_id"])
        region_bucket = per_day_region[(paid_day, region)]
        region_bucket["gmv"] = money(region_bucket["gmv"] + amount)
        region_bucket["pay_order_cnt"] += 1
        region_bucket["pay_users"].add(order["user_id"])
        if order["channel"] == "live":
            bucket["live_gmv"] = money(bucket["live_gmv"] + amount)
            region_bucket["live_gmv"] = money(region_bucket["live_gmv"] + amount)
        else:
            bucket["shelf_gmv"] = money(bucket["shelf_gmv"] + amount)
            region_bucket["shelf_gmv"] = money(region_bucket["shelf_gmv"] + amount)

        if session_id and session_id in per_session:
            stat = per_session[session_id]
            stat["pay_order_cnt"] += 1
            stat["pay_users"].add(order["user_id"])
            stat["gmv"] = money(stat["gmv"] + amount)

        if order["anchor_id"]:
            # 直播 GMV 按场次归因，日期取场次日（= 下单日），与 dws_live_session_stat 对齐
            slot = per_anchor_day[(order["anchor_id"], order["dt"])]
            slot["pay_order_cnt"] += 1
            slot["pay_users"].add(order["user_id"])
            slot["gmv"] = money(slot["gmv"] + amount)

        if order["room_id"]:
            hour_slot = per_room_hour[
                (order["room_id"], paid_day, order["paid_at"].hour)
            ]
            hour_slot["gmv"] = money(hour_slot["gmv"] + amount)

        for item in order["items"]:
            slot = per_product_day[(item["product_id"], paid_day)]
            slot["pay_item_cnt"] += item["quantity"]
            slot["order_cnt"] += 1
            slot["gmv"] = money(slot["gmv"] + item["pay_amount"])

    # ---------- 退款侧（按申请日期归属；场次取累计）
    for refund in refunds:
        if refund["status"] == 3:  # 已拒绝不计入
            continue
        day = refund["dt"]
        per_day[day]["refund"] = money(per_day[day]["refund"] + refund["amount"])
        refund_region = user_regions[refund["user_id"]]
        per_day_region[(day, refund_region)]["refund"] = money(
            per_day_region[(day, refund_region)]["refund"] + refund["amount"]
        )
        if refund["anchor_id"]:
            slot = per_anchor_day[(refund["anchor_id"], day)]
            slot["refund"] = money(slot["refund"] + refund["amount"])
        if refund["session_id"] and refund["session_id"] in per_session:
            stat = per_session[refund["session_id"]]
            stat["refund"] = money(stat["refund"] + refund["amount"])
        total_item_pay = sum(item["pay_amount"] for item in refund["items"]) or 1.0
        for item in refund["items"]:
            slot = per_product_day[(item["product_id"], day)]
            slot["refund"] = money(
                slot["refund"] + refund["amount"] * item["pay_amount"] / total_item_pay
            )

    # ---------- 场次汇总
    anchor_day_uv: dict[tuple, int] = defaultdict(int)
    for session in sessions:
        traffic = session_traffic.get(session["session_id"])
        if traffic:
            anchor_day_uv[(session["anchor_id"], session["dt"])] += traffic["uv"]

    for session in sessions:
        stat = per_session.get(session["session_id"])
        if not stat:
            continue
        traffic = stat["traffic"]
        uv = traffic["uv"]
        gmv = stat["gmv"]
        bulk.add(
            "dws_live_session_stat",
            (
                session["session_id"],
                session["room_id"],
                session["anchor_id"],
                anchor_region[session["anchor_id"]],
                session["dt"],
                uv,
                traffic["enter_cnt"],
                traffic["peak_online"],
                traffic["avg_stay_sec"],
                traffic["comment_cnt"],
                traffic["like_cnt"],
                traffic["follow_cnt"],
                traffic["add_cart_cnt"],
                stat["order_cnt"],
                stat["pay_order_cnt"],
                len(stat["pay_users"]),
                gmv,
                stat["refund"],
                ratio(len(stat["pay_users"]), uv),
                money(gmv / uv * 1000) if uv else None,
            ),
        )

        slot = per_anchor_day[(session["anchor_id"], session["dt"])]
        slot["session_cnt"] += 1
        slot["live_minutes"] += session["duration_min"]
        slot["peak_online"] = max(slot["peak_online"], traffic["peak_online"])

        for hour, users in traffic["hourly_users"].items():
            hour_slot = per_room_hour[(session["room_id"], session["dt"], hour)]
            hour_slot["uv"].update(users)
            hour_slot["enter_cnt"] += len(users)

    # ---------- 主播日（只保留当天真有开播的行）
    for (anchor_id, day), slot in per_anchor_day.items():
        if slot["session_cnt"] == 0:
            continue
        gmv = slot["gmv"]
        bulk.add(
            "dws_anchor_day",
            (
                anchor_id,
                anchor_region[anchor_id],
                day,
                slot["session_cnt"],
                slot["live_minutes"],
                anchor_day_uv.get((anchor_id, day), 0),
                slot["peak_online"],
                gmv,
                slot["pay_order_cnt"],
                len(slot["pay_users"]),
                slot["refund"],
                ratio(slot["refund"], gmv),
                money(gmv / slot["pay_order_cnt"]) if slot["pay_order_cnt"] else None,
            ),
        )

    # ---------- 商品日（曝光/点击按支付件数放大估算，只用于演示趋势）
    for (product_id, day), slot in per_product_day.items():
        gmv = slot["gmv"]
        bulk.add(
            "dws_product_day",
            (
                product_id,
                day,
                slot["pay_item_cnt"] * rng.randint(8, 16),
                slot["pay_item_cnt"] * rng.randint(2, 5),
                slot["add_cart"],
                slot["pay_item_cnt"],
                gmv,
                slot["refund"],
                ratio(slot["refund"], gmv),
            ),
        )

    # ---------- 直播间小时
    for (room_id, day, hour), slot in per_room_hour.items():
        bulk.add(
            "dws_room_hour",
            (
                room_id,
                room_region[room_id],
                day,
                hour,
                len(slot["uv"]),
                slot["enter_cnt"],
                slot["order_cnt"],
                slot["gmv"],
            ),
        )

    # ---------- 漏斗日
    for day in days:
        enter_users = day_sets.get(day, {}).get("enter", set())
        enter_uv = len(enter_users)
        if enter_uv == 0:
            continue
        interact_uv = len(day_sets[day]["interact"])
        add_cart_uv = len(day_sets[day]["add_cart"])
        order_uv = len(per_day[day]["order_users"])
        pay_uv = len(per_day[day]["pay_users"])
        exposure_uv = int(enter_uv * rng.uniform(1.9, 2.6))
        bulk.add(
            "dws_funnel_day",
            (
                day,
                exposure_uv,
                enter_uv,
                interact_uv,
                add_cart_uv,
                order_uv,
                pay_uv,
                ratio(enter_uv, exposure_uv),
                ratio(pay_uv, enter_uv),
            ),
        )

    # ---------- 大盘日（按买家大区分行）
    for (day, region), bucket in per_day_region.items():
        if bucket["gmv"] == 0:
            continue
        gmv = bucket["gmv"]
        refund = bucket["refund"]
        enter_users = day_sets.get(day, {}).get("enter", set())
        region_enter = {u for u in enter_users if user_regions.get(u) == region}
        dau = len(bucket["order_users"] | region_enter)
        bulk.add(
            "ads_gmv_overview_day",
            (
                day,
                region,
                gmv,
                bucket["pay_order_cnt"],
                len(bucket["pay_users"]),
                money(gmv / bucket["pay_order_cnt"])
                if bucket["pay_order_cnt"]
                else None,
                refund,
                ratio(refund, gmv),
                bucket["live_gmv"],
                bucket["shelf_gmv"],
                ratio(bucket["live_gmv"], gmv),
                dau,
            ),
        )

    # ---------- 主播日排行（每日每大区 Top 20）
    anchor_names = {
        anchor["anchor_id"]: anchor["anchor_name"] for anchor in dims["anchors"]
    }
    rank_rows: dict[tuple[dt.date, str], list[tuple]] = defaultdict(list)
    for (anchor_id, day), slot in per_anchor_day.items():
        if slot["session_cnt"] == 0 or slot["gmv"] <= 0:
            continue
        uv = anchor_day_uv.get((anchor_id, day), 0)
        rank_rows[(day, anchor_region[anchor_id])].append(
            (
                anchor_id,
                slot["gmv"],
                slot["pay_order_cnt"],
                uv,
                money(slot["gmv"] / uv * 1000) if uv else None,
            )
        )
    for (day, region), rows in rank_rows.items():
        rows.sort(key=lambda row: row[1], reverse=True)
        for position, (anchor_id, gmv, pay_cnt, uv, gpm) in enumerate(
            rows[:20], start=1
        ):
            bulk.add(
                "ads_anchor_rank_day",
                (
                    day,
                    region,
                    position,
                    anchor_id,
                    anchor_names[anchor_id],
                    gmv,
                    pay_cnt,
                    uv,
                    gpm,
                ),
            )

    # ---------- 类目日排行（一级 + 二级）
    product_category = {
        product["product_id"]: (product["category_l1"], product["category_l2"])
        for product in dims["products"]
    }
    category_rank: dict[dt.date, dict[tuple, dict]] = defaultdict(
        lambda: defaultdict(lambda: {"gmv": 0.0, "order_cnt": 0, "refund": 0.0})
    )
    for (product_id, day), slot in per_product_day.items():
        entry = category_rank[day][product_category[product_id]]
        entry["gmv"] = money(entry["gmv"] + slot["gmv"])
        entry["refund"] = money(entry["refund"] + slot["refund"])
        entry["order_cnt"] += slot["order_cnt"]
    for day, entries in category_rank.items():
        ordered = sorted(entries.items(), key=lambda pair: pair[1]["gmv"], reverse=True)
        for position, ((category_l1, category_l2), entry) in enumerate(
            ordered, start=1
        ):
            bulk.add(
                "ads_category_rank_day",
                (
                    day,
                    position,
                    category_l1,
                    category_l2,
                    entry["gmv"],
                    entry["order_cnt"],
                    ratio(entry["refund"], entry["gmv"]),
                ),
            )


def main() -> int:
    parser = argparse.ArgumentParser(description="生成直播电商数仓数据（MySQL 8.0）")
    parser.add_argument("--orders", type=int, default=3000, help="订单总数，默认 3000")
    parser.add_argument(
        "--days",
        type=int,
        default=30,
        help="覆盖天数（截止昨天），默认 30；评测建议 >=15",
    )
    parser.add_argument("--seed", type=int, default=20261209, help="随机种子，同参同源")
    parser.add_argument("--users", type=int, default=6000, help="用户数，默认 6000")
    parser.add_argument("--products", type=int, default=120, help="商品数，默认 120")
    parser.add_argument("--rooms", type=int, default=26, help="直播间数，默认 26")
    parser.add_argument(
        "--uv-base", type=int, default=170, help="单场平均观看人数基数，默认 170"
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=3307)
    parser.add_argument("--user", default="dw_writer")
    parser.add_argument("--password", default="dev_live_dw_pwd")
    parser.add_argument("--database", default="live_dw")
    parser.add_argument(
        "--batch-size", type=int, default=2000, help="批量插入行数，默认 2000"
    )
    parser.add_argument("--reset", action="store_true", help="先清空全部 21 张表再生成")
    args = parser.parse_args()

    if not re.fullmatch(r"[A-Za-z0-9_]+", args.database):
        raise SystemExit("database 只允许字母数字下划线")
    if args.days < 15:
        print(
            "提示：--days < 15 时，「近 7 天 / 上 7 天」类问题（Q029/Q030）会缺数据。",
            file=sys.stderr,
        )

    rng = random.Random(args.seed)
    today = dt.date.today()
    days = [today - dt.timedelta(days=offset) for offset in range(args.days, 0, -1)]

    connection = pymysql.connect(
        host=args.host,
        port=args.port,
        user=args.user,
        password=args.password,
        database=args.database,
        charset="utf8mb4",
        autocommit=False,
    )
    try:
        with connection.cursor() as cursor:
            if args.reset:
                print("==> 清空 21 张表")
                for table in TABLES_IN_RESET_ORDER:
                    cursor.execute(f"TRUNCATE TABLE {table}")

            bulk = Bulk(cursor, args.batch_size)

            print(
                f"==> 维度层：{len(days)} 天 / {args.users} 用户 / {args.products} 商品 / {args.rooms} 直播间"
            )
            dims = build_dims(rng, bulk, args, days)

            print("==> 直播场次")
            sessions = build_sessions(rng, bulk, dims, days)
            bulk.flush_all()

            print(f"==> 流量：{len(sessions)} 场，观看日志与互动")
            session_traffic, day_sets = build_traffic(rng, bulk, args, sessions)
            bulk.flush_all()

            print(f"==> 订单：{args.orders} 单，含明细、支付流水、退款")
            orders, refunds = build_orders(rng, bulk, args, sessions, dims)
            bulk.flush_all()

            print("==> 汇总层与应用层：由明细聚合")
            build_aggregates(
                bulk,
                args,
                days,
                dims,
                sessions,
                session_traffic,
                day_sets,
                orders,
                refunds,
                rng,
            )
            bulk.flush_all()

        connection.commit()

        print("\n写入完成：")
        for table in TABLES_IN_RESET_ORDER[::-1]:
            print(f"  {table:<24} {bulk.counts.get(table, 0):>8} 行")
        print(f"  {'合计':<24} {sum(bulk.counts.values()):>8} 行")
        print(f"\n覆盖区间：{days[0]} ~ {days[-1]}（{len(days)} 天）")
        return 0
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


if __name__ == "__main__":
    raise SystemExit(main())
