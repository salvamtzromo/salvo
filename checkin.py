"""The morning question: how do you feel, and what happened yesterday. One row per day."""
import os
from datetime import datetime

import psycopg
from psycopg.rows import dict_row

import athlete

HABITS = ("alcohol", "caffeine", "dinner", "stress", "sore")

# Only runs the first time. Claude can read the table but never change it, like the others
TABLE = """
CREATE TABLE IF NOT EXISTS checkins (
  day        date PRIMARY KEY,
  feel       smallint NOT NULL CHECK (feel BETWEEN 1 AND 5),
  habits     text[] NOT NULL DEFAULT '{}',
  blind      boolean NOT NULL DEFAULT false,  -- true when he answered before seeing his score
  created_at timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE checkins ENABLE ROW LEVEL SECURITY;
GRANT SELECT ON checkins TO claude_reader;
DROP POLICY IF EXISTS reader_select ON checkins;
CREATE POLICY reader_select ON checkins FOR SELECT TO claude_reader USING (true);
"""


def connect():
    conn = psycopg.connect(os.getenv("DATABASE_URL"), row_factory=dict_row)
    if conn.execute("SELECT to_regclass('public.checkins') AS there").fetchone()["there"] is None:
        conn.execute(TABLE)
    return conn


def get():
    with connect() as conn:
        return conn.execute("SELECT day, feel, habits, blind FROM checkins ORDER BY day DESC LIMIT 120").fetchall()


def save(feel, habits, blind):
    today = datetime.now(athlete.FLORIDA).date()
    with connect() as conn:
        # A new number after seeing the score doesn't count as blind anymore. Only changing the habits keeps it
        return conn.execute("""
            INSERT INTO checkins (day, feel, habits, blind) VALUES (%s, %s, %s, %s)
            ON CONFLICT (day) DO UPDATE SET feel = EXCLUDED.feel, habits = EXCLUDED.habits,
              blind = checkins.blind AND checkins.feel = EXCLUDED.feel
            RETURNING day, feel, habits, blind""", [today, feel, [h for h in HABITS if h in habits], blind]).fetchone()
