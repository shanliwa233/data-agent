"""把 50 题 P0 基线扩到 120 题，全部带可执行 gold SQL。

用法：
    backend/insightql/.venv/Scripts/python.exe scripts/dev/build-120-eval.py

输出：docs/eval/questions-v1.1-120.csv
"""

from __future__ import annotations

import csv
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / "docs" / "eval" / "questions-v0.1.csv"
OUT = ROOT / "docs" / "eval" / "questions-v1.1-120.csv"

D1 = "DATE_SUB(CURRENT_DATE, INTERVAL 1 DAY)"
D7 = "DATE_SUB(CURRENT_DATE, INTERVAL 7 DAY)"
D30 = "DATE_SUB(CURRENT_DATE, INTERVAL 30 DAY)"
TODAY = "CURRENT_DATE"


def ads_window(days: int) -> str:
    return f"dt >= DATE_SUB(CURRENT_DATE, INTERVAL {days} DAY) AND dt < CURRENT_DATE"


def add(
    rows: list[dict],
    qid: str,
    question: str,
    sql: str,
    tables: str,
    metric: str,
    window: str,
    expected: str,
    notes: str = "",
    difficulty: str = "2",
) -> None:
    rows.append(
        {
            "id": qid,
            "dataset": "p1_120",
            "question": question,
            "gold_sql": sql,
            "tables": tables,
            "difficulty": difficulty,
            "metric": metric,
            "time_window": window,
            "caliber_basis": "docs/05-development/metric-caliber-review.md",
            "expected_columns": expected,
            "notes": notes,
            "enabled": "true",
        }
    )


def build() -> list[dict]:
    with BASE.open(encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))

    # ---------- 大盘 / 时间窗口（20）
    add(rows, "Q051", "近 30 天支付 GMV、支付订单数和支付人数是多少？",
        f"SELECT SUM(gmv) AS gmv_paid, SUM(pay_order_cnt) AS pay_order_cnt, SUM(pay_user_cnt) AS pay_user_cnt FROM ads_gmv_overview_day WHERE {ads_window(30)} LIMIT 100",
        "ads_gmv_overview_day", "支付 GMV", "近 30 天", "gmv_paid,pay_order_cnt,pay_user_cnt")
    add(rows, "Q052", "近 30 天日均支付 GMV 是多少？",
        f"SELECT ROUND(SUM(gmv) / COUNT(DISTINCT dt), 2) AS avg_daily_gmv FROM ads_gmv_overview_day WHERE {ads_window(30)} LIMIT 100",
        "ads_gmv_overview_day", "支付 GMV", "近 30 天", "avg_daily_gmv")
    add(rows, "Q053", "近 30 天累计支付订单数是多少？",
        f"SELECT SUM(pay_order_cnt) AS pay_order_cnt FROM ads_gmv_overview_day WHERE {ads_window(30)} LIMIT 100",
        "ads_gmv_overview_day", "支付订单数", "近 30 天", "pay_order_cnt")
    add(rows, "Q054", "近 30 天累计支付人数是多少？",
        f"SELECT SUM(pay_user_cnt) AS pay_user_cnt FROM ads_gmv_overview_day WHERE {ads_window(30)} LIMIT 100",
        "ads_gmv_overview_day", "支付人数", "近 30 天", "pay_user_cnt")
    add(rows, "Q055", "本月至今支付 GMV 是多少？",
        "SELECT SUM(gmv) AS gmv_paid FROM ads_gmv_overview_day WHERE dt >= DATE_FORMAT(CURRENT_DATE, '%Y-%m-01') AND dt < CURRENT_DATE LIMIT 100",
        "ads_gmv_overview_day", "支付 GMV", "本月至今", "gmv_paid")
    add(rows, "Q056", "上月支付 GMV 是多少？",
        "SELECT SUM(gmv) AS gmv_paid FROM ads_gmv_overview_day WHERE dt >= DATE_FORMAT(DATE_SUB(CURRENT_DATE, INTERVAL 1 MONTH), '%Y-%m-01') AND dt < DATE_FORMAT(CURRENT_DATE, '%Y-%m-01') LIMIT 100",
        "ads_gmv_overview_day", "支付 GMV", "上月", "gmv_paid")
    add(rows, "Q057", "昨天支付 GMV 相比前天增长了多少？",
        "SELECT SUM(CASE WHEN dt = DATE_SUB(CURRENT_DATE, INTERVAL 1 DAY) THEN gmv ELSE 0 END) - SUM(CASE WHEN dt = DATE_SUB(CURRENT_DATE, INTERVAL 2 DAY) THEN gmv ELSE 0 END) AS gmv_diff FROM ads_gmv_overview_day WHERE dt IN (DATE_SUB(CURRENT_DATE, INTERVAL 1 DAY), DATE_SUB(CURRENT_DATE, INTERVAL 2 DAY)) LIMIT 100",
        "ads_gmv_overview_day", "支付 GMV", "昨天 vs 前天", "gmv_diff")
    add(rows, "Q058", "近 7 天支付订单数相比上一个 7 天增长了多少？",
        "SELECT SUM(CASE WHEN dt >= DATE_SUB(CURRENT_DATE, INTERVAL 7 DAY) THEN pay_order_cnt ELSE 0 END) - SUM(CASE WHEN dt >= DATE_SUB(CURRENT_DATE, INTERVAL 14 DAY) AND dt < DATE_SUB(CURRENT_DATE, INTERVAL 7 DAY) THEN pay_order_cnt ELSE 0 END) AS order_diff FROM ads_gmv_overview_day WHERE dt >= DATE_SUB(CURRENT_DATE, INTERVAL 14 DAY) AND dt < CURRENT_DATE LIMIT 100",
        "ads_gmv_overview_day", "支付订单数", "近 7 天 vs 上一个 7 天", "order_diff")
    add(rows, "Q059", "近 30 天退款金额和退款率是多少？",
        f"SELECT SUM(refund_amount) AS refund_amount, ROUND(SUM(refund_amount) / NULLIF(SUM(gmv), 0), 4) AS refund_rate FROM ads_gmv_overview_day WHERE {ads_window(30)} LIMIT 100",
        "ads_gmv_overview_day", "退款率", "近 30 天", "refund_amount,refund_rate")
    add(rows, "Q060", "近 30 天直播 GMV 占比是多少？",
        f"SELECT SUM(live_gmv) AS live_gmv, SUM(gmv) AS gmv_paid, ROUND(SUM(live_gmv) / NULLIF(SUM(gmv), 0), 4) AS live_gmv_ratio FROM ads_gmv_overview_day WHERE {ads_window(30)} LIMIT 100",
        "ads_gmv_overview_day", "直播 GMV 占比", "近 30 天", "live_gmv,gmv_paid,live_gmv_ratio")
    add(rows, "Q061", "近 7 天客单价是多少？",
        f"SELECT ROUND(SUM(gmv) / NULLIF(SUM(pay_order_cnt), 0), 2) AS avg_order_value FROM ads_gmv_overview_day WHERE {ads_window(7)} LIMIT 100",
        "ads_gmv_overview_day", "客单价", "近 7 天", "avg_order_value")
    add(rows, "Q062", "近 7 天 GPM 是多少？",
        f"SELECT ROUND(SUM(gmv) / NULLIF(SUM(uv), 0) * 1000, 2) AS gpm FROM dws_anchor_day WHERE dt >= {D7} AND dt < {TODAY} LIMIT 100",
        "dws_anchor_day", "GPM", "近 7 天", "gpm")
    add(rows, "Q063", "昨天各小时的支付 GMV 是多少？",
        f"SELECT hour_no, SUM(gmv) AS gmv_paid FROM dws_room_hour WHERE dt = {D1} GROUP BY hour_no ORDER BY hour_no LIMIT 100",
        "dws_room_hour", "支付 GMV", "昨天", "hour_no,gmv_paid")
    add(rows, "Q064", "近 7 天每天的支付订单数是多少？",
        f"SELECT dt, SUM(pay_order_cnt) AS pay_order_cnt FROM ads_gmv_overview_day WHERE {ads_window(7)} GROUP BY dt ORDER BY dt LIMIT 100",
        "ads_gmv_overview_day", "支付订单数", "近 7 天", "dt,pay_order_cnt")
    add(rows, "Q065", "近 30 天每天的支付 GMV 趋势是什么？",
        f"SELECT dt, SUM(gmv) AS gmv_paid FROM ads_gmv_overview_day WHERE {ads_window(30)} GROUP BY dt ORDER BY dt LIMIT 100",
        "ads_gmv_overview_day", "支付 GMV", "近 30 天", "dt,gmv_paid")
    add(rows, "Q066", "本月至今直播 GMV 是多少？",
        "SELECT SUM(live_gmv) AS live_gmv FROM ads_gmv_overview_day WHERE dt >= DATE_FORMAT(CURRENT_DATE, '%Y-%m-01') AND dt < CURRENT_DATE LIMIT 100",
        "ads_gmv_overview_day", "直播 GMV", "本月至今", "live_gmv")
    add(rows, "Q067", "上月退款金额和退款率是多少？",
        "SELECT SUM(refund_amount) AS refund_amount, ROUND(SUM(refund_amount) / NULLIF(SUM(gmv), 0), 4) AS refund_rate FROM ads_gmv_overview_day WHERE dt >= DATE_FORMAT(DATE_SUB(CURRENT_DATE, INTERVAL 1 MONTH), '%Y-%m-01') AND dt < DATE_FORMAT(CURRENT_DATE, '%Y-%m-01') LIMIT 100",
        "ads_gmv_overview_day", "退款率", "上月", "refund_amount,refund_rate")
    add(rows, "Q068", "近 7 天平均客单价是多少？",
        f"SELECT ROUND(SUM(gmv) / NULLIF(SUM(pay_order_cnt), 0), 2) AS avg_order_value FROM ads_gmv_overview_day WHERE {ads_window(7)} LIMIT 100",
        "ads_gmv_overview_day", "客单价", "近 7 天", "avg_order_value")
    add(rows, "Q069", "近 7 天累计支付人数是多少？",
        f"SELECT SUM(pay_user_cnt) AS pay_user_cnt FROM ads_gmv_overview_day WHERE {ads_window(7)} LIMIT 100",
        "ads_gmv_overview_day", "支付人数", "近 7 天", "pay_user_cnt")
    add(rows, "Q070", "昨天非直播 GMV 是多少？",
        f"SELECT SUM(shelf_gmv) AS shelf_gmv FROM ads_gmv_overview_day WHERE dt = {D1} LIMIT 100",
        "ads_gmv_overview_day", "直播 GMV 占比", "昨天", "shelf_gmv")

    # ---------- 主播 / 机构（20）
    add(rows, "Q071", "近 7 天支付 GMV 最高的 10 位主播是谁？",
        f"SELECT d.anchor_name, SUM(a.gmv) AS gmv_paid FROM dws_anchor_day a JOIN dim_anchor d ON a.anchor_id = d.anchor_id WHERE a.dt >= {D7} AND a.dt < {TODAY} GROUP BY d.anchor_id, d.anchor_name ORDER BY gmv_paid DESC LIMIT 10",
        "dws_anchor_day,dim_anchor", "支付 GMV", "近 7 天", "anchor_name,gmv_paid")
    add(rows, "Q072", "近 30 天支付 GMV 最高的 10 位主播是谁？",
        f"SELECT d.anchor_name, SUM(a.gmv) AS gmv_paid FROM dws_anchor_day a JOIN dim_anchor d ON a.anchor_id = d.anchor_id WHERE a.dt >= {D30} AND a.dt < {TODAY} GROUP BY d.anchor_id, d.anchor_name ORDER BY gmv_paid DESC LIMIT 10",
        "dws_anchor_day,dim_anchor", "支付 GMV", "近 30 天", "anchor_name,gmv_paid")
    add(rows, "Q073", "昨天支付人数最多的 10 位主播是谁？",
        f"SELECT d.anchor_name, SUM(a.pay_user_cnt) AS pay_user_cnt FROM dws_anchor_day a JOIN dim_anchor d ON a.anchor_id = d.anchor_id WHERE a.dt = {D1} GROUP BY d.anchor_id, d.anchor_name ORDER BY pay_user_cnt DESC LIMIT 10",
        "dws_anchor_day,dim_anchor", "支付人数", "昨天", "anchor_name,pay_user_cnt")
    add(rows, "Q074", "昨天退款率最高的 10 位主播是谁？",
        f"SELECT d.anchor_name, ROUND(SUM(a.refund_amount) / NULLIF(SUM(a.gmv), 0), 4) AS refund_rate FROM dws_anchor_day a JOIN dim_anchor d ON a.anchor_id = d.anchor_id WHERE a.dt = {D1} GROUP BY d.anchor_id, d.anchor_name ORDER BY refund_rate DESC LIMIT 10",
        "dws_anchor_day,dim_anchor", "退款率", "昨天", "anchor_name,refund_rate")
    add(rows, "Q075", "昨天 GPM 最高的 10 位主播是谁？",
        f"SELECT d.anchor_name, ROUND(SUM(a.gmv) / NULLIF(SUM(a.uv), 0) * 1000, 2) AS gpm FROM dws_anchor_day a JOIN dim_anchor d ON a.anchor_id = d.anchor_id WHERE a.dt = {D1} GROUP BY d.anchor_id, d.anchor_name ORDER BY gpm DESC LIMIT 10",
        "dws_anchor_day,dim_anchor", "GPM", "昨天", "anchor_name,gpm")
    add(rows, "Q076", "昨天开播时长最长的 10 位主播是谁？",
        f"SELECT d.anchor_name, SUM(a.live_minutes) AS live_minutes FROM dws_anchor_day a JOIN dim_anchor d ON a.anchor_id = d.anchor_id WHERE a.dt = {D1} GROUP BY d.anchor_id, d.anchor_name ORDER BY live_minutes DESC LIMIT 10",
        "dws_anchor_day,dim_anchor", "开播时长", "昨天", "anchor_name,live_minutes")
    add(rows, "Q077", "昨天开播场次最多的 10 位主播是谁？",
        f"SELECT d.anchor_name, SUM(a.session_cnt) AS session_cnt FROM dws_anchor_day a JOIN dim_anchor d ON a.anchor_id = d.anchor_id WHERE a.dt = {D1} GROUP BY d.anchor_id, d.anchor_name ORDER BY session_cnt DESC LIMIT 10",
        "dws_anchor_day,dim_anchor", "开播场次", "昨天", "anchor_name,session_cnt")
    add(rows, "Q078", "近 7 天各主播等级的支付 GMV 和主播人数是多少？",
        f"SELECT d.anchor_level, SUM(a.gmv) AS gmv_paid, COUNT(DISTINCT d.anchor_id) AS anchor_cnt FROM dws_anchor_day a JOIN dim_anchor d ON a.anchor_id = d.anchor_id WHERE a.dt >= {D7} AND a.dt < {TODAY} GROUP BY d.anchor_level ORDER BY gmv_paid DESC LIMIT 100",
        "dws_anchor_day,dim_anchor", "支付 GMV", "近 7 天", "anchor_level,gmv_paid,anchor_cnt")
    add(rows, "Q079", "昨天各主播等级的平均 GPM 是多少？",
        f"SELECT d.anchor_level, ROUND(SUM(a.gmv) / NULLIF(SUM(a.uv), 0) * 1000, 2) AS gpm FROM dws_anchor_day a JOIN dim_anchor d ON a.anchor_id = d.anchor_id WHERE a.dt = {D1} GROUP BY d.anchor_level ORDER BY gpm DESC LIMIT 100",
        "dws_anchor_day,dim_anchor", "GPM", "昨天", "anchor_level,gpm")
    add(rows, "Q080", "昨天各主播等级的平均客单价是多少？",
        f"SELECT d.anchor_level, ROUND(SUM(a.gmv) / NULLIF(SUM(a.pay_order_cnt), 0), 2) AS avg_order_value FROM dws_anchor_day a JOIN dim_anchor d ON a.anchor_id = d.anchor_id WHERE a.dt = {D1} GROUP BY d.anchor_level ORDER BY avg_order_value DESC LIMIT 100",
        "dws_anchor_day,dim_anchor", "客单价", "昨天", "anchor_level,avg_order_value")
    add(rows, "Q081", "近 7 天 S 级主播的支付 GMV 是多少？",
        f"SELECT SUM(a.gmv) AS gmv_paid FROM dws_anchor_day a JOIN dim_anchor d ON a.anchor_id = d.anchor_id WHERE a.dt >= {D7} AND a.dt < {TODAY} AND d.anchor_level = 'S' LIMIT 100",
        "dws_anchor_day,dim_anchor", "支付 GMV", "近 7 天", "gmv_paid")
    add(rows, "Q082", "近 7 天 A 级主播的支付 GMV 是多少？",
        f"SELECT SUM(a.gmv) AS gmv_paid FROM dws_anchor_day a JOIN dim_anchor d ON a.anchor_id = d.anchor_id WHERE a.dt >= {D7} AND a.dt < {TODAY} AND d.anchor_level = 'A' LIMIT 100",
        "dws_anchor_day,dim_anchor", "支付 GMV", "近 7 天", "gmv_paid")
    add(rows, "Q083", "昨天支付 GMV 最高的 10 个机构是哪些？",
        f"SELECT d.agency_name, SUM(a.gmv) AS gmv_paid FROM dws_anchor_day a JOIN dim_anchor d ON a.anchor_id = d.anchor_id WHERE a.dt = {D1} AND d.agency_name <> '' GROUP BY d.agency_name ORDER BY gmv_paid DESC LIMIT 10",
        "dws_anchor_day,dim_anchor", "支付 GMV", "昨天", "agency_name,gmv_paid")
    add(rows, "Q084", "昨天各机构的主播人数是多少？",
        f"SELECT d.agency_name, COUNT(DISTINCT d.anchor_id) AS anchor_cnt FROM dws_anchor_day a JOIN dim_anchor d ON a.anchor_id = d.anchor_id WHERE a.dt = {D1} AND d.agency_name <> '' GROUP BY d.agency_name ORDER BY anchor_cnt DESC LIMIT 100",
        "dws_anchor_day,dim_anchor", "主播人数", "昨天", "agency_name,anchor_cnt")
    add(rows, "Q085", "近 7 天支付订单数最多的 10 位主播是谁？",
        f"SELECT d.anchor_name, SUM(a.pay_order_cnt) AS pay_order_cnt FROM dws_anchor_day a JOIN dim_anchor d ON a.anchor_id = d.anchor_id WHERE a.dt >= {D7} AND a.dt < {TODAY} GROUP BY d.anchor_id, d.anchor_name ORDER BY pay_order_cnt DESC LIMIT 10",
        "dws_anchor_day,dim_anchor", "支付订单数", "近 7 天", "anchor_name,pay_order_cnt")
    add(rows, "Q086", "昨天观看 UV 最高的 10 位主播是谁？",
        f"SELECT d.anchor_name, SUM(a.uv) AS uv FROM dws_anchor_day a JOIN dim_anchor d ON a.anchor_id = d.anchor_id WHERE a.dt = {D1} GROUP BY d.anchor_id, d.anchor_name ORDER BY uv DESC LIMIT 10",
        "dws_anchor_day,dim_anchor", "观看 UV", "昨天", "anchor_name,uv")
    add(rows, "Q087", "昨天峰值同时在线最高的 10 位主播是谁？",
        f"SELECT d.anchor_name, MAX(a.peak_online) AS peak_online FROM dws_anchor_day a JOIN dim_anchor d ON a.anchor_id = d.anchor_id WHERE a.dt = {D1} GROUP BY d.anchor_id, d.anchor_name ORDER BY peak_online DESC LIMIT 10",
        "dws_anchor_day,dim_anchor", "峰值在线", "昨天", "anchor_name,peak_online")
    add(rows, "Q088", "近 7 天退款金额最高的 10 位主播是谁？",
        f"SELECT d.anchor_name, SUM(a.refund_amount) AS refund_amount FROM dws_anchor_day a JOIN dim_anchor d ON a.anchor_id = d.anchor_id WHERE a.dt >= {D7} AND a.dt < {TODAY} GROUP BY d.anchor_id, d.anchor_name ORDER BY refund_amount DESC LIMIT 10",
        "dws_anchor_day,dim_anchor", "退款金额", "近 7 天", "anchor_name,refund_amount")
    add(rows, "Q089", "昨天各主播等级的开播场次总数是多少？",
        f"SELECT d.anchor_level, SUM(a.session_cnt) AS session_cnt FROM dws_anchor_day a JOIN dim_anchor d ON a.anchor_id = d.anchor_id WHERE a.dt = {D1} GROUP BY d.anchor_level ORDER BY session_cnt DESC LIMIT 100",
        "dws_anchor_day,dim_anchor", "开播场次", "昨天", "anchor_level,session_cnt")
    add(rows, "Q090", "近 7 天各主播等级的平均开播时长是多少分钟？",
        f"SELECT d.anchor_level, ROUND(SUM(a.live_minutes) / NULLIF(SUM(a.session_cnt), 0), 2) AS avg_duration_min FROM dws_anchor_day a JOIN dim_anchor d ON a.anchor_id = d.anchor_id WHERE a.dt >= {D7} AND a.dt < {TODAY} GROUP BY d.anchor_level ORDER BY avg_duration_min DESC LIMIT 100",
        "dws_anchor_day,dim_anchor", "开播时长", "近 7 天", "anchor_level,avg_duration_min")

    # ---------- 直播间 / 场次（15）
    add(rows, "Q091", "昨天支付 GMV 最高的 10 个直播间是哪些？",
        f"SELECT r.room_name, SUM(s.gmv) AS gmv_paid FROM dws_live_session_stat s JOIN dim_room r ON s.room_id = r.room_id WHERE s.dt = {D1} GROUP BY r.room_id, r.room_name ORDER BY gmv_paid DESC LIMIT 10",
        "dws_live_session_stat,dim_room", "支付 GMV", "昨天", "room_name,gmv_paid")
    add(rows, "Q092", "昨天观看 UV 最高的 10 个直播间是哪些？",
        f"SELECT r.room_name, SUM(s.uv) AS uv FROM dws_live_session_stat s JOIN dim_room r ON s.room_id = r.room_id WHERE s.dt = {D1} GROUP BY r.room_id, r.room_name ORDER BY uv DESC LIMIT 10",
        "dws_live_session_stat,dim_room", "观看 UV", "昨天", "room_name,uv")
    add(rows, "Q093", "昨天转化率最高的 10 个直播间是哪些？",
        f"SELECT r.room_name, ROUND(SUM(s.pay_user_cnt) / NULLIF(SUM(s.uv), 0), 4) AS conversion_rate FROM dws_live_session_stat s JOIN dim_room r ON s.room_id = r.room_id WHERE s.dt = {D1} GROUP BY r.room_id, r.room_name ORDER BY conversion_rate DESC LIMIT 10",
        "dws_live_session_stat,dim_room", "转化率", "昨天", "room_name,conversion_rate")
    add(rows, "Q094", "昨天 GPM 最高的 10 个直播间是哪些？",
        f"SELECT r.room_name, ROUND(SUM(s.gmv) / NULLIF(SUM(s.uv), 0) * 1000, 2) AS gpm FROM dws_live_session_stat s JOIN dim_room r ON s.room_id = r.room_id WHERE s.dt = {D1} GROUP BY r.room_id, r.room_name ORDER BY gpm DESC LIMIT 10",
        "dws_live_session_stat,dim_room", "GPM", "昨天", "room_name,gpm")
    add(rows, "Q095", "昨天人均停留时长最长的 10 个直播间是哪些？",
        f"SELECT r.room_name, ROUND(AVG(s.avg_stay_sec), 2) AS avg_stay_sec FROM dws_live_session_stat s JOIN dim_room r ON s.room_id = r.room_id WHERE s.dt = {D1} GROUP BY r.room_id, r.room_name ORDER BY avg_stay_sec DESC LIMIT 10",
        "dws_live_session_stat,dim_room", "人均停留", "昨天", "room_name,avg_stay_sec")
    add(rows, "Q096", "昨天退款率最高的 10 个直播间是哪些？",
        f"SELECT r.room_name, ROUND(SUM(s.refund_amount) / NULLIF(SUM(s.gmv), 0), 4) AS refund_rate FROM dws_live_session_stat s JOIN dim_room r ON s.room_id = r.room_id WHERE s.dt = {D1} GROUP BY r.room_id, r.room_name ORDER BY refund_rate DESC LIMIT 10",
        "dws_live_session_stat,dim_room", "退款率", "昨天", "room_name,refund_rate")
    add(rows, "Q097", "近 7 天各直播间的支付 GMV 是多少？",
        f"SELECT r.room_name, SUM(s.gmv) AS gmv_paid FROM dws_live_session_stat s JOIN dim_room r ON s.room_id = r.room_id WHERE s.dt >= {D7} AND s.dt < {TODAY} GROUP BY r.room_id, r.room_name ORDER BY gmv_paid DESC LIMIT 100",
        "dws_live_session_stat,dim_room", "支付 GMV", "近 7 天", "room_name,gmv_paid")
    add(rows, "Q098", "昨天支付 GMV 最高的 10 个直播间小时段是哪些？",
        f"SELECT room_id, hour_no, SUM(gmv) AS gmv_paid FROM dws_room_hour WHERE dt = {D1} GROUP BY room_id, hour_no ORDER BY gmv_paid DESC LIMIT 10",
        "dws_room_hour", "支付 GMV", "昨天", "room_id,hour_no,gmv_paid")
    add(rows, "Q099", "昨天 20 点至 22 点支付 GMV 最高的 5 个直播间是哪些？",
        f"SELECT room_id, SUM(gmv) AS gmv_paid FROM dws_room_hour WHERE dt = {D1} AND hour_no BETWEEN 20 AND 22 GROUP BY room_id ORDER BY gmv_paid DESC LIMIT 5",
        "dws_room_hour", "支付 GMV", "昨天 20-22 点", "room_id,gmv_paid")
    add(rows, "Q100", "昨天加购件数最多的 10 个直播间是哪些？",
        f"SELECT r.room_name, SUM(s.add_cart_cnt) AS add_cart_cnt FROM dws_live_session_stat s JOIN dim_room r ON s.room_id = r.room_id WHERE s.dt = {D1} GROUP BY r.room_id, r.room_name ORDER BY add_cart_cnt DESC LIMIT 10",
        "dws_live_session_stat,dim_room", "加购件数", "昨天", "room_name,add_cart_cnt")
    add(rows, "Q101", "昨天评论数最多的 10 个直播间是哪些？",
        f"SELECT r.room_name, SUM(s.comment_cnt) AS comment_cnt FROM dws_live_session_stat s JOIN dim_room r ON s.room_id = r.room_id WHERE s.dt = {D1} GROUP BY r.room_id, r.room_name ORDER BY comment_cnt DESC LIMIT 10",
        "dws_live_session_stat,dim_room", "评论数", "昨天", "room_name,comment_cnt")
    add(rows, "Q102", "昨天新增关注最多的 10 个直播间是哪些？",
        f"SELECT r.room_name, SUM(s.follow_cnt) AS follow_cnt FROM dws_live_session_stat s JOIN dim_room r ON s.room_id = r.room_id WHERE s.dt = {D1} GROUP BY r.room_id, r.room_name ORDER BY follow_cnt DESC LIMIT 10",
        "dws_live_session_stat,dim_room", "新增关注", "昨天", "room_name,follow_cnt")
    add(rows, "Q103", "昨天支付订单数最多的 10 个直播间是哪些？",
        f"SELECT r.room_name, SUM(s.pay_order_cnt) AS pay_order_cnt FROM dws_live_session_stat s JOIN dim_room r ON s.room_id = r.room_id WHERE s.dt = {D1} GROUP BY r.room_id, r.room_name ORDER BY pay_order_cnt DESC LIMIT 10",
        "dws_live_session_stat,dim_room", "支付订单数", "昨天", "room_name,pay_order_cnt")
    add(rows, "Q104", "昨天支付人数最多的 10 个直播间是哪些？",
        f"SELECT r.room_name, SUM(s.pay_user_cnt) AS pay_user_cnt FROM dws_live_session_stat s JOIN dim_room r ON s.room_id = r.room_id WHERE s.dt = {D1} GROUP BY r.room_id, r.room_name ORDER BY pay_user_cnt DESC LIMIT 10",
        "dws_live_session_stat,dim_room", "支付人数", "昨天", "room_name,pay_user_cnt")
    add(rows, "Q105", "近 7 天开播场次最多的 10 个直播间是哪些？",
        f"SELECT r.room_name, COUNT(*) AS session_cnt FROM dws_live_session_stat s JOIN dim_room r ON s.room_id = r.room_id WHERE s.dt >= {D7} AND s.dt < {TODAY} GROUP BY r.room_id, r.room_name ORDER BY session_cnt DESC LIMIT 10",
        "dws_live_session_stat,dim_room", "开播场次", "近 7 天", "room_name,session_cnt")

    # ---------- 商品 / 类目 / 品牌（15）
    add(rows, "Q106", "昨天支付 GMV 最高的 10 个二级类目是哪些？",
        f"SELECT p.category_l2, SUM(d.gmv) AS gmv_paid FROM dws_product_day d JOIN dim_product p ON d.product_id = p.product_id WHERE d.dt = {D1} GROUP BY p.category_l2 ORDER BY gmv_paid DESC LIMIT 10",
        "dws_product_day,dim_product", "支付 GMV", "昨天", "category_l2,gmv_paid")
    add(rows, "Q107", "昨天支付 GMV 最高的 10 个品牌是哪些？",
        f"SELECT p.brand_name, SUM(d.gmv) AS gmv_paid FROM dws_product_day d JOIN dim_product p ON d.product_id = p.product_id WHERE d.dt = {D1} GROUP BY p.brand_name ORDER BY gmv_paid DESC LIMIT 10",
        "dws_product_day,dim_product", "支付 GMV", "昨天", "brand_name,gmv_paid")
    add(rows, "Q108", "昨天退款率最高的 10 个品牌是哪些？",
        f"SELECT p.brand_name, ROUND(SUM(d.refund_amount) / NULLIF(SUM(d.gmv), 0), 4) AS refund_rate FROM dws_product_day d JOIN dim_product p ON d.product_id = p.product_id WHERE d.dt = {D1} GROUP BY p.brand_name ORDER BY refund_rate DESC LIMIT 10",
        "dws_product_day,dim_product", "退款率", "昨天", "brand_name,refund_rate")
    add(rows, "Q109", "近 7 天支付 GMV 最高的 10 个商品是哪些？",
        f"SELECT p.product_name, SUM(d.gmv) AS gmv_paid FROM dws_product_day d JOIN dim_product p ON d.product_id = p.product_id WHERE d.dt >= {D7} AND d.dt < {TODAY} GROUP BY p.product_id, p.product_name ORDER BY gmv_paid DESC LIMIT 10",
        "dws_product_day,dim_product", "支付 GMV", "近 7 天", "product_name,gmv_paid")
    add(rows, "Q110", "近 7 天支付件数最多的 10 个商品是哪些？",
        f"SELECT p.product_name, SUM(d.pay_item_cnt) AS pay_item_cnt FROM dws_product_day d JOIN dim_product p ON d.product_id = p.product_id WHERE d.dt >= {D7} AND d.dt < {TODAY} GROUP BY p.product_id, p.product_name ORDER BY pay_item_cnt DESC LIMIT 10",
        "dws_product_day,dim_product", "支付件数", "近 7 天", "product_name,pay_item_cnt")
    add(rows, "Q111", "昨天退款金额最高的 10 个商品是哪些？",
        f"SELECT p.product_name, SUM(d.refund_amount) AS refund_amount FROM dws_product_day d JOIN dim_product p ON d.product_id = p.product_id WHERE d.dt = {D1} GROUP BY p.product_id, p.product_name ORDER BY refund_amount DESC LIMIT 10",
        "dws_product_day,dim_product", "退款金额", "昨天", "product_name,refund_amount")
    add(rows, "Q112", "昨天各一级类目的支付件数是多少？",
        f"SELECT p.category_l1, SUM(d.pay_item_cnt) AS pay_item_cnt FROM dws_product_day d JOIN dim_product p ON d.product_id = p.product_id WHERE d.dt = {D1} GROUP BY p.category_l1 ORDER BY pay_item_cnt DESC LIMIT 100",
        "dws_product_day,dim_product", "支付件数", "昨天", "category_l1,pay_item_cnt")
    add(rows, "Q113", "近 30 天各一级类目的支付 GMV 是多少？",
        f"SELECT p.category_l1, SUM(d.gmv) AS gmv_paid FROM dws_product_day d JOIN dim_product p ON d.product_id = p.product_id WHERE d.dt >= {D30} AND d.dt < {TODAY} GROUP BY p.category_l1 ORDER BY gmv_paid DESC LIMIT 100",
        "dws_product_day,dim_product", "支付 GMV", "近 30 天", "category_l1,gmv_paid")
    add(rows, "Q114", "昨天支付订单数最多的 10 个品牌是哪些？",
        f"SELECT p.brand_name, SUM(d.pay_item_cnt) AS pay_item_cnt FROM dws_product_day d JOIN dim_product p ON d.product_id = p.product_id WHERE d.dt = {D1} GROUP BY p.brand_name ORDER BY pay_item_cnt DESC LIMIT 10",
        "dws_product_day,dim_product", "支付件数", "昨天", "brand_name,pay_item_cnt")
    add(rows, "Q115", "昨天退款率最高的 10 个二级类目是哪些？",
        f"SELECT p.category_l2, ROUND(SUM(d.refund_amount) / NULLIF(SUM(d.gmv), 0), 4) AS refund_rate FROM dws_product_day d JOIN dim_product p ON d.product_id = p.product_id WHERE d.dt = {D1} GROUP BY p.category_l2 ORDER BY refund_rate DESC LIMIT 10",
        "dws_product_day,dim_product", "退款率", "昨天", "category_l2,refund_rate")
    add(rows, "Q116", "近 7 天加购件数最多的 10 个商品是哪些？",
        f"SELECT p.product_name, SUM(d.add_cart_cnt) AS add_cart_cnt FROM dws_product_day d JOIN dim_product p ON d.product_id = p.product_id WHERE d.dt >= {D7} AND d.dt < {TODAY} GROUP BY p.product_id, p.product_name ORDER BY add_cart_cnt DESC LIMIT 10",
        "dws_product_day,dim_product", "加购件数", "近 7 天", "product_name,add_cart_cnt")
    add(rows, "Q117", "昨天客单价最高的 10 个商品是哪些？",
        f"SELECT p.product_name, ROUND(SUM(d.gmv) / NULLIF(SUM(d.pay_item_cnt), 0), 2) AS avg_price FROM dws_product_day d JOIN dim_product p ON d.product_id = p.product_id WHERE d.dt = {D1} GROUP BY p.product_id, p.product_name ORDER BY avg_price DESC LIMIT 10",
        "dws_product_day,dim_product", "客单价", "昨天", "product_name,avg_price")
    add(rows, "Q118", "近 30 天支付 GMV 最高的 10 个品牌是哪些？",
        f"SELECT p.brand_name, SUM(d.gmv) AS gmv_paid FROM dws_product_day d JOIN dim_product p ON d.product_id = p.product_id WHERE d.dt >= {D30} AND d.dt < {TODAY} GROUP BY p.brand_name ORDER BY gmv_paid DESC LIMIT 10",
        "dws_product_day,dim_product", "支付 GMV", "近 30 天", "brand_name,gmv_paid")
    add(rows, "Q119", "昨天各一级类目的退款金额是多少？",
        f"SELECT p.category_l1, SUM(d.refund_amount) AS refund_amount FROM dws_product_day d JOIN dim_product p ON d.product_id = p.product_id WHERE d.dt = {D1} GROUP BY p.category_l1 ORDER BY refund_amount DESC LIMIT 100",
        "dws_product_day,dim_product", "退款金额", "昨天", "category_l1,refund_amount")
    add(rows, "Q120", "近 7 天支付 GMV 最高的 10 个二级类目是哪些？",
        f"SELECT p.category_l2, SUM(d.gmv) AS gmv_paid FROM dws_product_day d JOIN dim_product p ON d.product_id = p.product_id WHERE d.dt >= {D7} AND d.dt < {TODAY} GROUP BY p.category_l2 ORDER BY gmv_paid DESC LIMIT 10",
        "dws_product_day,dim_product", "支付 GMV", "近 7 天", "category_l2,gmv_paid")

    return rows


def main() -> int:
    rows = build()
    if len(rows) != 120:
        raise SystemExit(f"期望 120 题，实际 {len(rows)}")
    fields = list(rows[0].keys())
    with OUT.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    print(f"写入 {OUT}：{len(rows)} 题")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())