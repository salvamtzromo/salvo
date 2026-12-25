import asyncio
import hmac
import os
import time
from urllib.parse import parse_qs
from pathlib import Path
from uuid import UUID

from fastapi import FastAPI, Header, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from pydantic import BaseModel, Field

import athlete
import checkin as morning
import food
import hevy_plan
import hrv
import insight
import sore as sore_today
import voice

app = FastAPI(title="Salvo")

LOGIN_PAGE = """<!doctype html><meta name="viewport" content="width=device-width">
<title>Salvo</title>
<link rel="icon" href="/pictures/salvo.png">
<link rel="apple-touch-icon" href="/pictures/salvo.png">
<meta name="apple-mobile-web-app-title" content="Salvo">
<style>body{font:18px system-ui;max-width:320px;margin:20vh auto;padding:0 20px}
input,button{font:inherit;width:100%;padding:12px;margin-top:12px;box-sizing:border-box}</style>
<h1>Salvo</h1><form method="post"><label>Password
<input type="password" name="password" autocomplete="current-password" autofocus></label>
<button>Log in</button></form>
<p><a href="/demo">See the demo</a></p>"""


# Name and icon for the phone's home screen
MANIFEST = """{"name": "Salvo", "short_name": "Salvo", "start_url": "/", "display": "standalone",
"background_color": "#0c2233", "theme_color": "#0c2233",
"icons": [{"src": "/apple-touch-icon.png?v=2", "sizes": "180x180", "type": "image/png"},
{"src": "/apple-touch-icon-512.png?v=2", "sizes": "512x512", "type": "image/png"}]}"""


def sign(expires):
    secret = os.environ["SESSION_SECRET"].encode()
    return hmac.new(secret, expires.encode(), "sha256").hexdigest()


def logged_in(request):
    expires, _, signature = request.cookies.get("session", "").partition(".")
    if not expires.isdigit() or int(expires) < time.time():
        return False
    return hmac.compare_digest(signature.encode(), sign(expires).encode())


@app.middleware("http")
async def require_login(request: Request, call_next):
    if request.url.path.startswith("/apple-touch-icon") or request.url.path == "/favicon.ico":
        big = "512" in request.url.path
        return FileResponse(Path(__file__).with_name("pictures") / ("salvo512.png" if big else "salvo.png"), headers={"Cache-Control": "public, max-age=3600"})
    if request.url.path == "/manifest.webmanifest":
        return Response(MANIFEST, media_type="application/manifest+json")
    if request.url.path in ("/login", "/demo", "/hooks/hevy", "/hooks/health") or request.url.path.startswith("/pictures/") or logged_in(request):
        return await call_next(request)
    if request.url.path.startswith("/api/"):
        return Response("Log in first", status_code=401)
    return RedirectResponse("/login", status_code=303)


@app.get("/pictures/salvo.png")
def app_icon():
    return FileResponse(Path(__file__).with_name("pictures") / "salvo.png", headers={"Cache-Control": "public, max-age=86400"})


@app.get("/login")
def login_page():
    return HTMLResponse(LOGIN_PAGE)


@app.post("/login")
async def login(request: Request):
    form = parse_qs((await request.body()).decode())
    given = form.get("password", [""])[0]
    if not hmac.compare_digest(given.encode(), os.environ["APP_PASSWORD"].encode()):
        await asyncio.sleep(2)
        return HTMLResponse(LOGIN_PAGE + "<p>Wrong password. Try again.</p>", status_code=401)
    expires = str(int(time.time()) + 30 * 24 * 60 * 60)
    response = RedirectResponse("/", status_code=303)
    response.set_cookie("session", expires + "." + sign(expires), max_age=30 * 24 * 60 * 60,
                        httponly=True, samesite="lax",
                        secure=request.url.hostname not in ("localhost", "127.0.0.1"))
    return response



class Question(BaseModel):
    question: str


def old_insight():
    try:
        insight.mark_old()
    except Exception as e:  # saving the meal or workout matters more
        print("Insight not marked:", type(e).__name__)


def rows(query, limit=50):
    result = athlete.run_sql(query, limit)
    return [dict(zip(result["columns"], row)) for row in result["rows"]]


@app.get("/")
def home(request: Request):
    file = Path(__file__).with_name("index.html")
    if FileResponse(file, stat_result=file.stat()).headers["etag"].strip('"') in request.headers.get("if-none-match", ""):
        return Response(status_code=304)  # the phone already has this version, so it opens faster
    return FileResponse(Path(__file__).with_name("index.html"), headers={"Cache-Control": "no-cache"})  # always the newest page


@app.get("/pictures/{name}.webp")
def picture(name: str):
    file = Path(__file__).with_name("pictures") / f"{name}.webp"
    if not name.isidentifier() or not file.is_file():
        return Response("No picture", status_code=404)
    return FileResponse(file, media_type="image/webp", headers={"Cache-Control": "public, max-age=2592000"})


@app.get("/demo")
def demo():
    """The same page with made-up numbers. It never touches the database, Claude or the keys."""
    page = Path(__file__).with_name("index.html").read_text()
    demo_page = page.replace("const DEMO = false;", "const DEMO = true;")
    if demo_page == page:
        return Response("The demo isn't ready", status_code=503)
    return HTMLResponse(demo_page)


@app.get("/api/health")
def health():
    return rows("SELECT * FROM daily_health ORDER BY day DESC LIMIT 60", limit=60)


@app.get("/api/workouts")
def workouts():
    return rows("""
        SELECT DATE(start_time) AS day, workout_title,
               COUNT(*) AS working_sets,
               SUM(weight_lb * reps) AS volume_lb
        FROM workout_sets
        WHERE set_type <> 'warmup'
        GROUP BY workout_id, workout_title, start_time
        ORDER BY start_time DESC
        LIMIT 30
    """)


@app.get("/api/lifts")
def lifts():
    return rows("""
        SELECT DISTINCT ON (exercise) exercise, weight_lb, reps, DATE(start_time) AS day
        FROM workout_sets
        WHERE set_type <> 'warmup' AND weight_lb IS NOT NULL
        ORDER BY exercise, weight_lb DESC, reps DESC, start_time
    """)


@app.get("/api/sets")
def sets():
    return rows("""
        SELECT workout_id, DATE(start_time) AS day, workout_title, exercise,
               EXTRACT(HOUR FROM start_time)::int AS hour,
               ROUND(EXTRACT(EPOCH FROM end_time - start_time) / 60)::int AS minutes,
               set_number, set_type, weight_lb, reps, duration_seconds
        FROM workout_sets
        WHERE start_time > now() - interval '180 days'
        ORDER BY start_time, exercise_index, set_number
    """, limit=10000)


class Sore(BaseModel):
    muscle: str = Field(max_length=20)
    on: bool


@app.get("/api/sore")
def sore_get():
    return sore_today.get()


@app.post("/api/sore")
def sore_set(s: Sore):
    if s.muscle not in sore_today.MUSCLES:
        return Response("Unknown muscle", status_code=422)
    return sore_today.save(s.muscle, s.on)


@app.post("/api/sync")
def sync():
    return athlete.sync_hevy()


@app.post("/hooks/hevy")
def hevy_webhook(body: dict, authorization: str = Header("")):
    secret = os.getenv("HEVY_WEBHOOK_SECRET", "")
    given = authorization.removeprefix("Bearer ")
    if not secret or not hmac.compare_digest(given.encode(), secret.encode()):
        return Response("Wrong secret", status_code=401)
    try:
        workout_id = UUID(body.get("workoutId") or body["payload"]["workoutId"])
    except (KeyError, TypeError, ValueError, AttributeError):
        return Response("No workout id", status_code=400)
    saved = athlete.save_workout(workout_id)
    old_insight()
    return {"sets_saved": saved}


@app.post("/hooks/health")
def health_webhook(body: dict, authorization: str = Header("")):
    secret = os.getenv("HEALTH_WEBHOOK_SECRET", "")
    given = authorization.removeprefix("Bearer ")
    if not secret or not hmac.compare_digest(given.encode(), secret.encode()):
        return Response("Wrong secret", status_code=401)
    metrics = (body.get("data") or {}).get("metrics") or []
    metrics, readings = hrv.split(metrics)
    days = athlete.save_health(metrics)
    try:
        hrv.save(readings)
    except Exception as e:  # the daily totals are saved already
        print("Night HRV not saved:", type(e).__name__)
    try:
        insight.make(rewrite=False)  # writes the first one of the day, when last night's sleep is in
    except Exception as e:
        print("No insight yet:", type(e).__name__)
    return {"days_saved": days}


class FoodItem(BaseModel):
    food: str = Field(max_length=120)
    portion: str = Field("", max_length=80)
    calories: float = Field(ge=0, le=6000)
    protein_g: float = Field(ge=0, le=600)
    carbs_g: float = Field(ge=0, le=900)
    fat_g: float = Field(ge=0, le=600)
    groups: list[str] = Field([], max_length=12)
    icon: str = Field("", max_length=40)


class MealGuess(BaseModel):
    text: str = Field("", max_length=2000)
    photo: str | None = Field(None, max_length=4_000_000, pattern="^data:image/jpeg;base64,")
    before: list[FoodItem] = Field([], max_length=30)


class Meal(BaseModel):
    name: str = Field(max_length=120)
    items: list[FoodItem] = Field(min_length=1, max_length=30)


class Weight(BaseModel):
    weight_lb: float = Field(ge=70, le=700)


@app.get("/api/food")
def meals():
    return rows("""
        SELECT id, DATE(eaten_at) AS day, to_char(eaten_at, 'FMHH12:MI AM') AS time,
               name, items, calories, protein_g, carbs_g, fat_g
        FROM meals
        WHERE eaten_at > now() - interval '30 days'
        ORDER BY eaten_at
    """, limit=2000)


@app.post("/api/food/estimate")
def estimate_meal(guess: MealGuess):
    return food.estimate(guess.text, guess.photo, [i.model_dump() for i in guess.before])


@app.post("/api/food")
def add_meal(meal: Meal):
    return food.save_meal(meal.name, [i.model_dump() for i in meal.items])


@app.delete("/api/food/{meal_id}")
def remove_meal(meal_id: int):
    deleted = food.delete_meal(meal_id)
    old_insight()
    return {"deleted": deleted}


class PlanChange(BaseModel):
    next: str | None = Field(None, pattern="^(Pull|Push|Legs|Upper|Lower)$")
    later: bool = False


@app.get("/api/plan")
def plan():
    """His next workout, read from Hevy."""
    try:
        return hevy_plan.get()
    except Exception as e:
        print("No plan from Hevy:", type(e).__name__, getattr(getattr(e, "response", None), "status_code", ""))
        return Response("Hevy didn't answer", status_code=502)


@app.post("/api/plan")
def change_plan(c: PlanChange):
    return hevy_plan.change(c.next, c.later)


@app.get("/api/insight")
def last_insight():
    found = rows(f"SELECT day, title, text, {insight.IS_OLD} AS old FROM insights ORDER BY day DESC LIMIT 1")
    return found[0] if found else None


@app.post("/api/insight")
def write_insight():
    return insight.make()


class CheckIn(BaseModel):
    feel: int = Field(ge=1, le=5)
    habits: list[str] = Field(default_factory=list, max_length=10)
    blind: bool = False


@app.get("/api/checkins")
def checkins():
    return morning.get()


@app.post("/api/checkins")
def check_in(c: CheckIn):
    return morning.save(c.feel, c.habits, c.blind)


@app.get("/api/profile")
def profile():
    return rows("SELECT height_in FROM athlete_profile")


@app.post("/api/weight")
def add_weight(w: Weight):
    food.save_weight(w.weight_lb)
    return {"weight_lb": w.weight_lb}


@app.get("/api/voice")
def can_record():
    return {"record": voice.ready()}


@app.post("/api/transcribe")
async def transcribe(request: Request):
    sound = await request.body()
    if not voice.ready():
        return Response("No voice key", status_code=503)
    if not 0 < len(sound) < 4_000_000:
        return Response("No recording", status_code=400)
    try:
        text = await run_in_threadpool(voice.to_text, sound, request.headers.get("content-type", ""))
    except Exception as e:
        print("Voice failed:", type(e).__name__, getattr(getattr(e, "response", None), "status_code", ""))
        return Response("Voice failed", status_code=502)
    return {"text": text}


@app.post("/api/ask")
def ask(q: Question):
    result = athlete.ask(q.question)
    return {"answer": result["answer"], "sql": [e["sql"] for e in result["evidence"]]}
