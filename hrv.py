"""HRV while he sleeps. The iPhone sends each reading with its time, and only the ones from the night count."""
import os
from datetime import datetime

import psycopg

import athlete

NAME = "heart_rate_variability"
FORMATS = ("%Y-%m-%d %H:%M:%S %z", "%Y-%m-%d %I:%M:%S %p %z")


def when(text):
    for f in FORMATS:
        try:
            return datetime.strptime(" ".join(str(text).split()), f)
        except ValueError:
            pass


def split(metrics):
    """Takes the single HRV readings out. A daily average always has the time 00:00:00, so it stays."""
    rest, readings = [], {}
    for m in metrics:
        times = [(when(p.get("date")), p.get("qty")) for p in m["data"]] if m["name"] == NAME else []
        if any(t and t.strftime("%H%M%S") != "000000" for t, _ in times):
            readings.update({t: float(ms) for t, ms in times if t and ms and 0 < ms < 400})
        else:
            rest.append(m)
    return rest, readings


def save(readings):
    with psycopg.connect(os.getenv("DATABASE_URL")) as conn:
        if not readings and not conn.execute("SELECT to_regclass('public.hrv_readings')").fetchone()[0]:
            return
        conn.execute("CREATE TABLE IF NOT EXISTS hrv_readings (at timestamptz PRIMARY KEY, ms numeric NOT NULL)")
        conn.execute("ALTER TABLE hrv_readings ENABLE ROW LEVEL SECURITY")
        have = {r[0] for r in conn.execute("SELECT column_name FROM information_schema.columns "
                                           "WHERE table_schema = 'public' AND table_name = 'daily_health'")}
        for column, kind in {**athlete.NIGHT, "hrv_sleep": "numeric", "hrv_sleep_n": "int"}.items():
            if column not in have:
                conn.execute(f"ALTER TABLE daily_health ADD COLUMN IF NOT EXISTS {column} {kind}")
        if readings:
            conn.execute("INSERT INTO hrv_readings (at, ms) SELECT * FROM unnest(%s::timestamptz[], %s::numeric[]) "
                         "ON CONFLICT (at) DO UPDATE SET ms = EXCLUDED.ms", [list(readings), list(readings.values())])
        # Average of the readings between falling asleep and waking up. One reading alone is too shaky to use.
        conn.execute("""
            UPDATE daily_health d SET hrv_sleep = n.ms, hrv_sleep_n = n.readings
            FROM (SELECT h.day, round(avg(r.ms), 1) AS ms, count(*) AS readings
                  FROM daily_health h JOIN hrv_readings r ON r.at BETWEEN h.sleep_start AND h.sleep_end
                  GROUP BY h.day HAVING count(*) >= 2) n
            WHERE d.day = n.day AND (d.hrv_sleep, d.hrv_sleep_n) IS DISTINCT FROM (n.ms, n.readings::int)""")
