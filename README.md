# Badhao

**Ek aur set, ek aur kilo.**

A gym app that logs your sets by voice. Say *"aaj bench 60 kg, 3 sets of 8"* and it writes it down.
For a machine you don't know, it shows a video, three form cues, and reads them out loud.
At the end of a session it adds up what you did: total weight lifted, personal bests, and an estimated calorie burn.

**Live:** https://badhao.onrender.com · Built for the **Sarvam Year-End Hackathon** · Hit the Gym track · solo.

---

## What works today (v1)

- **Phone UI** (served at `/`): Today, Coach and History tabs
  - **Voice logging**: tap *Speak your set*, say "aaj bench press 60 kg, 3 sets of 8", check what it heard, tap **Add** — it writes all 3 sets. Saaras v4 transcribes, a rules parser turns the sentence into sets (Sarvam 105B is the fallback when the rules find no lift)
  - manual logging: pick a lift, weight × reps, delete a set, tonnage adds up live
  - **timed lifts**: plank, side plank, wall sit, hollow hold and the cardio machines (treadmill, stationary bike, elliptical, rowing machine, stair climber, skipping rope) are logged in seconds — "treadmill 20 minutes" by voice too; the summary adds hold time and a timed PR is your longest hold
  - a PR toast the moment a set beats your best
  - **rest timer**: starts after every set (90 s by default, from the profile), −15s / +15s / Skip, and Bulbul counts 10, 9, 8 … in English, then says "Rest over. Ek aur set." 
  - session summary: tonnage, sets, estimated kcal, personal bests, per-exercise breakdown
  - **exercise coach**: search a lift (debounced — one request per pause, not per keystroke), muscles, 3 form cues, the commonest mistake, a video link, and *Read the cues aloud* (Bulbul v3)
  - **language picker** (Mayura v1): the cues and the mistake in any of 10 Indian languages, and the read-aloud follows the chosen language
- **Plan tab — the smart plan**
  - *substep 1*: age, height, weight, gender, goal, days per week and months of experience → a level (**beginner / intermediate / advanced**) with the reason shown. Rules decide; Sarvam 105B can override the level with its own reason when it sees one.
  - *substep 2*: the week, built from the library — **warm-up stretches → cardio → main lifts → core → cool-down**. The level sets how many main lifts, sets and reps; the goal nudges cardio time, rest and reps; days per week picks the split (full body, upper/lower, push/pull/legs, a core day on 5). No lift repeats inside a session, and the week rotates through the library.
  - *gender*: a female beginner's plan treats push-ups as one level harder and picks machines and dumbbells instead; it comes back once she is past beginner. A starting-point adjustment, not a rule — the plan can always be swapped.
  - *substep 3*: every main and core lift has a **swap** — "Too hard" lists easier lifts of the same movement, "Too easy" lists harder ones (same pattern, ranked by level). A swap is remembered, never duplicates a lift already in that day, and **Reset swaps** undoes them all.
  - *substep 4 (first half)*: **Start this day** turns a plan day into a session — Today shows "Next up: Arm Circles · set 1 of 1", pre-picks the lift, and after each set Bulbul says "Next up: Hip Circles" before the rest countdown. **Change focus** re-focuses a day (e.g. Lower body → Arms day) and remembers it.
  - *substep 4 (second half)*: **Week split** — pick a focus for each day (full body, upper, lower, push, pull, legs, core, arms) and whether core is **every day** or gets **its own day**. **My own plan** — build your own days from the library (sets, reps or seconds) and Badhao wraps them in the same warm-up, cardio and cool-down; switch between *Badhao's plan* and *My own plan* any time.
  - **tabs**: *Week split* (draft editor — nothing saves until **Save split**), *Badhao's plan* (the generated week + **Review my plan**), *My own plan* (your own days and the builder).
  - **Review my plan** — judges the load inside each day (sets, reps, rest, cardio), never the number of days — Token Factory (`glm5.3-flash`) reads the week with your details and replies with a verdict (ok / too much / too little), 2–3 notes, and optional **tweaks** (rest, reps, sets only — cardio and stretches stay fixed). *Apply to my plan* folds them in (clamped to sane ranges); *Clear tweaks* undoes it. **Mayura** translates the review — pick the language in the little dropdown beside *Review my plan*. The same review works on **My own plan** too, and an applied tweak overrides the sets/reps typed in the builder.
  - **What weight next?** (Sarvam Prism): on any lift you have logged, a probability that you should increase, hold or reduce the weight today.
  - **Add a lift**: type the name and *Autofill the rest with Sarvam 105B* — one tool call (`fill_exercise`) returns the muscles, equipment, 3 cues and the commonest mistake; *Close* shuts the form. The custom builder's lift search links straight here when a lift is missing.
  - **Collapsible day cards**: each day in the plan is a closed row — tap the title to open its warm-up, cardio, main work and cool-down.
  - **Stretch timer**: when the next-up exercise is timed (a stretch, a hold, a cardio block) a "Start 40 s timer" button counts down and then asks "Done with Arm Circles?" — *Yes, log it* writes the set. Stretches are 40 s now, and only timed lifts say "hold".
  - the details form hides behind **Edit details** once saved.
- **Accounts**: sign up with email + username + password (or sign in with either), a 30-day httpOnly cookie session, and everything — profile, plan, sessions, swaps — is per user. Signing up claims whatever was built anonymously before. Passwords are PBKDF2-hashed; the password hash never leaves the server. The whole app sits behind the sign-in page; **Continue with Google** appears when `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` are set.
- **Open library**: 61 seeded exercises (49 lifts, 6 cardio machines, 12 stretches), and you can add your own from Coach → *Add a lift* (name, muscles, cues); a new lift is in the dropdown and matched by voice straight away
- **API**: exercise library, sessions, sets, summary, profile, voice parse, speak

Not built yet: a smart workout plan, the deploy.

## Sarvam products used

| Product | Model / endpoint | Where in the code | What it does here |
| --- | --- | --- | --- |
| Saaras v4 — speech to text | `saaras:v4`, `mode=codemix` · `POST /speech-to-text` | `app/sarvam.py` `transcribe()` → `POST /api/voice/parse` | turns a spoken set ("aaj bench press 60 kg, 3 sets of 8") into a transcript |
| Bulbul v3 — text to speech | `bulbul:v3` · `POST /text-to-speech` | `app/sarvam.py` `speak()` → `POST /api/speak` | reads the form cues aloud, and speaks the rest-timer countdown (10…1) and "Rest over. Ek aur set." |
| Sarvam 105B — chat | `sarvam-105b` · `POST /v2/chat/completions` | `app/voice.py` `parse_llm()` → `POST /api/voice/parse` | fallback parser: turns a messy voice log into structured sets when the rules parser finds no lift |
| Token Factory — GLM-5.3 Flash | `glm5.3-flash` · `POST /v2/chat/completions` | `app/plan.py` `review_plan()` → `POST /api/plan/review` | reads the week with the user's details and says whether the load is feasible (verdict + notes) |
| Sarvam Prism — decisions | `sarvam-prism` · `POST /v2/systemone` | `app/sarvam.py` `decide()` → `POST /api/exercises/{id}/next-weight` | the coach's *What weight next?*: increase / hold / reduce with a calibrated probability, from your last session on that lift |
| Mayura v1 — translate | `mayura:v1` · `POST /translate` | `app/sarvam.py` `translate()` → `POST /api/exercises/{id}/translate` | the coach screen's language picker: the three form cues and the commonest mistake in Hindi, Tamil, Telugu, Bengali, Marathi, Gujarati, Kannada, Malayalam, Punjabi or Odia; Bulbul then reads them in that language |

All four calls sit in `app/sarvam.py` (one httpx client, key in the `api-subscription-key` header).

## Stack

- **FastAPI** + **SQLite** (one file, `data/badhao.db`, created and seeded on first start)
- Plain Python, no build step

## Run it

```bash
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Open http://127.0.0.1:8000/docs for the interactive API docs.

```bash
pytest -q          # 85 tests, all green
```

Then open http://127.0.0.1:8000/ on your phone (same Wi-Fi) or in a narrow browser window.

## Deploy (Render, free)

`render.yaml` is a Blueprint — Render reads it and sets everything up.

1. render.com → **New → Blueprint** → pick the `badhao` GitHub repo.
2. It asks for `SARVAM_API_KEY` — paste your `badhao-dev` key (it is stored in Render, never in git).
3. Deploy. You get a URL like `https://badhao.onrender.com`; the health check is `/api/health`.
4. Open that URL on your phone — it is HTTPS, so the microphone and audio work there too.

Notes:
- A free instance sleeps when idle; the first visit after a nap takes a little while to wake.
- On the free plan the disk is ephemeral: the SQLite file is rebuilt and reseeded whenever the service restarts **or spins down after 15 idle minutes** — accounts, sessions and plans go with it. Set `DATABASE_URL` (see *Persist the data* below) to keep everything in Postgres instead.
- `Dockerfile` is in the repo if you would rather use Hugging Face Spaces, Fly or Railway.

## Persist the data (Render Postgres, free)

A Render free web service has an ephemeral filesystem: SQLite is wiped every time it spins down (15 idle minutes) or redeploys — which also signs everyone out. The app speaks Postgres too: set `DATABASE_URL` and it uses that instead. SQLite stays the default locally and for the tests.

1. Render → **New → Postgres** → create a free database (free ones expire 30 days after creation).
2. Copy its **Internal Database URL**.
3. On the `badhao` web service → **Environment** → add `DATABASE_URL` = that URL → save (it redeploys).
4. Done — tables and the 61 exercises are created on first start.

Using the *external* database URL from your laptop? Add `?sslmode=require` to it.

## Android app (PWABuilder)

The site is a PWA already: `/manifest.webmanifest`, icons (`app/static/icon-*.png`) and a service worker at `/sw.js`.

1. Go to **pwabuilder.com**, paste `https://badhao.onrender.com`, let it read the manifest.
2. **Package for Android** → download the APK. **Download and keep the signing key** — you need the same key to ship updates.
3. Sideload the APK on your phone to test (allow install from unknown sources).
4. To open without the browser bar: PWABuilder also gives you an `assetlinks.json` with your key's SHA-256 fingerprint. Put it at `app/static/.well-known/assetlinks.json` and push — `/.well-known/assetlinks.json` already serves it.

**Rebuilding:** the APK is a Trusted Web Activity — it loads the live site, so a deploy to Render shows up in the app right away. Rebuild the APK only when the name, icon, package id or manifest change.

## API

| Method | Path | What it does |
| --- | --- | --- |
| GET | `/` | the phone UI (HTML + `app/static/app.js`, `styles.css`) |
| GET | `/api/health` | liveness + version |
| POST | `/api/voice/parse` | multipart audio (≤30 s) → transcript + sets to confirm |
| POST | `/api/speak` | text → wav audio (Bulbul v3) |
| GET | `/api/exercises?q=bench` | search the library by name, spoken alias or muscle |
| GET | `/api/exercises/{id}` | cues, muscles, equipment, video link |
| POST | `/api/exercises` | add your own lift — searchable and voice-matchable at once |
| POST | `/api/exercises/{id}/translate` | Mayura: a lift's cues + mistake in one of 10 Indian languages (cached) |
| GET | `/api/plan` | the week's sessions for this profile (warm-up → cardio → main → core → cool-down), with swaps applied |
| GET | `/api/exercises/{id}/alternatives?direction=easier\|harder` | same-pattern lifts that are easier or harder |
| POST | `/api/plan/swap` | swap one lift for another and return the rebuilt week |
| POST | `/api/plan/day/{day}/focus` | re-focus one day (arms, push, pull, legs, upper, lower, full, core) or `""` for the default |
| PUT | `/api/plan/split` | the user's week: a focus per day + `core_mode` (`daily` \| `own_day`) |
| PUT | `/api/plan/custom` | save the user's own days (exercise ids, sets, reps/seconds) and switch to them |
| POST | `/api/plan/mode` | switch between the generated plan and the user's own |
| POST | `/api/plan/review` | Token Factory review of the current week (verdict + notes, Mayura-translated) |
| POST | `/api/exercises/{id}/next-weight` | Sarvam Prism: increase / hold / reduce, with probabilities |
| POST | `/api/auth/signup` | email + username + password → account + cookie session |
| POST | `/api/auth/login` | email or username + password → cookie session |
| POST | `/api/auth/logout` | drop the session |
| GET | `/api/auth/me` | the signed-in user (or `null`) and whether Google sign-in is configured |
| GET | `/api/auth/google/start` | redirect to Google's consent screen (sets a state cookie) |
| GET | `/api/auth/google/callback` | Google sends the browser back here → account + cookie, redirect to `/` |
| DELETE | `/api/plan/swaps` | clear every swap |
| POST | `/api/sessions` | start a workout session (optionally with a `plan` of exercises to walk through) |
| GET | `/api/sessions` | recent sessions with sets and tonnage |
| GET | `/api/sessions/{id}` | one session with its sets, its plan and the `next_up` exercise |
| POST | `/api/sessions/{id}/sets` | log a set; replies with `is_pr` and `previous_best_kg` |
| DELETE | `/api/sets/{id}` | remove a set |
| POST | `/api/sessions/{id}/finish` | end the session, return the summary |
| GET | `/api/sessions/{id}/summary` | the summary on its own |
| GET / PUT | `/api/profile` | body weight, rest time, and the plan inputs (age, height, gender, goal, days/week, experience) — PUT also recomputes the level |

### Example

```bash
SID=$(curl -s -X POST localhost:8000/api/sessions -H 'content-type: application/json' -d '{}' | jq -r .id)

curl -s -X POST localhost:8000/api/sessions/$SID/sets \
  -H 'content-type: application/json' \
  -d '{"exercise_id":"barbell-bench-press","weight_kg":60,"reps":8}'
# -> {"set":{...},"is_pr":true,"previous_best_kg":null}

curl -s -X POST localhost:8000/api/sessions/$SID/finish
# -> {"sets":1,"tonnage_kg":480.0,"est_kcal":...,"prs":[...]}
```

## Data model

```
exercise(id, name, aliases[], primary_muscles[], secondary_muscles[], equipment,
         cues[3], mistake, youtube_query, youtube_id, measure,   -- measure: reps | duration
         kind, pattern, min_level, phase)   -- kind: lift | stretch | cardio; pattern: push, pull, squat,
                                            -- hinge, core, arms, shoulders, calves, carry;
                                            -- min_level 1-3; phase for stretches: warmup | cooldown

session(id, started_at, ended_at, note)

set(id, session_id, exercise_id, weight_kg, reps, duration_seconds, rir, source, logged_at)
   -- a set is either reps (weight × reps) or duration_seconds (plank, wall sit)

users(id, email, username, password_hash, created_at)
auth_tokens(token, user_id, created_at)          -- cookie sessions (30 days)

profile(user_id, key, value) -- per user; body_weight_kg, rest_seconds, age, height_cm, gender, goal,
                                days_per_week, experience_months, level, level_reason, level_source
```

## How the summary is counted

- **Tonnage** = Σ weight_kg × reps (rep sets only; a hold adds to **hold time** instead)
- **PR** = this session's best weight for a lift beats the best weight logged for it in any earlier session
- **Estimated kcal** = MET (5.0 for resistance training) × body weight in kg × hours. It is an estimate from a standard formula, and the API says so (`kcal_is_estimate: true`) — it is not measured

## Notes

- **Video links**: each lift stores a YouTube *search* link (`youtube_url`) so nothing rots. Once a video is hand-checked for a lift, set its `youtube_id` and the API will link straight to the video instead.
- **Voice aliases**: every lift has spoken aliases (`bench`, `rdl`, `ohp`), ready for the voice-logging step to match against a transcript.
- `SARVAM_API_KEY` goes in `.env` (see `.env.example`) — never commit it. It is read on start and sent as the `api-subscription-key` header.
- Sarvam products used: **Saaras v4** (speech → text), **Bulbul v3** (text → speech), **Sarvam 105B** (fallback parser for voice logs).

## Roadmap

- [x] Phone UI: today's workout, exercise coach, summary
- [x] Voice logging: Saaras v4 → parsed set → confirm with one tap
- [x] Exercise coach: 3 cues read aloud by Bulbul v3
- [x] Rest timer with a spoken countdown
- [x] Smart workout plan, substep 1: profile inputs → level (rules + 105B override)
- [x] Smart workout plan, substep 2: build the week from the library (stretches → cardio → main → core → cool-down)
- [x] Smart workout plan, substep 3: swap an exercise that is too hard or too easy
- [x] Smart workout plan, substep 4a: spoken "next up" and a flexible focus (arms instead of legs)
- [x] Smart workout plan, substep 4b: own week split, core day choice, and the user's own plan
- [x] Login / signup (email + username; per-user data)
- [x] Mayura: cues in 10 Indian languages
- [ ] Deploy + README + demo video
