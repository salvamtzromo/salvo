# Salvo

**A personal health app that puts my sleep, heart, workouts and food in one place, with an AI coach that answers from my own data.**

[**Try the demo**](https://athlete-os-neon.vercel.app/demo) (made-up numbers, no login)

[![The Today page: my next workout, the 3D body, training load, recovery, nutrition, sleep, strength and heart](docs/today.png)](https://athlete-os-neon.vercel.app/demo)

## Why I built it

**The problem:** I played college soccer, and there was always a coach telling me what to eat, what to train and when to rest. When that ended, I was on my own. I still had the data, but it was in different apps that don't talk to each other. My watch knew how I slept, Hevy knew what I lifted, and nothing knew what I ate. So when I felt weak in the gym, no app could tell me why.

**What Salvo solves:** it puts everything in one place and looks at it together. I can ask "why do I feel so weak today?" and get an answer from my own sleep, food and workouts. Then it tells me how hard to train, which muscles need rest and what to eat. I don't have to open three apps and guess.

## What it does

![Four screens: today's plan, the AI coach, the 3D body and the recovery score](docs/screens.png)

- **Today:** my week in one look, my next workout from Hevy, and how hard to go. After a bad night the weights go down. If only one muscle is tired, only its exercises do.
- **Ask coach:** I type or say a question. The AI writes a SQL query, reads my data and answers. I can open the query behind every answer.
- **Nutrition:** I take a photo or say what I ate. The AI estimates calories and protein, and I check it before it saves.
- **Body:** a 3D body that shows which muscles are ready and which need rest.
- **Health:** a recovery score with the last 14 days and what adds or takes away points. Also my sleep by night, HRV and resting heart rate next to my usual.
- **Activity outside the gym:** if I play a game or go for a run, that day's calories go up and my next leg workout gets lighter.
- **Morning question:** it asks how I feel before it shows the score, so the number can't change my answer.

## How it works

```mermaid
flowchart LR
  A[Hevy<br>workouts] -- webhook --> S
  B[Apple Watch<br>sleep and heart] -- Health Auto Export --> S
  C[Me<br>meals and habits] --> S
  S[FastAPI on Vercel] --> D[(PostgreSQL<br>Supabase)]
  S --> P[Web app]
  P -- question --> AI[Claude]
  AI -- read-only SQL --> D
  AI -- answer --> P
```

New workouts and last night's sleep come in by themselves.

## What I used, and for what

| Tool | What it does in Salvo |
|---|---|
| **Vercel** | Keeps the app online. Every time I push to GitHub, it updates by itself |
| **Supabase (PostgreSQL)** | The database. Workouts, sleep, heart, meals and habits all live here |
| **FastAPI (Python)** | The server. It gets the data, cleans it and sends it to the page |
| **Claude API** | The AI coach. It turns a question into SQL, reads the result and answers. It also estimates meals from a photo |
| **Hevy API** | Sends my workouts and my training plan. A webhook tells the app when I finish a workout |
| **Apple Watch and Health Auto Export** | Send my sleep, heart rate, HRV and activity every hour |
| **Whisper on Groq** | Turns my voice into text, so I can talk instead of type |
| **JavaScript and WebGL** | The page and the 3D body |
| **GitHub** | Keeps the code and its history |

## How I tested the AI

An answer can sound good and still be wrong, so I didn't want to just trust it. **I tested it with 50 questions:**

| Test | Result |
|---|---|
| 20 questions where I already knew the right answer from a SQL query | 20 of 20 |
| 5 trick questions about data that isn't there | It said the data was missing in all 5 |
| 5 advice questions on two models | 3 of 5 with the smaller model, 5 of 5 with the bigger one, so I use the bigger one |
| 20 coaching questions, with and without long coaching instructions, compared blind | The simpler version gave better answers, so I took the instructions out |

These are early tests with few workouts in the database. Advice is harder to grade than numbers, and it can still have mistakes. That's why every answer shows its query.

The tests are in [`fact_test.py`](fact_test.py) and [`coach_test.py`](coach_test.py).

## Keeping the data safe

- The AI uses a database user that can only read. I tried to delete data with it and the database said no.
- The app is behind a login. The webhooks need a secret.
- The demo never touches the database, the AI or the keys.
- The app doesn't keep my meal photos or voice recordings.

## What I learned

- **A failed test can mean the test is wrong.** My first grader said 2 of 5, but when I read the answers, all 5 were right.
- **Read the query, not only the score.** The AI thought it was 2024. The score looked fine, and only the SQL showed it.
- **Let code do the math.** The model made mistakes counting sets, so now SQL and Python do every calculation.
- **More instructions don't always help.** I only found out because I tested both versions.

## What's next

- **More wearables.** Today it reads Apple Watch and Hevy. It already takes data from Apple Health, so others like Whoop, Oura or Garmin can be added.
- **More accurate food.** Test the estimates against real labels and a scale.
- **Strength by muscle.** Tell me which muscles are getting stronger and which aren't moving, once there are enough workouts to compare.
- **A coach that gets better with time.** The more weeks of data it has, the more it can find. I'll repeat the advice tests when there are more workouts, and fix what's weak.

## Run it yourself

You need Python, a PostgreSQL database, a Claude API key and Hevy Pro (for its API).

1. Run `schema.sql` in your database, with your own password for `claude_reader`.
2. Copy `.env.example` to `.env` and fill it in.
3. Install and start it:

```bash
pip install -r requirements.txt uvicorn
uvicorn app:app
```

Then open http://localhost:8000. The demo is at `/demo`.

## About this repo

This is a clean copy of my app, without my health data. Salvo is a personal project, not medical advice.

Food drawings: [Fluent Emoji](https://github.com/microsoft/fluentui-emoji) by Microsoft (MIT). 3D body: based on [MakeHuman](http://www.makehumancommunity.org/) (CC0). Font: Inter (SIL Open Font License).

**Salvador Martinez** · [More projects](https://github.com/salvamtzromo)
