import os
from datetime import datetime

import psycopg

import athlete

ASK = """Write today's insight for the athlete. It is {time} now.

Look at last night, the last 7 days next to what is usual, the workouts, the meals and the weight.
Pick the ONE thing that is most useful to know right now.

Write exactly two parts:
- First line: the point in 8 words or fewer.
- Then one or two short sentences, 35 words at most: what you saw, with one or two numbers, and what to do about it.

Rules:
- Plain words, as if you were talking to a friend. No HRV, REM or other jargon. No greeting, lists or markdown.
- A program in Hevy decides which day he trains what, so never tell him which muscles or workout to do. The app already says whether to go heavier, the same or lighter. Don't repeat or contradict that.
- Only call something a pattern after at least 4 examples. With little data, talk about last night, yesterday or today.
- Check today's meals and workouts first. Never ask for something that is already logged today.
- Today isn't over, so a low total so far is not a problem by itself. Late in the evening, give advice for tomorrow.
- A day without meals or workouts in the data may just not be logged.
- If it is about food, name a real food and an amount, not only grams.
- Don't repeat these insights from other days: {old}
{before}"""

# An insight is old when a meal was logged or a workout ended after it was written, or when mark_old() was called
IS_OLD = """(created_at < COALESCE((SELECT MAX(eaten_at) FROM meals), '-infinity')
  OR created_at < COALESCE((SELECT MAX(end_time) FROM workout_sets WHERE end_time <= now()), '-infinity')
  OR created_at < TIMESTAMPTZ '2001-01-01')"""


def mark_old():
    """For changes that leave no newer time behind, like a deleted meal or a workout edited in Hevy."""
    with psycopg.connect(os.getenv("DATABASE_URL")) as conn:
        conn.execute("UPDATE insights SET created_at = '2000-01-01' WHERE day = %s",
                     [datetime.now(athlete.FLORIDA).date()])


def make(rewrite=True):
    """Returns today's insight. Writes it if there is none, or if something new came in since."""
    now = datetime.now(athlete.FLORIDA)
    today = now.date()
    with psycopg.connect(os.getenv("DATABASE_URL")) as conn:
        done = conn.execute(f"SELECT title, text, {IS_OLD} FROM insights WHERE day = %s", [today]).fetchone()
        if done and not (rewrite and done[2]):
            return {"day": today, "title": done[0], "text": done[1]}
        slept = conn.execute(
            "SELECT 1 FROM daily_health WHERE day = %s AND sleep_hours IS NOT NULL", [today]).fetchone()
        if now.hour < 5 or not (slept or done):
            return None
        old = [r[0] for r in conn.execute(
            "SELECT title FROM insights WHERE day < %s ORDER BY day DESC LIMIT 7", [today])]

    before = f'- This replaces the one from earlier today, which may be out of date now: "{done[0]} {done[1]}"' if done else ""
    question = ASK.format(time=now.strftime("%I:%M %p").lstrip("0"), old=old or "none yet", before=before)
    answer = athlete.ask(question, coach=True)["answer"].strip()
    title, _, text = answer.partition("\n")
    title, text = title.strip(" *#"), " ".join(text.split())
    if not text or len(title) > 120 or len(text) > 600 or "[CUT OFF]" in answer:
        return None

    # Saved with the time it started, so a meal logged while Claude was writing still counts as new
    with psycopg.connect(os.getenv("DATABASE_URL")) as conn:
        conn.execute("""INSERT INTO insights (day, title, text, created_at) VALUES (%s, %s, %s, %s)
                        ON CONFLICT (day) DO UPDATE SET title = EXCLUDED.title, text = EXCLUDED.text,
                          created_at = EXCLUDED.created_at""", [today, title, text, now])
    return {"day": today, "title": title, "text": text}
