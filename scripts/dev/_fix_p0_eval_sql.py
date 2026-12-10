import csv
from pathlib import Path

path = Path("docs/eval/questions-v0.1.csv")
with path.open(encoding="utf-8") as fh:
    rows = list(csv.DictReader(fh))

updates = {
    "Q001": (
        "SELECT SUM(gmv) AS gmv, SUM(pay_order_cnt) AS pay_order_cnt, SUM(pay_user_cnt) AS pay_user_cnt FROM ads_gmv_overview_day WHERE dt = DATE_SUB(CURRENT_DATE, INTERVAL 1 DAY) LIMIT 100",
        "gmv,pay_order_cnt,pay_user_cnt",
    ),
    "Q002": (
        "SELECT SUM(gmv) AS gmv, SUM(pay_order_cnt) AS pay_order_cnt, ROUND(SUM(gmv) / NULLIF(SUM(pay_order_cnt), 0), 2) AS avg_order_value FROM ads_gmv_overview_day WHERE dt = DATE_SUB(CURRENT_DATE, INTERVAL 1 DAY) LIMIT 100",
        "gmv,pay_order_cnt,avg_order_value",
    ),
    "Q003": (
        "SELECT SUM(refund_amount) AS refund_amount, ROUND(SUM(refund_amount) / NULLIF(SUM(gmv), 0), 4) AS refund_rate, SUM(gmv) AS gmv FROM ads_gmv_overview_day WHERE dt = DATE_SUB(CURRENT_DATE, INTERVAL 1 DAY) LIMIT 100",
        "refund_amount,refund_rate,gmv",
    ),
    "Q004": (
        "SELECT SUM(live_gmv) AS live_gmv, SUM(shelf_gmv) AS shelf_gmv, ROUND(SUM(live_gmv) / NULLIF(SUM(gmv), 0), 4) AS live_gmv_ratio FROM ads_gmv_overview_day WHERE dt = DATE_SUB(CURRENT_DATE, INTERVAL 1 DAY) LIMIT 100",
        "live_gmv,shelf_gmv,live_gmv_ratio",
    ),
    "Q006": (
        "SELECT dt, SUM(gmv) AS gmv FROM ads_gmv_overview_day WHERE dt BETWEEN DATE_SUB(CURRENT_DATE, INTERVAL 7 DAY) AND DATE_SUB(CURRENT_DATE, INTERVAL 1 DAY) GROUP BY dt ORDER BY dt LIMIT 100",
        "dt,gmv",
    ),
    "Q007": (
        "SELECT SUM(gmv) AS total_gmv, ROUND(SUM(gmv) / COUNT(DISTINCT dt), 2) AS avg_daily_gmv FROM ads_gmv_overview_day WHERE dt BETWEEN DATE_SUB(CURRENT_DATE, INTERVAL 7 DAY) AND DATE_SUB(CURRENT_DATE, INTERVAL 1 DAY) LIMIT 100",
        "total_gmv,avg_daily_gmv",
    ),
    "Q030": (
        "SELECT cur.live_gmv AS live_gmv, prev.live_gmv AS last_week_live_gmv, ROUND((cur.live_gmv - prev.live_gmv) / NULLIF(prev.live_gmv, 0), 4) AS growth_rate FROM (SELECT SUM(live_gmv) AS live_gmv FROM ads_gmv_overview_day WHERE dt = DATE_SUB(CURRENT_DATE, INTERVAL 1 DAY)) cur CROSS JOIN (SELECT SUM(live_gmv) AS live_gmv FROM ads_gmv_overview_day WHERE dt = DATE_SUB(CURRENT_DATE, INTERVAL 8 DAY)) prev LIMIT 100",
        "live_gmv,last_week_live_gmv,growth_rate",
    ),
}

for row in rows:
    if row["id"] in updates:
        row["gold_sql"], row["expected_columns"] = updates[row["id"]]

with path.open("w", encoding="utf-8", newline="") as fh:
    writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
    writer.writeheader()
    writer.writerows(rows)
print("updated", len(updates), "rows")