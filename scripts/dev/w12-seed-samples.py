"""W12：把「结果列约定」写进样例库（sample_qa），不靠 Prompt 拍脑袋。

背景：W12 诊断发现 30 题里 11–13 条错在 `column_miss`，共同点是模型给出的列
**少于** gold 口径——问「加购件数最多的 5 个场次」，gold 要 `session_id + room_name
+ add_cart_cnt + gmv`，模型给 `session_id + add_cart_cnt`；问客单价，gold 要
`gmv + pay_order_cnt + avg_order_value`，模型只给派生值。

这些不是模型不懂 SQL，是它不知道这家公司「报表要长什么样」。样例库正是放这类约定的
地方（语义层资产，走 `/api/v1/knowledge/samples` 的校验与入库），发布门禁也不会被绕过。

用法（后端与数仓已起）：
    .\.venv\Scripts\python.exe ..\..\scripts\dev\w12-seed-samples.py

幂等：按 (question, sql_text) 去重，重复执行只会跳过。
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import httpx

API = "http://localhost:8080"
DATASOURCE_ID = 1

#: 每条都对应一个 W12 实测失败模式，注释写清「为什么这样写」。
SAMPLES: list[dict[str, object]] = [
    {
        "question": "昨天加购件数最多的 5 个场次是哪些？",
        "sql_text": (
            "SELECT s.session_id, r.room_name, s.add_cart_cnt, s.gmv\n"
            "FROM dws_live_session_stat s\n"
            "JOIN dim_room r ON r.room_id = s.room_id\n"
            "WHERE s.dt = DATE_SUB(CURRENT_DATE, INTERVAL 1 DAY)\n"
            "ORDER BY s.add_cart_cnt DESC\n"
            "LIMIT 5"
        ),
        "tables": ["dws_live_session_stat", "dim_room"],
        "difficulty": 2,
    },
    {
        "question": "昨天支付 GMV 最高的 5 个直播场次是哪些？",
        "sql_text": (
            "SELECT s.session_id, r.room_name, a.anchor_name, s.gmv\n"
            "FROM dws_live_session_stat s\n"
            "JOIN dim_room r ON r.room_id = s.room_id\n"
            "JOIN dim_anchor a ON a.anchor_id = s.anchor_id\n"
            "WHERE s.dt = DATE_SUB(CURRENT_DATE, INTERVAL 1 DAY)\n"
            "ORDER BY s.gmv DESC\n"
            "LIMIT 5"
        ),
        "tables": ["dws_live_session_stat", "dim_room", "dim_anchor"],
        "difficulty": 2,
    },
    {
        "question": "昨天支付件数最多的 10 个商品是哪些？",
        "sql_text": (
            "SELECT p.product_id, p.product_name, SUM(d.pay_item_cnt) AS pay_item_cnt,\n"
            "       SUM(d.gmv) AS gmv\n"
            "FROM dws_product_day d\n"
            "JOIN dim_product p ON p.product_id = d.product_id\n"
            "WHERE d.dt = DATE_SUB(CURRENT_DATE, INTERVAL 1 DAY)\n"
            "GROUP BY p.product_id, p.product_name\n"
            "ORDER BY pay_item_cnt DESC\n"
            "LIMIT 10"
        ),
        "tables": ["dws_product_day", "dim_product"],
        "difficulty": 2,
    },
    {
        "question": "近 7 天支付 GMV 最高的前 10 位主播是谁？",
        "sql_text": (
            "SELECT a.anchor_id, d.anchor_name, SUM(a.gmv) AS gmv, SUM(a.session_cnt) AS session_cnt\n"
            "FROM dws_anchor_day a\n"
            "JOIN dim_anchor d ON d.anchor_id = a.anchor_id\n"
            "WHERE a.dt >= DATE_SUB(CURRENT_DATE, INTERVAL 6 DAY)\n"
            "GROUP BY a.anchor_id, d.anchor_name\n"
            "ORDER BY gmv DESC\n"
            "LIMIT 10"
        ),
        "tables": ["dws_anchor_day", "dim_anchor"],
        "difficulty": 2,
    },
    {
        "question": "昨天全站客单价是多少？",
        "sql_text": (
            "SELECT SUM(gmv) AS gmv, SUM(pay_order_cnt) AS pay_order_cnt,\n"
            "       SUM(gmv) / NULLIF(SUM(pay_order_cnt), 0) AS avg_order_value\n"
            "FROM ads_gmv_overview_day\n"
            "WHERE dt = DATE_SUB(CURRENT_DATE, INTERVAL 1 DAY)"
        ),
        "tables": ["ads_gmv_overview_day"],
        "difficulty": 2,
    },
    {
        "question": "昨天开播总时长和平均场次时长是多少？",
        "sql_text": (
            "SELECT SUM(live_minutes) AS total_live_minutes, SUM(session_cnt) AS session_cnt,\n"
            "       SUM(live_minutes) / NULLIF(SUM(session_cnt), 0) AS avg_session_minutes\n"
            "FROM dws_anchor_day\n"
            "WHERE dt = DATE_SUB(CURRENT_DATE, INTERVAL 1 DAY)"
        ),
        "tables": ["dws_anchor_day"],
        "difficulty": 2,
    },
    {
        "question": "最近 7 天支付 GMV 相比上一个 7 天增长了多少？",
        "sql_text": (
            "SELECT\n"
            "  SUM(CASE WHEN dt >= DATE_SUB(CURRENT_DATE, INTERVAL 6 DAY) THEN gmv ELSE 0 END) AS gmv_recent_7d,\n"
            "  SUM(CASE WHEN dt >= DATE_SUB(CURRENT_DATE, INTERVAL 13 DAY)\n"
            "            AND dt < DATE_SUB(CURRENT_DATE, INTERVAL 6 DAY) THEN gmv ELSE 0 END) AS gmv_prev_7d\n"
            "FROM ads_gmv_overview_day\n"
            "WHERE dt >= DATE_SUB(CURRENT_DATE, INTERVAL 13 DAY)"
        ),
        "tables": ["ads_gmv_overview_day"],
        "difficulty": 3,
    },
    {
        "question": "昨天全站卖了多少 GMV？",
        "sql_text": (
            "SELECT SUM(gmv) AS gmv_paid\n"
            "FROM ads_gmv_overview_day\n"
            "WHERE dt = DATE_SUB(CURRENT_DATE, INTERVAL 1 DAY)"
        ),
        "tables": ["ads_gmv_overview_day"],
        "difficulty": 1,
    },
]


def _login() -> str:
    path = Path(__file__).with_name("w9-api-smoke.py")
    spec = importlib.util.spec_from_file_location("w9_smoke", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module.login()


def main() -> None:
    headers = {"Authorization": f"Bearer {_login()}"}
    with httpx.Client(timeout=60.0) as client:
        existing = client.get(
            f"{API}/api/v1/knowledge/samples",
            params={"datasource_id": DATASOURCE_ID, "limit": 200},
            headers=headers,
        ).json()
        seen = {(item["question"], item["sql_text"]) for item in existing}
        for sample in SAMPLES:
            key = (sample["question"], sample["sql_text"])
            if key in seen:
                print(f"skip  {sample['question']}")
                continue
            payload = {"datasource_id": DATASOURCE_ID, **sample}
            check = client.post(
                f"{API}/api/v1/knowledge/samples/validate", json=payload, headers=headers
            )
            if check.status_code != 200 or not check.json().get("ok"):
                print(f"FAIL  {sample['question']} -> {check.text[:200]}")
                continue
            created = client.post(
                f"{API}/api/v1/knowledge/samples", json=payload, headers=headers
            )
            print(f"add   {sample['question']} -> {created.status_code}")
        total = client.get(
            f"{API}/api/v1/knowledge/samples",
            params={"datasource_id": DATASOURCE_ID, "limit": 200},
            headers=headers,
        ).json()
        print(f"共 {len(total)} 条样例")
        rebuilt = client.post(
            f"{API}/api/v1/recall/rebuild",
            json={"datasource_code": "live_dw"},
            headers=headers,
        )
        print("rebuild", rebuilt.status_code, rebuilt.text[:160])


if __name__ == "__main__":
    main()