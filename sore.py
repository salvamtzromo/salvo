"""Muscles he says are still sore. It counts for that day only, so tomorrow the app asks nothing and starts clean."""
import os
from datetime import datetime

import psycopg
from psycopg.rows import dict_row

import athlete

MUSCLES = ("chest", "deltoids", "triceps", "biceps", "forearm", "upper-back", "trapezius", "lower-back", "abs",
           "obliques", "quadriceps", "hamstring", "gluteal", "adductors", "calves")

TABLE = """
CREATE TABLE IF NOT EXISTS sore (
  day    date NOT NULL,
  muscle text NOT NULL,
  PRIMARY KEY (day, muscle)
);
ALTER TABLE sore ENABLE ROW LEVEL SECURITY;
GRANT SELECT ON sore TO claude_reader;
DROP POLICY IF EXISTS reader_select ON sore;
CREATE POLICY reader_select ON sore FOR SELECT TO claude_reader USING (true);
"""


def connect():
    conn = psycopg.connect(os.getenv("DATABASE_URL"), row_factory=dict_row)
    if conn.execute("SELECT to_regclass('public.sore') AS there").fetchone()["there"] is None:
        conn.execute(TABLE)
    return conn


def get():
    """Today's sore muscles."""
    with connect() as conn:
        return [r["muscle"] for r in conn.execute("SELECT muscle FROM sore WHERE day = %s ORDER BY muscle",
                                                  [datetime.now(athlete.FLORIDA).date()])]


def save(muscle, on):
    today = datetime.now(athlete.FLORIDA).date()
    with connect() as conn:
        if on:
            conn.execute("INSERT INTO sore (day, muscle) VALUES (%s, %s) ON CONFLICT DO NOTHING", [today, muscle])
        else:
            conn.execute("DELETE FROM sore WHERE day = %s AND muscle = %s", [today, muscle])
    return get()
