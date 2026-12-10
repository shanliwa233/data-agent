import csv
from pathlib import Path

p = Path("docs/eval/questions-v0.1.csv")
rows = list(csv.DictReader(p.open(encoding="utf-8")))
fix = {
    "Q011": (
        "SELECT d.anchor_name, SUM(a.gmv) AS gmv FROM dws_anchor_day a JOIN dim_anchor d ON a.anchor_id = d.anchor_id WHERE a.dt = DATE_SUB(CURRENT_DATE, INTERVAL 1 DAY) GROUP BY d.anchor_id, d.anchor_name ORDER BY gmv DESC LIMIT 10",
        "anchor_name,gmv",
    ),
    "Q012": (
        "SELECT d.anchor_name, SUM(a.gmv) AS gmv, SUM(a.uv) AS uv, ROUND(SUM(a.gmv) / NULLIF(SUM(a.uv), 0) * 1000, 2) AS gpm FROM dws_anchor_day a JOIN dim_anchor d ON a.anchor_id = d.anchor_id WHERE a.dt = DATE_SUB(CURRENT_DATE, INTERVAL 1 DAY) GROUP BY d.anchor_id, d.anchor_name HAVING gpm IS NOT NULL ORDER BY gpm DESC LIMIT 5",
        "anchor_name,gmv,uv,gpm",
    ),
}
for r in rows:
    if r["id"] in fix:
        r["gold_sql"], r["expected_columns"] = fix[r["id"]]
w = csv.DictWriter(p.open("w", encoding="utf-8", newline=""), fieldnames=list(rows[0].keys()))
w.writeheader()
w.writerows(rows)
print("ok")