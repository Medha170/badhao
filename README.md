# Badhao

**Ek aur set, ek aur kilo.**

A gym app that logs your sets by voice, coaches the lift, and builds the week that fits you.

Say *"aaj bench press 60 kg, 3 sets of 8"* and it writes it down. Open a machine you don't know and it shows a video, three form cues, and reads them out loud in your language. Fill in your age, goal, days and experience and it builds your week — warm-up, cardio, main lifts, core, cool-down — and a coach model reviews it before you start.

**Live:** https://badhao.onrender.com
**Android app (APK):** https://drive.google.com/file/d/1fLe5v33nJCbbNJS2N-BMAi8W6R_ZHR_E/view?usp=sharing

Built solo for the **Sarvam Year-End Hackathon** · Hit the Gym track.

---

## What it does

### Today — log the workout

- **Voice logging**: tap *Speak your set*, say "aaj bench press 60 kg, 3 sets of 8", check what it heard, tap **Add**. Saaras v4 transcribes, a rules parser turns the sentence into sets; Sarvam 105B is the fallback when the rules find no lift. Clips are capped at 30 s (the Saaras REST limit) and the recorder stops itself at 30 s.
- **Manual logging**: pick a lift, weight × reps, delete a set — tonnage adds up live.
- **Timed sets**: planks, wall sits and the cardio machines are logged in seconds — cardio in minutes ("treadmill 20 minutes" by voice too).
- **Rest timer**: starts after every set, −15 s / +15 s / Skip, and Bulbul counts 10, 9, 8 … then says "Rest over. Ek aur set."
- **Next up**: the day's plan is walked through — "Next up: Arm Circles · set 1 of 1", spoken before each rest countdown.
- **Stretch timer**: when the next-up is timed, a *Start 40 s timer* button counts down, then asks "Done with Arm Circles?" — *Yes, log it* writes the set.
- **PR toast** the moment a set beats your best; **session summary** with tonnage, sets, estimated kcal, personal bests and a per-exercise breakdown.

### Coach — learn the lift

- 61 seeded exercises (49 lifts, 6 cardio machines, 12 stretches) with muscles, equipment, three form cues, the commonest mistake and a video link.
- Search is debounced (250 ms) — one request per pause, not per keystroke.
- **Read the cues aloud** (Bulbul v3), in any of 10 Indian languages — the cues and the mistake are translated by Mayura v1.
- **What weight next?** — Sarvam Prism reads your last session on that lift and answers *increase / hold / reduce* with a calibrated probability.
- **Add a lift** — type the name, and *Autofill the rest with Sarvam 105B* fills muscles, equipment, cues and the commonest mistake through a `fill_exercise` tool call. A new lift is searchable and voice-matchable straight away.

### Plan — the week that fits you

- **Level** from age, height, weight, gender, goal, days per week and months of experience — rules decide, Sarvam 105B can override with its own reason.
- **The week**: warm-up stretches → cardio → main lifts → core → cool-down. Level sets how many main lifts, sets and reps; goal nudges cardio, rest and reps; days per week picks the split (full body, upper/lower, push/pull/legs, a core day on 5).
- **Swap** any lift — *Too hard* lists easier lifts of the same movement, *Too easy* lists harder ones. *Reset swaps* undoes them.
- **Change focus** re-focuses a day (Lower body → Arms day).
- **Week split**: pick a focus per day and whether core is every day or gets its own day. Nothing saves until *Save split*.
- **My own plan**: search a lift, add it, and Badhao wraps the day in a random warm-up (3 stretches), a cardio block and a cool-down — picked fresh per day. Add as many days as you like, remove one any time.
- **Review my plan**: a Token Factory model (`glm5.3-flash`) reads the week and replies with a verdict (ok / too much / too little), 2–3 notes, and optional tweaks (rest, reps, sets). *Apply to my plan* folds them in; *Clear tweaks* undoes it. Mayura translates the review — pick the language beside the button. It judges the load inside each day, never the number of days.
- Each day is a closed card — tap the title to open it.

### Accounts

- Sign up with email + username + password, or **Continue with Google** (OAuth code flow). Sign in with either the email or the username.
- 30-day httpOnly cookie session; passwords are PBKDF2-hashed and never leave the server.
- Everything — profile, plan, swaps, sessions, history — belongs to one user. The whole app sits behind the sign-in page.
- Signing up claims whatever was built anonymously before.

---

## Sarvam products used

| Product | Model / endpoint | Where in the code | What it does here |
| --- | --- | --- | --- |
| **Saaras v4** — speech to text | `saaras:v4`, `mode=codemix` · `POST /speech-to-text` | `app/sarvam.py` `transcribe()` → `POST /api/voice/parse` | turns a spoken set into a transcript |
| **Bulbul v3** — text to speech | `bulbul:v3` · `POST /text-to-speech` | `app/sarvam.py` `speak()` → `POST /api/speak` | reads the form cues aloud, speaks the rest countdown (10…1), "Rest over. Ek aur set." and the next-up line |
| **Sarvam 105B** — chat | `sarvam-105b` · `POST /v2/chat/completions` | `app/voice.py` `parse_llm()`, `app/plan.py` level override, `app/main.py` `autofill_exercise()` | fallback parser for messy voice logs; the level override; the add-a-lift autofill (tool call `fill_exercise`) |
| **Token Factory** — GLM-5.3 Flash | `glm5.3-flash` · `POST /v2/chat/completions` | `app/plan.py` `review_plan()` → `POST /api/plan/review` | *Review my plan*: verdict, notes and tweaks for the week |
| **Sarvam Prism** — decisions | `sarvam-prism` · `POST /v2/systemone` | `app/sarvam.py` `decide()` → `POST /api/exercises/{id}/next-weight` | *What weight next?*: increase / hold / reduce with a calibrated probability |
| **Mayura v1** — translate | `mayura:v1` · `POST /translate` | `app/sarvam.py` `translate()` → `POST /api/exercises/{id}/translate`, `POST /api/plan/review` | the coach's 10-language picker (cues + mistake) and the translated plan review |

Every call lives in `app/sarvam.py` — one httpx client, the key in the `api-subscription-key` header.

## Stack

- **FastAPI** + **SQLite** by default (`data/badhao.db`, created and seeded on first start) — or **Postgres** when `DATABASE_URL` is set
- Phone-first PWA: `/manifest.webmanifest`, icons, a service worker at `/sw.js`, installable
- Plain Python, no build step · 94 tests

## Run it

```bash
pip install -r requirements.txt
cp .env.example .env          # add SARVAM_API_KEY (and the Google keys if you want Google sign-in)
uvicorn app.main:app --reload
```

Open http://127.0.0.1:8000/ (narrow window or phone), and http://127.0.0.1:8000/docs for the API.

```bash
pytest -q          # 94 tests, all green
```

## Deploy (Render, free)

`render.yaml` is a Blueprint — Render reads it and sets everything up.

1. render.com → **New → Blueprint** → pick the `badhao` GitHub repo.
2. It asks for `SARVAM_API_KEY` — paste your Indus key (stored in Render, never in git).
3. Deploy → `https://badhao.onrender.com`; the health check is `/api/health`.
4. Open that URL on your phone — it is HTTPS, so the microphone and audio work there too.

### Persist the data (Render Postgres, free)

A Render free web service has an ephemeral filesystem: SQLite is wiped whenever it spins down (15 idle minutes) or redeploys — which also signs everyone out. The app speaks Postgres too: set `DATABASE_URL` and it uses that instead.

1. Render → **New → Postgres** → create a free database (free ones expire 30 days after creation).
2. Copy its **Internal Database URL**.
3. On the `badhao` web service → **Environment** → add `DATABASE_URL` = that URL → save (it redeploys).
4. Done — tables and the 61 exercises are created on first start.

Using the *external* URL from your laptop? Add `?sslmode=require`.

### Google sign-in

1. Google Cloud Console → **APIs & Services → OAuth consent screen** (External; add your Gmail under **Test users**).
2. **Credentials → Create credentials → OAuth client ID → Web application**, with redirect URIs
   `https://badhao.onrender.com/api/auth/google/callback` and `http://localhost:8000/api/auth/google/callback`.
3. Put `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` in Render's Environment (and your local `.env`).

The *Continue with Google* button appears on the sign-in screen only when both keys are set.

## Android app

The APK is a **Trusted Web Activity** packaged with PWABuilder from the live site:

**Download:** https://drive.google.com/file/d/1fLe5v33nJCbbNJS2N-BMAi8W6R_ZHR_E/view?usp=sharing

- It loads `https://badhao.onrender.com` live, so every deploy shows up in the app without a rebuild.
- `app/static/.well-known/assetlinks.json` holds the signing key's SHA-256 fingerprint, served at `/.well-known/assetlinks.json` — that is what removes the browser bar.
- Rebuild the APK only when the name, icon, package id or manifest change (and sign with the same key).
- The APK does not declare `RECORD_AUDIO`, so voice logging is used in Chrome; everything else works inside the app.

## API

| Method | Path | What it does |
| --- | --- | --- |
| GET | `/` | the phone UI |
| GET | `/api/health` | liveness + version |
| POST | `/api/voice/parse` | multipart audio (≤30 s) → transcript + sets to confirm |
| POST | `/api/speak` | text → wav audio (Bulbul v3) |
| GET | `/api/exercises?q=bench` | search the library by name, spoken alias or muscle |
| GET | `/api/exercises/{id}` | cues, muscles, equipment, video link |
| POST | `/api/exercises` | add your own lift |
| POST | `/api/exercises/autofill` | Sarvam 105B fills a new lift from its name (tool call) |
| POST | `/api/exercises/{id}/translate` | Mayura: cues + mistake in one of 10 Indian languages (cached) |
| POST | `/api/exercises/{id}/next-weight` | Sarvam Prism: increase / hold / reduce, with probabilities |
| GET | `/api/exercises/{id}/alternatives?direction=easier\|harder` | same-pattern lifts that are easier or harder |
| GET | `/api/plan` | the week (warm-up → cardio → main → core → cool-down) with swaps and tweaks applied |
| POST | `/api/plan/swap` · DELETE `/api/plan/swaps` | swap one lift / clear every swap |
| POST | `/api/plan/day/{day}/focus` | re-focus one day (arms, push, pull, legs, upper, lower, full, core) |
| PUT | `/api/plan/split` | the week: a focus per day + `core_mode` (`daily` \| `own_day`) |
| PUT | `/api/plan/custom` | save the user's own days and switch to them |
| POST | `/api/plan/mode` | switch between the generated plan and the user's own |
| POST | `/api/plan/review` | Token Factory review (verdict + notes + tweaks, Mayura-translated) |
| POST · DELETE | `/api/plan/tweaks` | apply the review's tweaks / clear them |
| POST | `/api/auth/signup` · `/api/auth/login` · `/api/auth/logout` | accounts + cookie session |
| GET | `/api/auth/me` | the signed-in user (or `null`) and whether Google is configured |
| GET | `/api/auth/google/start` · `/api/auth/google/callback` | Google OAuth code flow |
| POST | `/api/sessions` | start a session (optionally with a `plan` to walk through) |
| GET | `/api/sessions` · `/api/sessions/{id}` | recent sessions / one session with its sets and `next_up` |
| POST | `/api/sessions/{id}/sets` | log a set; replies with `is_pr` and `previous_best_kg` |
| DELETE | `/api/sets/{id}` | remove a set |
| POST | `/api/sessions/{id}/finish` · GET `.../summary` | end the session and return the summary |
| GET · PUT | `/api/profile` | body weight, rest time and the plan inputs — PUT recomputes the level |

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

users(id, email, username, password_hash, created_at)
auth_tokens(token, user_id, created_at)          -- cookie sessions (30 days)

session(id, user_id, started_at, ended_at, note, plan)

set(id, session_id, exercise_id, weight_kg, reps, duration_seconds, rir, source, logged_at)
   -- a set is either reps (weight × reps) or duration_seconds (plank, wall sit)

profile(user_id, key, value) -- per user: body_weight_kg, rest_seconds, age, height_cm, gender, goal,
                                days_per_week, experience_months, level, level_reason, level_source,
                                plan_mode, custom_plan, plan_tweaks, swaps, day_focus, split, core_mode
```

## How the summary is counted

- **Tonnage** = Σ weight_kg × reps (rep sets only; a hold adds to **time** instead)
- **PR** = this session's best weight for a lift beats the best weight logged for it in any earlier session
- **Estimated kcal** = MET (5.0 for resistance training) × body weight in kg × hours. A standard formula, and the API says so (`kcal_is_estimate: true`) — it is not measured.

## Notes

- **Video links**: each lift stores a YouTube *search* link, so nothing rots. Once a video is hand-checked, set its `youtube_id` and the API links straight to the video.
- **Voice aliases**: every lift has spoken aliases (`bench`, `rdl`, `ohp`) that the parser matches against a transcript.
- `SARVAM_API_KEY` goes in `.env` (see `.env.example`) — never commit it. It is read on start and sent as the `api-subscription-key` header.
- The `/api/speak` audio is cached server-side, so a repeated countdown costs nothing.

## Roadmap

- [x] Phone UI: today's workout, exercise coach, summary
- [x] Voice logging: Saaras v4 → parsed set → confirm with one tap
- [x] Exercise coach: 3 cues read aloud by Bulbul v3
- [x] Rest timer with a spoken countdown, next-up voice, stretch timer
- [x] Smart workout plan: profile inputs → level → week → swap → focus → own split → own plan
- [x] Accounts: email/username and Google sign-in, per-user data
- [x] Mayura: cues and plan review in 10 Indian languages
- [x] Sarvam Prism: what weight next
- [x] Token Factory: review my plan with applyable tweaks
- [x] Add a lift with a Sarvam 105B tool-call autofill
- [x] Postgres support, PWA manifest + service worker, Android APK
- [x] Deploy, README, demo video

---

Built by **Medha Shree** for the Sarvam Year-End Hackathon.
