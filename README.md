# RMS Routing (Capstone prototype)

Students often file RMS requests under the wrong category. Staff then forward the request between departments, and a simple request can take 6+ days.
This prototype reads what the student wrote and routes the request to the desk that can resolve it, on LPU's real category list (539 routes).

## How it works

```
Student describes the problem
   └─► 1. Topic   score 305 topics using their route cards (keywords, names, example requests)
   └─► 2. Place   hostel / block / library / security sector, from the text or the student's profile
   └─► 3. Confidence
          ├─ 75%+    categories filled in, one click to file
          ├─ 45-75%  top 3 shown, student confirms
          └─ < 45%   top 3, manual dropdowns, or the triage desk
Staff "Not my department" ──► next best desk that hasn't had it, or triage; every move is logged
```

- Most routes repeat one issue per building ("Mess" exists once per hostel), so the router picks the topic and the place separately, then joins them into the RMS route and its desk.
- Each topic's route card says what it handles, which look-alikes go elsewhere, 4 example requests and the keywords students type (`data/route_cards/`).
- The engine never reads the request dataset, so `data/dataset/` stays a held-out test set.
- Optional: set `ANTHROPIC_API_KEY` and requests the rules engine is unsure about (below 45%) also go to Claude, with emails and long numbers masked first. Off by default.

## Run it

Backend (terminal 1). API docs at http://localhost:8000/docs:

```bash
cd backend
pip install -r requirements.txt
uvicorn app:app --port 8000
```

Frontend (terminal 2):

```bash
cd frontend
npm install
npm run dev
```

Open http://localhost:5173. Use the examples on **Log a request**, then open **Staff console**. Tests: `cd backend` then `python -m pytest -q`.

## Analysis

Request registers (`.xlsx`, Week 1 format), survey exports (`.csv`) and category captures (`.json`) go in `data/raw/`, which is git-ignored because they hold personal data.

```bash
pip install -r analysis/requirements.txt
python analysis/register_stats.py      # Part 2
python analysis/survey_stats.py        # Part 2
python analysis/build_taxonomy.py      # Part 3
python analysis/build_dataset.py       # Part 4
python analysis/build_topics.py        # Parts 6, 8: 539 routes -> 305 topics + places
python analysis/build_route_cards.py   # Part 6: check and merge the route cards
python analysis/evaluate_router.py     # Part 8: held-out accuracy (--dev for the tuning half)
python analysis/confusion_map.py       # Part 5: run after evaluate_router.py
```

Build the survey form by pasting `survey/create_form.gs` into a new project at https://script.google.com and running `createRmsSurvey`. Capture the RMS categories by pasting `capture/rms_taxonomy.js` into the browser console on the RMS Log Request form, once per Category Type.

## Files

| Path | What it is |
|---|---|
| `ROADMAP.md` | The 20-part plan and the status of each part |
| `backend/routing.py` | Part 8: rules engine v0 (topic scoring, place reading, confidence) |
| `backend/app.py` | Parts 8–10: FastAPI routes for routing, filing, desk queues, "Not my department", stats |
| `backend/store.py` | SQLite storage for demo requests and their event log (`backend/rms_demo.db`, git-ignored) |
| `backend/claude_fallback.py` | Optional Claude fallback for unsure requests (early Part 13) |
| `backend/tests/` | API tests |
| `frontend/src/Portal.jsx` | Part 9: describe-first student form |
| `frontend/src/Console.jsx` | Part 10: staff console |
| `analysis/register_stats.py` | Part 2: forward rate and days to close from the registers in `data/raw/` |
| `analysis/survey_stats.py` | Part 2: misroute rate, days lost and missed deadlines from the survey export |
| `survey/create_form.gs` | Part 2: Google Apps Script that builds the student survey form |
| `capture/rms_taxonomy.js` | Part 3: browser-console script that reads every RMS category from the Log Request form, read-only |
| `analysis/build_taxonomy.py` | Part 3: turns the captures into the files in `data/taxonomy/`, with staff names replaced by desk codes |
| `data/taxonomy/` | Part 3 output, plus `rms_topics.csv`/`.json`: the 305 topics and which routes they cover |
| `analysis/build_dataset.py` | Part 4: the anonymised, labelled request dataset and its data card |
| `data/contribute/` | Part 4: template and guide for students who choose to share their own RMS history |
| `data/dataset/` | Part 4 output: `requests.csv`, `review.csv` and `DATA_CARD.md`; the router's real test set |
| `analysis/confusion_map.py` | Part 5: look-alike departments, repeated option names, cost of a forward |
| `data/route_cards/` | Part 6: `route_cards.json`/`.csv` and `staff_check_sample.csv` for a staff review |
| `data/eval/` | Part 8: `synthetic_test.csv` (200 requests by a separate author; even ids tune, odd ids test) and `router_misses.csv` |
| `analysis/output/router_eval.json` | Part 8: the accuracy numbers |
| `reports/pages/` | Source of the published Part 5, 6 and 7 pages |

## Next steps

See [ROADMAP.md](ROADMAP.md) for the 20-part plan and where each part stands.

## Live demo on Render

One free Render service builds the React site and runs the API, which serves the site. Anyone with the link can file requests, act as any desk, and see the dashboard.

1. Push this repository to GitHub (a private repository is fine).
2. In Render: **New → Blueprint**, pick the repository. Render reads `render.yaml`.
3. When asked, fill in `FOUNDRY_ENDPOINT`, `FOUNDRY_API_KEY` and `FOUNDRY_DEPLOYMENT` from your Azure AI Foundry deployment. Without them the app still runs, with rules + ML only.
4. Open the `onrender.com` link. The free tier sleeps after 15 minutes idle, so the first visit takes about 30 seconds. Demo requests are cleared when the service restarts.

Locally, put the same three values in `backend/.env` (see `backend/.env.example`), then run `npm --prefix frontend run build` and `uvicorn app:app --port 8000` from `backend/`, and open http://localhost:8000.
