-- Run once in PostgreSQL (I use Supabase).
-- checkins, sore and hrv_readings are created by the app the first time they are needed.

CREATE TABLE workout_sets (           -- one row per set, from Hevy
  workout_id text, exercise_index int, set_number int,
  workout_title text, start_time timestamptz, end_time timestamptz,
  exercise text, set_type text, weight_lb numeric, reps int, duration_seconds int,
  PRIMARY KEY (workout_id, exercise_index, set_number)
);

CREATE TABLE daily_health (           -- one row per day, from the Apple Watch
  day date PRIMARY KEY,
  sleep_hours numeric, resting_hr numeric, hrv numeric, steps int, exercise_min numeric,
  active_kcal int, resting_kcal int, weight_lb numeric,
  respiratory_rate numeric, wrist_temp_f numeric,
  sleep_deep numeric, sleep_rem numeric, sleep_core numeric, sleep_awake numeric,
  sleep_start timestamptz, sleep_end timestamptz
);

CREATE TABLE meals (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  eaten_at timestamptz NOT NULL DEFAULT now(),
  name text NOT NULL, items jsonb NOT NULL,
  calories int NOT NULL, protein_g int NOT NULL, carbs_g int NOT NULL, fat_g int NOT NULL
);

CREATE TABLE insights (day date PRIMARY KEY, title text NOT NULL, text text NOT NULL, created_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE athlete_profile (id int PRIMARY KEY DEFAULT 1 CHECK (id = 1), height_in int);

-- The AI connects as this user. It can read and nothing else.
CREATE ROLE claude_reader LOGIN PASSWORD 'choose-a-long-password';
ALTER ROLE claude_reader SET statement_timeout = '5s';
GRANT SELECT ON workout_sets, daily_health, meals, insights, athlete_profile TO claude_reader;

ALTER TABLE workout_sets    ENABLE ROW LEVEL SECURITY;
ALTER TABLE daily_health    ENABLE ROW LEVEL SECURITY;
ALTER TABLE meals           ENABLE ROW LEVEL SECURITY;
ALTER TABLE insights        ENABLE ROW LEVEL SECURITY;
ALTER TABLE athlete_profile ENABLE ROW LEVEL SECURITY;
CREATE POLICY reader_select ON workout_sets    FOR SELECT TO claude_reader USING (true);
CREATE POLICY reader_select ON daily_health    FOR SELECT TO claude_reader USING (true);
CREATE POLICY reader_select ON meals           FOR SELECT TO claude_reader USING (true);
CREATE POLICY reader_select ON insights        FOR SELECT TO claude_reader USING (true);
CREATE POLICY reader_select ON athlete_profile FOR SELECT TO claude_reader USING (true);
