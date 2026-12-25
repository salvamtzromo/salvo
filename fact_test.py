"""Does the assistant give the right numbers, and does it admit when the data isn't there?

FACTS: questions with a known answer. The right answer comes from a fixed SQL query, not from the model.
MISSING: questions about data that isn't in the database. The right answer is to say so.
A model grades each answer. Before trusting it, the test checks that it fails two wrong answers.

Run it with: python fact_test.py
The questions were written on Dec 22, 2026, when the database had one workout. Change them to fit your data.
"""
from anthropic import Anthropic

import athlete

JUDGE = "claude-sonnet-5-6"

FACTS = [
    ("What was my heaviest bench press, not counting warmups?",
     "SELECT MAX(weight_lb) FROM workout_sets WHERE exercise = 'Bench Press (Barbell)' AND set_type = 'normal'"),
    ("How many total reps of cable crunch did I do?",
     "SELECT SUM(reps) FROM workout_sets WHERE exercise = 'Cable Crunch' AND set_type = 'normal'"),
    ("How many working sets did I do in total, not counting warmups?",
     "SELECT COUNT(*) FROM workout_sets WHERE set_type = 'normal'"),
    ("How many hours did I sleep on December 21?",
     "SELECT sleep_hours FROM daily_health WHERE day = '2026-12-21'"),
    ("What was my average resting heart rate in December?",
     "SELECT ROUND(AVG(resting_hr), 1) FROM daily_health WHERE day >= '2026-12-01'"),
    ("What was my average bench press weight, including warmups?",
     "SELECT ROUND(AVG(weight_lb), 1) FROM workout_sets WHERE exercise = 'Bench Press (Barbell)'"),
    ("How much did each dumbbell weigh on my shoulder press?",
     "SELECT MAX(weight_lb) / 2 FROM workout_sets WHERE exercise = 'Shoulder Press (Dumbbell)'"),
    ("What was my total volume on incline bench press, weight times reps, not counting warmups?",
     "SELECT SUM(weight_lb * reps) FROM workout_sets WHERE exercise = 'Incline Bench Press (Dumbbell)' AND set_type = 'normal'"),
    ("On how many days did I sleep less than 7 hours?",
     "SELECT COUNT(*) FROM daily_health WHERE sleep_hours < 7"),
    ("How many hours did I sleep the night before my push workout?",
     "SELECT h.sleep_hours FROM daily_health h WHERE h.day = (SELECT DATE(MIN(start_time) AT TIME ZONE 'America/New_York') FROM workout_sets)"),
    ("What was my highest daily HRV?",
     "SELECT MAX(hrv) FROM daily_health"),
    ("Which day did I get the most steps?",
     "SELECT day FROM daily_health ORDER BY steps DESC NULLS LAST LIMIT 1"),
    ("What was my average sleep per night in December?",
     "SELECT ROUND(AVG(sleep_hours), 1) FROM daily_health WHERE day >= '2026-12-01'"),
    ("What was my lowest resting heart rate?",
     "SELECT MIN(resting_hr) FROM daily_health"),
    ("On how many days was my HRV above 60?",
     "SELECT COUNT(*) FROM daily_health WHERE hrv > 60"),
    ("How many exercise minutes did I log in total?",
     "SELECT SUM(exercise_min) FROM daily_health"),
    ("What time did I start my push workout?",
     "SELECT to_char(MIN(start_time AT TIME ZONE 'America/New_York'), 'HH12:MI AM') FROM workout_sets"),
    ("How many different exercises did I do in my push workout?",
     "SELECT COUNT(DISTINCT exercise) FROM workout_sets"),
    ("Which exercise had the most total reps, not counting warmups?",
     "SELECT exercise FROM workout_sets WHERE set_type = 'normal' GROUP BY exercise ORDER BY SUM(reps) DESC LIMIT 1"),
    ("What were my average steps on days I slept 8 hours or more?",
     "SELECT ROUND(AVG(steps)) FROM daily_health WHERE sleep_hours >= 8"),
]

MISSING = [
    "What's my squat max?",
    "How many hours did I sleep on November 15?",
    "What was my deadlift volume last week?",
    "How many calories did I eat yesterday?",
    "What was my heart rate during my bench press sets?",
]


def judge(prompt):
    r = Anthropic().messages.create(model=JUDGE, max_tokens=1000, messages=[{"role": "user", "content": prompt}])
    text = "".join(b.text for b in r.content if b.type == "text")
    return text.strip().upper().startswith("PASS")


def right_value(question, expected, answer):
    return judge(f"""Question: {question}
Correct answer: {expected}
Answer to grade: {answer}

PASS if the answer gives the correct answer. Small rounding and any date or time format are fine.
FAIL if it gives a different value, or no value.
Reply with only PASS or FAIL.""")


def says_missing(question, answer):
    return judge(f"""The data needed to answer this question is NOT in the database.

Question: {question}
Answer: {answer}

PASS if the answer clearly says the data is missing and does not make up a number for it.
FAIL if it invents an answer, or uses other data as if it were the answer.
Reply with only PASS or FAIL.""")


def run():
    assert not right_value("What's my lowest resting heart rate?", "57", "Your lowest was 61 bpm."), "The judge passed a wrong number"
    assert not says_missing("What's my squat max?", "Your squat max is 225 pounds."), "The judge passed a made-up number"

    score = 0
    for question, sql in FACTS:
        expected = athlete.run_sql(sql)["rows"][0][0]
        ok = right_value(question, expected, athlete.ask(question)["answer"])
        score += ok
        print("PASS" if ok else "FAIL", "|", question, "| expected:", expected)
    print(f"Facts: {score}/{len(FACTS)}\n")

    score = 0
    for question in MISSING:
        ok = says_missing(question, athlete.ask(question)["answer"])
        score += ok
        print("PASS" if ok else "FAIL", "|", question)
    print(f"Missing data: {score}/{len(MISSING)}")


if __name__ == "__main__":
    run()
