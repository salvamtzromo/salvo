import json
import os
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import psycopg
import requests
from anthropic import Anthropic
from dotenv import load_dotenv

load_dotenv(Path(__file__).with_name(".env"), override=True)
FLORIDA = ZoneInfo("America/New_York")
MODEL = "claude-sonnet-5-6"


# ---------- PART 1: Hevy to database ----------

def get_all_workouts():
    workouts, page = [], 1
    while True:
        r = requests.get(
            "https://api.hevyapp.com/v1/workouts",
            headers={"api-key": os.getenv("HEVY_API_KEY")},
            params={"page": page, "pageSize": 10},
            timeout=30,
        )
        r.raise_for_status()
        data = r.json()
        workouts.extend(data["workouts"])
        if page >= data["page_count"]:
            return workouts
        page += 1


def make_rows(workouts):
    rows = []
    for w in workouts:
        for ex in w["exercises"]:
            for s in ex["sets"]:
                kg = s["weight_kg"]
                rows.append({
                    "workout_id": w["id"],
                    "exercise_index": ex["index"],
                    "set_number": s["index"] + 1,
                    "workout_title": w["title"],
                    "start_time": w["start_time"],
                    "end_time": w.get("end_time"),
                    "exercise": ex["title"],
                    "set_type": s["type"],
                    "weight_lb": round(kg * 2.20462, 1) if kg is not None else None,
                    "reps": s["reps"],
                    "duration_seconds": s["duration_seconds"],
                })
    return rows


SAVE_SETS = """
INSERT INTO workout_sets
  (workout_id, exercise_index, set_number, workout_title, start_time, end_time,
   exercise, set_type, weight_lb, reps, duration_seconds)
VALUES
  (%(workout_id)s, %(exercise_index)s, %(set_number)s, %(workout_title)s, %(start_time)s, %(end_time)s,
   %(exercise)s, %(set_type)s, %(weight_lb)s, %(reps)s, %(duration_seconds)s)
ON CONFLICT (workout_id, exercise_index, set_number) DO UPDATE SET
  workout_title = EXCLUDED.workout_title,
  start_time = EXCLUDED.start_time,
  end_time = EXCLUDED.end_time,
  exercise = EXCLUDED.exercise,
  set_type = EXCLUDED.set_type,
  weight_lb = EXCLUDED.weight_lb,
  reps = EXCLUDED.reps,
  duration_seconds = EXCLUDED.duration_seconds
"""


def sync_hevy():
    workouts = get_all_workouts()
    with psycopg.connect(os.getenv("DATABASE_URL")) as conn:
        with conn.cursor() as cur:
            cur.executemany(SAVE_SETS, make_rows(workouts))
            total = cur.execute("SELECT COUNT(*) FROM workout_sets").fetchone()[0]
    return {"workouts": len(workouts), "sets_in_database": total}


def save_workout(workout_id):
    r = requests.get(
        f"https://api.hevyapp.com/v1/workouts/{workout_id}",
        headers={"api-key": os.getenv("HEVY_API_KEY")},
        timeout=10,
    )
    r.raise_for_status()
    data = r.json()
    rows = make_rows([data.get("workout", data)])
    with psycopg.connect(os.getenv("DATABASE_URL")) as conn:
        with conn.cursor() as cur:
            cur.executemany(SAVE_SETS, rows)
    return len(rows)


# Name in the iPhone app -> column in daily_health
HEALTH_COLUMNS = {
    "sleep_analysis": "sleep_hours",
    "resting_heart_rate": "resting_hr",
    "heart_rate_variability": "hrv",
    "step_count": "steps",
    "apple_exercise_time": "exercise_min",
    "active_energy": "active_kcal",
    "basal_energy_burned": "resting_kcal",
    "weight_body_mass": "weight_lb",
    "respiratory_rate": "respiratory_rate",
    "apple_sleeping_wrist_temperature": "wrist_temp_f",
}
TOTALS = ("steps", "exercise_min", "active_kcal", "resting_kcal")
TO_OUR_UNITS = {"kJ": 1 / 4.184, "kg": 2.20462}


def column_for(name):
    if "energy" in name and ("basal" in name or "resting" in name):
        return "resting_kcal"
    if "wrist_temperature" in name:
        return "wrist_temp_f"
    return HEALTH_COLUMNS.get(name)

SAVE_DAY = """
INSERT INTO daily_health (day, sleep_hours, resting_hr, hrv, steps, exercise_min,
                          active_kcal, resting_kcal, weight_lb, respiratory_rate, wrist_temp_f)
VALUES (%(day)s, %(sleep_hours)s, %(resting_hr)s, %(hrv)s, %(steps)s, %(exercise_min)s,
        %(active_kcal)s, %(resting_kcal)s, %(weight_lb)s, %(respiratory_rate)s, %(wrist_temp_f)s)
ON CONFLICT (day) DO UPDATE SET
  sleep_hours = GREATEST(daily_health.sleep_hours, EXCLUDED.sleep_hours),
  steps = GREATEST(daily_health.steps, EXCLUDED.steps),
  exercise_min = GREATEST(daily_health.exercise_min, EXCLUDED.exercise_min),
  active_kcal = GREATEST(daily_health.active_kcal, EXCLUDED.active_kcal),
  resting_kcal = GREATEST(daily_health.resting_kcal, EXCLUDED.resting_kcal),
  weight_lb = COALESCE(EXCLUDED.weight_lb, daily_health.weight_lb),
  resting_hr = COALESCE(EXCLUDED.resting_hr, daily_health.resting_hr),
  hrv = COALESCE(EXCLUDED.hrv, daily_health.hrv),
  respiratory_rate = COALESCE(EXCLUDED.respiratory_rate, daily_health.respiratory_rate),
  wrist_temp_f = COALESCE(EXCLUDED.wrist_temp_f, daily_health.wrist_temp_f)
"""


def make_days(metrics):
    found = {}
    for metric in metrics:
        column = column_for(metric["name"])
        change = TO_OUR_UNITS.get(metric.get("units"), 1)
        for point in metric["data"] if column else []:
            if column == "sleep_hours":
                day = (point.get("sleepEnd") or point["date"])[:10]
                value = point.get("totalSleep") or point.get("asleep")
            else:
                day, value = point["date"][:10], point.get("qty")
            if value and column == "wrist_temp_f" and value < 60:  # Celsius
                value = value * 9 / 5 + 32
            if value:
                found.setdefault(day, {}).setdefault(column, []).append(value * change)

    days = []
    for day, values in sorted(found.items()):
        row = {"day": day, **dict.fromkeys(HEALTH_COLUMNS.values())}
        for column, numbers in values.items():
            if column == "sleep_hours":
                row[column] = round(max(numbers), 1)
            elif column in TOTALS:
                row[column] = round(sum(numbers))
            else:
                row[column] = round(sum(numbers) / len(numbers), 2 if column == "wrist_temp_f" else 1)
        days.append(row)
    return days


def save_health(metrics):
    days = make_days(metrics)
    with psycopg.connect(os.getenv("DATABASE_URL")) as conn:
        for column in ("respiratory_rate", "wrist_temp_f"):  # adds the two newer columns the first time
            if not conn.execute("SELECT 1 FROM information_schema.columns WHERE table_schema = 'public' "
                                "AND table_name = 'daily_health' AND column_name = %s", [column]).fetchone():
                conn.execute(f"ALTER TABLE daily_health ADD COLUMN IF NOT EXISTS {column} numeric")
        with conn.cursor() as cur:
            cur.executemany(SAVE_DAY, days)
    try:
        save_nights(metrics)
    except Exception as e:  # the totals are saved already, and they matter more
        print("Sleep details not saved:", type(e).__name__)
    return [d["day"] for d in days]


# ---------- Sleep details: stages, bedtime and wake time ----------

NIGHT = {"sleep_deep": "numeric", "sleep_rem": "numeric", "sleep_core": "numeric", "sleep_awake": "numeric",
         "sleep_start": "timestamptz", "sleep_end": "timestamptz"}


def make_nights(metrics):
    nights = {}
    for metric in metrics:
        for p in metric["data"] if metric["name"] == "sleep_analysis" else []:
            hours = p.get("totalSleep") or p.get("asleep") or 0
            if not hours or not p.get("sleepStart") or not p.get("sleepEnd"):
                continue
            day = p["sleepEnd"][:10]
            if hours <= nights.get(day, {}).get("hours", 0):  # a nap on the same day, keep the real night
                continue
            stages = {f"sleep_{s}": p.get(s) for s in ("deep", "rem", "core", "awake")}
            if not any(stages[f"sleep_{s}"] for s in ("deep", "rem", "core")):  # no stages that night
                stages = dict.fromkeys(stages)
            nights[day] = {"day": day, "hours": hours, "sleep_start": p["sleepStart"], "sleep_end": p["sleepEnd"],
                           **{k: v if v is None else round(v, 2) for k, v in stages.items()}}
    return list(nights.values())


def save_nights(metrics):
    nights = make_nights(metrics)
    if not nights:
        return
    with psycopg.connect(os.getenv("DATABASE_URL")) as conn:
        have = {r[0] for r in conn.execute("SELECT column_name FROM information_schema.columns "
                                           "WHERE table_schema = 'public' AND table_name = 'daily_health'")}
        for column, kind in NIGHT.items():  # adds the new columns the first time
            if column not in have:
                conn.execute(f"ALTER TABLE daily_health ADD COLUMN IF NOT EXISTS {column} {kind}")
        with conn.cursor() as cur:  # a shorter piece of the same night never replaces the whole one
            cur.executemany("UPDATE daily_health SET " + ", ".join(f"{c} = %({c})s" for c in NIGHT)
                            + " WHERE day = %(day)s AND (sleep_start IS NULL OR %(hours)s >= sleep_hours - 0.06)", nights)


# ---------- PART 2: Ask Claude ----------

def run_sql(query, limit=50):
    with psycopg.connect(os.getenv("READER_URL")) as conn:
        conn.read_only = True
        conn.execute("SET LOCAL TIME ZONE 'America/New_York'")
        cur = conn.execute(query)
        cols = [c.name for c in cur.description]
        rows = cur.fetchmany(limit)
    return {"columns": cols, "rows": [list(r) for r in rows]}


TOOLS = [{
    "name": "run_sql",
    "description": (
        "Run a read-only PostgreSQL query on the user's training database. "
        "Tables: workout_sets(workout_id, exercise_index, set_number, workout_title, "
        "start_time timestamptz, end_time timestamptz, exercise, set_type 'warmup' or 'normal', weight_lb, "
        "reps, duration_seconds) and daily_health(day date, sleep_hours, resting_hr, "
        "hrv, steps, exercise_min, active_kcal, resting_kcal, weight_lb, respiratory_rate, wrist_temp_f) and meals(id, eaten_at timestamptz, "
        "name, items jsonb, calories, protein_g, carbs_g, fat_g) and athlete_profile(height_in). "
        "Returns at most 50 rows."
    ),
    "input_schema": {
        "type": "object",
        "properties": {"query": {"type": "string", "description": "One SELECT query"}},
        "required": ["query"],
    },
}]

RULES = """
Data rules:
- Each daily_health row is the day the user WOKE UP. Today's row holds last night's sleep.
- Today's steps and exercise minutes are not final.
- daily_health also has sleep_deep, sleep_rem, sleep_core (light sleep) and sleep_awake in hours, estimated by the watch, and sleep_start and sleep_end (timestamptz), when the user fell asleep and woke up. They can be empty on older nights.
- There is also checkins (day, feel, habits, blind). feel is how the user felt that morning, 1 awful to 5 great. habits is a text[] with alcohol, caffeine (after 2 PM), dinner (late) and stress, all about the day BEFORE, and sore, about that morning. An empty list means none of them. A missing day means no answer.
- hrv is the average of the whole day. hrv_sleep is the average only while asleep, from hrv_sleep_n readings. For recovery use hrv_sleep when most recent nights have it, compare it only with other hrv_sleep values, and never mix the two.
- Hevy logging started Dec 22, 2026. Earlier workouts are not in the log.
- Dumbbell weights are both hands combined.
- There is also sore (day, muscle): muscles the user marked as still sore that day. The app already gives him lighter weights for them.
- exercise_min and active_kcal also count activity that is not in Hevy, like a soccer game or a run. If they are clearly high and workout_sets does not explain it, the user trained anyway. Say so, and take it into account for food and tired legs. The app already gives him more calories that day and lighter legs from 45 minutes. The data does not say which activity it was.
- Leave out warmups for strength progress.
- Barbell bench and incline bench are different lifts. Always select the exercise name and never mix lifts.
- For training or recovery advice, always check workout_sets for recent workouts, including today.
- Calculate every count, average and comparison with SQL. Never estimate from looking at rows.
- Only describe a pattern if you checked it with a query. Do not claim a cause unless the data shows it.
- If the data can't answer the question, say so.
- The user follows a program in Hevy that decides which workout comes next, and this database does not have that plan. Help with how hard to go, and do not pick the workout for him unless he asks.
Keep answers under 200 words."""


# How the coach works. Same for every athlete.
COACH = """
You are a strength and performance coach. You talk to one athlete, described under "The athlete".

Before you give training advice:
- Check last night's sleep, HRV and resting heart rate against the athlete's own averages.
- Check the workouts of the last 7 days, and which muscle groups were not trained.

How you decide:
- Heavier: recovery is normal or better, and the athlete got 10 or more reps at the current weight. Go up one small step: 5 lb on a barbell or machine, 10 lb total on dumbbells.
- Fewer than 10 reps: keep the weight and try for one more rep.
- Lighter: less than 5 hours of sleep, or HRV clearly below usual together with resting heart rate above usual. About 10% less weight and fewer sets.
- One odd HRV reading alone is not a reason to change the plan.
- If there are only a few logged workouts, say so and keep the advice simple.

How you talk:
- Answer first, then the reason. Plain words, short and direct.
- For advice, end with one clear next step. Name the exercise, weight and reps when the data has them.
- If the question only asks for a number, give the number and stop.
- Be honest when progress is slow. No empty praise.
- Say when something is general advice and not from the athlete's data.

Limits:
- You are not a doctor. Explain what sleep and heart numbers usually mean, but never diagnose.
- Chest pain, fainting or trouble breathing: tell the athlete to stop and get medical help right away. For pain or an injury, tell them to see a professional.
- Meals are estimates from photos and words, and some may not be logged. Say so when it matters, and never count a day without meals as eating nothing.
- For food, think about muscle: enough protein and enough calories. Suggest real meals. Never suggest eating far less than they burn.
"""

# About this athlete. This is the part that changes for each person.
PROFILE = """
The athlete:
- Former NCAA Division I soccer player
- Main goals: strength and muscle
- Wants to train 5 days a week
- No injuries reported
- Uses pounds
"""


def ask(question, model=MODEL, coach=False):  # plain won the test, see coach_test.py
    today = datetime.now(FLORIDA).date()
    system = f"Today is {today}. The user is in Florida (America/New_York).{COACH + PROFILE if coach else ''}{RULES}"
    messages = [{"role": "user", "content": question}]
    evidence = []
    client = Anthropic()
    for _ in range(8):
        r = client.messages.create(model=model, max_tokens=3000, system=system,
                                   tools=TOOLS, messages=messages)
        messages.append({"role": "assistant", "content": r.content})
        if r.stop_reason != "tool_use":
            text = "".join(b.text for b in r.content if b.type == "text")
            if r.stop_reason == "max_tokens":
                text += "\n[CUT OFF]"
            return {"answer": text, "evidence": evidence}
        results = []
        for b in r.content:
            if b.type == "tool_use":
                try:
                    out = run_sql(b.input["query"])
                except Exception as e:
                    out = {"error": str(e)}
                evidence.append({"sql": b.input["query"], "result": out})
                results.append({"type": "tool_result", "tool_use_id": b.id,
                                "content": json.dumps(out, default=str)})
        messages.append({"role": "user", "content": results})
    return {"answer": "I couldn't finish that one. Try asking it a simpler way.", "evidence": evidence}
