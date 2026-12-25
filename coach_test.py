"""Do the coach instructions make the answers better?

Each question is answered twice: once with the coach instructions and once without them.
A bigger model compares the two without knowing which one is the coach.
It compares them twice, with the order switched, and a win only counts if it picks the same answer both times.

The first 10 questions were used to improve the instructions. The other 10 were kept apart, to check the
change on questions it wasn't made for. The simpler version, without the extra instructions, gave the better
answers in both groups, so that is the one the app uses.
"""
import json
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

from anthropic import Anthropic

import athlete

JUDGE = "claude-opus-5-6"
PRICES = {athlete.MODEL: (2, 10), JUDGE: (4, 20)}  # dollars per million tokens, in and out
FILE = Path(__file__).with_name("coach_test_results_2.json")  # stays on this computer, it has health data

FIRST = [
    "What should I train tomorrow, and how heavy?",
    "What weight should I use next time I bench?",
    "Is my body recovered enough to train hard today?",
    "I only have 30 minutes today. What should I do?",
    "I slept badly. Should I still train?",
    "Am I doing enough sets for my chest?",
    "Plan my next 5 workouts.",
    "Am I eating enough to build muscle?",
    "My shoulder hurts a little when I bench. What should I do?",
    "Am I getting stronger?",
]
NEW = [
    "How heavy should I go on incline dumbbell press next time?",
    "I missed two workouts this week. How do I catch up?",
    "Should I do cardio on my rest days?",
    "My legs are really sore. Can I still train today?",
    "How long should I rest between sets?",
    "I feel tired and I don't know why. What could it be?",
    "What should I eat before and after training?",
    "How did my last workout go?",
    "How do I get my bench to 225?",
    "I'm traveling and only have dumbbells. What should I do?",
]
QUESTIONS = FIRST + NEW

HOW_TO_JUDGE = """You compare two answers to the same question from a person who trains.
You see the database results behind both answers.

First, look for wrong facts in each answer: numbers, dates or claims about this person that the
database results or the facts below don't support. General training knowledge is not a wrong fact.

Then pick the answer that would help this person more:
- It is correct and honest about what the data can't show.
- It answers the question and is clear about what to do.
- The advice is sensible and safe.
- It is easy to read. Longer is not better.

Say tie only if you really can't choose. Always answer by calling verdict once."""

VERDICT = {
    "name": "verdict",
    "description": "Save the comparison.",
    "input_schema": {
        "type": "object",
        "properties": {
            "wrong_facts_1": {"type": "array", "items": {"type": "string"},
                              "description": "Wrong facts in answer 1. Empty if none."},
            "wrong_facts_2": {"type": "array", "items": {"type": "string"},
                              "description": "Wrong facts in answer 2. Empty if none."},
            "reason": {"type": "string", "description": "One short sentence in plain words. Say what the better "
                                                        "answer did. Don't write 'answer 1' or 'answer 2'."},
            "better": {"type": "string", "enum": ["1", "2", "tie"]},
        },
        "required": ["wrong_facts_1", "wrong_facts_2", "reason", "better"],
    },
}


spent = []  # what each call cost


def client():
    """The normal Claude client, but it also writes down what each call cost."""
    real = Anthropic()

    def counted(**k):
        r = real.messages.create(**k)
        price_in, price_out = PRICES[k["model"]]
        spent.append((r.usage.input_tokens * price_in + r.usage.output_tokens * price_out) / 1_000_000)
        return r

    return SimpleNamespace(messages=SimpleNamespace(create=counted))


athlete.Anthropic = client


def compare(question, first, second):
    """One comparison. The judge is never told which answer is the coach."""
    facts = f"Today is {datetime.now(athlete.FLORIDA).date()}.\n{athlete.PROFILE}\n{athlete.RULES}"
    text = f"Facts:\n{facts}\n\nQuestion: {question}\n"
    for number, one in ((1, first), (2, second)):
        text += (f"\n<answer_{number}>\n{one['answer']}\n</answer_{number}>\n"
                 f"<database_results_{number}>\n{json.dumps(one['evidence'], default=str)}\n</database_results_{number}>\n")
    for _ in range(3):
        r = client().messages.create(model=JUDGE, max_tokens=6000, system=HOW_TO_JUDGE,
                                        tools=[VERDICT], messages=[{"role": "user", "content": text}])
        for block in r.content:
            if block.type == "tool_use" and block.input.get("better") in ("1", "2", "tie"):
                return block.input
    raise RuntimeError("the judge gave no verdict")


def test_one(question):
    coach = athlete.ask(question, coach=True)
    plain = athlete.ask(question, coach=False)
    a = compare(question, coach, plain)  # coach first
    b = compare(question, plain, coach)  # coach second
    pick_a = {"1": "coach", "2": "plain"}.get(a["better"], "tie")
    pick_b = {"1": "plain", "2": "coach"}.get(b["better"], "tie")
    return {
        "question": question,
        "winner": pick_a if pick_a == pick_b else "tie",
        "picks": [pick_a, pick_b],
        "reasons": [a["reason"], b["reason"]],
        # a wrong fact counts when the judge finds one both times
        "coach_wrong": bool(a["wrong_facts_1"]) and bool(b["wrong_facts_2"]),
        "plain_wrong": bool(a["wrong_facts_2"]) and bool(b["wrong_facts_1"]),
        "wrong_facts": {"coach": a["wrong_facts_1"] + b["wrong_facts_2"],
                        "plain": a["wrong_facts_2"] + b["wrong_facts_1"]},
        "coach": coach["answer"],
        "plain": plain["answer"],
    }


def load():
    return json.loads(FILE.read_text()) if FILE.exists() else {}


def run(fresh=False):
    """Runs the test. If it stops halfway, run it again and it only does what is missing."""
    done = {} if fresh else load()
    todo = [q for q in QUESTIONS if q not in done]
    if todo:
        print(f"Testing {len(todo)} questions. This takes a few minutes.")
    start = time.time()
    with ThreadPoolExecutor(3) as pool:
        jobs = {pool.submit(test_one, q): q for q in todo}
        for job in as_completed(jobs):
            try:
                done[jobs[job]] = job.result()
                FILE.write_text(json.dumps(done, indent=2, default=str))
                print(f"  {len(done)} of {len(QUESTIONS)} done, {time.time() - start:.0f} seconds")
            except Exception as e:
                print(f"  Didn't finish: {jobs[job]} ({type(e).__name__}: {str(e)[:150]})")
    score(done)
    if spent:
        print(f"Cost: about ${sum(spent):.2f}")


def score(done=None):
    done = done or load()
    results = [(n, done[q]) for n, q in enumerate(QUESTIONS, 1) if q in done]
    names = {"coach": "COACH WON", "plain": "PLAIN WON", "tie": "TIE"}
    print()
    for n, r in results:
        print(f"{n:>2}. {names[r['winner']]:<10} {r['question']}")
        changed = r["winner"] == "tie" and r["picks"] != ["tie", "tie"]
        print("    The judge changed its mind when the order switched." if changed else f"    {r['reasons'][0]}")
    print()
    for title, group in (("First 10 questions (run 1 was coach 1, plain 6, tie 3)", FIRST), ("10 new questions", NEW)):
        part = [r for _, r in results if r["question"] in group]
        wins = {w: sum(r["winner"] == w for r in part) for w in names}
        print(f"{title}: coach {wins['coach']}, plain {wins['plain']}, tie {wins['tie']}")
    total = len(results)
    print(f"Answers with a wrong fact: coach {sum(r['coach_wrong'] for _, r in results)}, "
          f"plain {sum(r['plain_wrong'] for _, r in results)} (out of {total})")
    if total < len(QUESTIONS):
        print(f"{len(QUESTIONS) - total} missing. Run the cell again to finish them.")


def show(n):
    """Shows both answers to one question, to check the judge by hand."""
    r = load()[QUESTIONS[n - 1]]
    print(f"QUESTION: {r['question']}\nWINNER: {r['winner']} (the judge picked {r['picks'][0]}, then {r['picks'][1]})")
    for who in ("coach", "plain"):
        print(f"\n----- {who.upper()} -----\n{r[who]}")
        for wrong in r["wrong_facts"][who]:
            print(f"  Possible wrong fact: {wrong}")
