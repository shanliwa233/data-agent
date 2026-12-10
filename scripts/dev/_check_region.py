import pymysql

conn = pymysql.connect(
    host="127.0.0.1",
    port=3307,
    user="t2sql_ro",
    password="dev_live_dw_ro_pwd",
    database="live_dw",
    charset="utf8mb4",
)
cur = conn.cursor()
cur.execute("SELECT region, COUNT(*) FROM dim_anchor GROUP BY region")
print("dim_anchor", cur.fetchall())
cur.execute(
    "SELECT COUNT(DISTINCT a.anchor_id) FROM dws_anchor_day a "
    "WHERE a.dt=DATE_SUB(CURDATE(), INTERVAL 1 DAY) AND a.region=%s",
    ("华东",),
)
print("east_yesterday", cur.fetchone())
cur.execute("SELECT region, COUNT(*) FROM dws_anchor_day GROUP BY region")
print("dws_anchor_day", cur.fetchall())