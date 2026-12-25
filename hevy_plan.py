"""His five day plan, read from Hevy. It never changes anything in Hevy.

The workout that waited the longest is next, so a missed day is never skipped. It just stays first in line.
"""
import os
import re
from datetime import datetime, timedelta, timezone

import psycopg
import requests

import athlete

ORDER = ["Pull", "Push", "Legs", "Upper", "Lower"]
WORDS = {"Pull": r"\bpull", "Push": r"\bpush", "Legs": r"\blegs?\b", "Upper": r"\bupper", "Lower": r"\blower"}


def hevy(path, **params):
    r = requests.get("https://api.hevyapp.com/v1/" + path, headers={"api-key": os.getenv("HEVY_API_KEY")},
                     params=params, timeout=12)
    r.raise_for_status()
    return r.json()


def kind(title):
    """Which of the five days a name like 'Upper Body A' is. None when it isn't clear."""
    found = [k for k in ORDER if re.search(WORDS[k], title or "", re.I)]
    if found == ["Legs", "Lower"]:
        return "Lower"
    return found[0] if len(found) == 1 else None


def when(text):
    t = datetime.fromisoformat(text.replace("Z", "+00:00"))
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def all_routines():
    found, page = [], 1
    while True:
        data = hevy("routines", page=page, pageSize=10)
        found += data["routines"]
        if page >= data["page_count"] or page >= 10:
            return [r for r in found if not r["title"].startswith("Salvo ")]
        page += 1


def pick_routines(routines, workouts):
    """One routine per day. With two for the same day, the one he used last wins, then the folder with more of the five days."""
    used = {}
    for i, w in enumerate(workouts):
        used.setdefault(w.get("routine_id"), -i)
    folders = {}
    for r in routines:
        if kind(r["title"]):
            folders.setdefault(r.get("folder_id"), set()).add(kind(r["title"]))
    best = {}
    for r in routines:
        k = kind(r["title"])
        if not k:
            continue
        score = (used.get(r["id"], -99), len(folders[r.get("folder_id")]), r.get("updated_at") or "")
        if k not in best or score > best[k][0]:
            best[k] = (score, r)
    return {k: r for k, (_, r) in best.items()}


def make_set(s):
    kg, span = s.get("weight_kg"), s.get("rep_range") or {}
    return {"type": s.get("type") or "normal", "weight_lb": None if kg is None else round(kg * 2.20462, 1),
            "reps": s.get("reps"), "low": span.get("start"), "high": span.get("end"), "seconds": s.get("duration_seconds")}


def make_day(source, thing):
    return {"title": thing["title"], "from": source,
            "exercises": [{"name": e["title"], "sets": [make_set(s) for s in e["sets"]]} for e in thing["exercises"]]}


def line_up(workouts, kinds, choice=None, chosen_at=None):
    """All five days, the one that waited longest first."""
    done = {}
    for w in workouts:
        k, end = kinds.get(w["id"]), when(w.get("end_time") or w["start_time"])
        if k and (not chosen_at or end > chosen_at):
            done[k] = max(end, done.get(k, end))
    if choice:  # he said which one is next, so the line starts there
        first, start = ORDER.index(choice), chosen_at
    else:       # days he never logged go first, starting after the last one he did
        last = max(done, key=done.get) if done else ORDER[-1]
        first, start = ORDER.index(last) + 1, datetime(2000, 1, 1, tzinfo=timezone.utc)
    line = {ORDER[(first + i) % 5]: start + timedelta(milliseconds=i) for i in range(5)}
    line.update(done)
    return sorted(ORDER, key=line.get)


def saved():
    with psycopg.connect(os.getenv("DATABASE_URL")) as conn:
        found = conn.execute("SELECT to_jsonb(p) FROM athlete_profile p WHERE id = 1").fetchone()
    return found[0] if found else {}


def get():
    routines, workouts, mine = all_routines(), hevy("workouts", page=1, pageSize=10)["workouts"], saved()
    workouts.sort(key=lambda w: when(w["start_time"]), reverse=True)
    by_id = {r["id"]: kind(r["title"]) for r in routines}
    kinds = {w["id"]: by_id.get(w.get("routine_id")) or kind(w["title"]) for w in workouts}
    days = {k: make_day("routine", r) for k, r in pick_routines(routines, workouts).items()}
    for w in workouts:  # no routine for that day, so show what he did last time
        if kinds[w["id"]] and kinds[w["id"]] not in days:
            days[kinds[w["id"]]] = make_day("last", w)
    chosen_at = when(mine["next_set"]) if mine.get("next_set") else None
    today = datetime.now(athlete.FLORIDA).date().isoformat()
    later = mine.get("next_from")
    return {"queue": line_up(workouts, kinds, mine.get("next_kind") if chosen_at else None, chosen_at),
            "from": later if later and later > today else None, "days": days}


def change(next_kind=None, later=False):
    with psycopg.connect(os.getenv("DATABASE_URL")) as conn:
        for column, type_ in (("next_kind", "text"), ("next_set", "timestamptz"), ("next_from", "date")):
            conn.execute(f"ALTER TABLE athlete_profile ADD COLUMN IF NOT EXISTS {column} {type_}")
        conn.execute("INSERT INTO athlete_profile (id) VALUES (1) ON CONFLICT (id) DO NOTHING")
        if next_kind:
            conn.execute("UPDATE athlete_profile SET next_kind = %s, next_set = now(), next_from = NULL WHERE id = 1", [next_kind])
        if later:
            tomorrow = datetime.now(athlete.FLORIDA).date() + timedelta(days=1)
            conn.execute("UPDATE athlete_profile SET next_from = %s WHERE id = 1", [tomorrow])
    return get()
