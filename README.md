# Badhao

**Ek aur set, ek aur kilo.**

A gym app that logs your sets by voice. Say *"aaj bench 60 kg, 3 sets of 8"* and it writes it down.
For a machine you don't know, it shows a video, three form cues, and reads them out loud.
At the end of a session it adds up what you did: total weight lifted, personal bests, and an estimated calorie burn.

Built for the **Sarvam Year-End Hackathon** · Hit the Gym track · solo.

---

## What works today (steps 1-2)

- **Phone UI** (served at `/`): Today, Coach and History tabs
  - start a session, pick a lift, log weight × reps, delete a set, see sets and tonnage add up
  - a PR toast the moment a set beats your best
  - session summary: tonnage, sets, estimated kcal, personal bests, per-exercise breakdown
  - exercise coach: search a lift, see its muscles, 3 form cues, the commonest mistake, and a video link
- **API**: the exercise library (39 lifts), sessions, sets, summary, profile

Not built yet: voice logging, spoken cues, a rest timer, the deploy.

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
pytest -q          # 10 tests, all green
```

Then open http://127.0.0.1:8000/ on your phone (same Wi-Fi) or in a narrow browser window.

## API

| Method | Path | What it does |
| --- | --- | --- |
| GET | `/` | the phone UI (HTML + `app/static/app.js`, `styles.css`) |
| GET | `/api/health` | liveness + version |
| GET | `/api/exercises?q=bench` | search the library by name, spoken alias or muscle |
| GET | `/api/exercises/{id}` | cues, muscles, equipment, video link |
| POST | `/api/sessions` | start a workout session |
| GET | `/api/sessions` | recent sessions with sets and tonnage |
| GET | `/api/sessions/{id}` | one session with its sets |
| POST | `/api/sessions/{id}/sets` | log a set; replies with `is_pr` and `previous_best_kg` |
| DELETE | `/api/sets/{id}` | remove a set |
| POST | `/api/sessions/{id}/finish` | end the session, return the summary |
| GET | `/api/sessions/{id}/summary` | the summary on its own |
| GET / PUT | `/api/profile` | body weight (kg) and rest time (s) |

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
         cues[3], mistake, youtube_query, youtube_id)

session(id, started_at, ended_at, note)

set(id, session_id, exercise_id, weight_kg, reps, rir, source, logged_at)

profile(key, value)          -- body_weight_kg, rest_seconds
```

## How the summary is counted

- **Tonnage** = Σ weight_kg × reps
- **PR** = this session's best weight for a lift beats the best weight logged for it in any earlier session
- **Estimated kcal** = MET (5.0 for resistance training) × body weight in kg × hours. It is an estimate from a standard formula, and the API says so (`kcal_is_estimate: true`) — it is not measured

## Notes

- **Video links**: each lift stores a YouTube *search* link (`youtube_url`) so nothing rots. Once a video is hand-checked for a lift, set its `youtube_id` and the API will link straight to the video instead.
- **Voice aliases**: every lift has spoken aliases (`bench`, `rdl`, `ohp`), ready for the voice-logging step to match against a transcript.
- `SARVAM_API_KEY` goes in `.env` (see `.env.example`) — never commit it. It is not used yet.

## Roadmap

- [x] Phone UI: today's workout, exercise coach, summary
- [ ] Voice logging: Saaras v4 → Sarvam 105B → a set you confirm with one tap
- [ ] Exercise coach: 3 cues read aloud by Bulbul v3
- [ ] Rest timer with a spoken countdown
- [ ] Deploy + README + demo video
