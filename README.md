# RMS Routing (Capstone prototype)

Students often file RMS requests under the wrong category. Staff then forward the request between departments, and a simple request can take 6+ days.
This prototype reads what the student wrote and routes the request to the desk that can resolve it, on LPU's real category list (539 routes).

## How it works

```
Student signs in and describes the problem
   └─► 0. Answer  a question that a circular answers gets the passage first; if it helps, no ticket is filed
   └─► 1. Topic   rules engine (route-card keywords) + ML classifier (TF-IDF + logistic regression)
                  + semantic matcher (sentence embeddings), blended
   └─► 2. Place   hostel / block / library / security sector, from the text or the student's profile
   └─► 3. Confidence
          ├─ 75%+    categories filled in, one click to file
          ├─ 45-75%  top 3 shown, student confirms   ┐ below 75%, the AI is asked too
          └─ < 45%   top 3, manual dropdowns, triage ┘ (when one is configured)
   └─► 4. Urgency  deadline and safety words set the priority and a respond-by time
Staff "Not my department" ──► next best desk that hasn't had it, or triage; every move is logged
No answer by the respond-by time ──► priority raised and flagged to the admin (at most twice)
Moved, then resolved by the new desk ──► a confirmed correction; the admin retrains the ML classifier on them
Student follows it in My requests, adds screenshots or PDFs, and reads the desk's reply there
```

- Most routes repeat one issue per building ("Mess" exists once per hostel), so the router picks the topic and the place separately, then joins them into the RMS route and its desk.
- Each topic's route card says what it handles, which look-alikes go elsewhere, 4 example requests and the keywords students type (`data/route_cards/`).
- The semantic matcher (Part 12) embeds the route cards' example requests with `bge-small-en-v1.5` (a small English sentence-embedding model run with ONNX Runtime, about 100 MB of memory) and scores each topic by how close the request is to its examples. It catches requests that share no keywords with the cards. It has 20% of the vote next to the ML classifier; set `SEMANTIC_MATCHER=off` to run without it.
- Instant answers (Part 17) come from circulars: Markdown files in `data/circulars/` plus the ones the admin adds on the **Circulars** page (pasted text or a PDF with text in it). Only text that reads like a question, and only a close match, gets an answer. The five files there now are **samples** with placeholders, marked as such in the form; replace them with real circulars.
- The engines never read the request dataset, so `data/dataset/` stays a held-out test set.
- Optional AI for requests the rules + ML blend is less than 75% sure of: the Azure AI Foundry model when `FOUNDRY_*` is set, otherwise Claude when `ANTHROPIC_API_KEY` is. Emails and long numbers are masked first, answers are limited to real topics, and calls are capped per hour. Off by default.

## Accounts (Part 19)

| Who | Signs in with | Can |
|---|---|---|
| Student | 8-digit registration number (or creates an account on the sign-in page) | File requests, follow them in **My requests**, read the desk's reply |
| Staff | Their desk code, e.g. `TRIAGE`, `D08` | Work their own desk's queue: resolve with a reply, "Not my department", see the dashboard and evaluation |
| Admin | `admin` | Everything above for any desk, manage circulars, retrain on corrections, clear the demo |

Demo accounts are created on start-up: students `12300001` (Boys Hostel-04), `12300002` (Girls Hostel-02) and `12300003` (day scholar), one staff account per desk, and `admin`. They all use the password in `DEMO_PASSWORD`, default `demo123`, which the sign-in page shows only while it is the default. Passwords are stored as salted PBKDF2 hashes. The form trial (`#/trial`) needs no account.

## Run it

Backend (terminal 1). API docs at http://localhost:8000/docs:

```bash
python -m venv .venv                      # once; then activate it (Windows: .venv\Scripts\activate)
cd backend
pip install -r requirements.txt
python semantic.py                        # once: downloads the embedding model (about 35 MB) and embeds the route cards
uvicorn app:app --port 8000
```

Frontend (terminal 2):

```bash
cd frontend
npm install
npm run dev
```

Open http://localhost:5173 and pick a demo account on the sign-in page. As a student, use the examples on **Log a request**, then **My requests**. Sign in as the desk it went to (or as `admin`) for the **Staff console**, **Dashboard** and **Evaluation**; `admin` also has **Circulars**. Ask a question such as "How do I download my fee receipt?" on **Log a request** to see an instant answer. Staff and the admin can download requests as CSV (no request text, no student ids). Tests: `cd backend` then `python -m pytest -q` (54 tests; the real-model test is skipped until `python semantic.py` has run).

The demo starts with 300 **mock** requests from the last six weeks, so the queues, **My requests** (for the three demo students) and the **Dashboard** have something to show. The admin can clear them or load them again at the bottom of the **Staff console**; set `MOCK_DEMO_DATA=off` to start empty.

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
python analysis/evaluate_engines.py    # Parts 11, 12: rules vs ML vs semantic vs the blends
```

### Mock data (until real registers and survey answers arrive)

`data/mock/` holds 2,000 MOCK requests, 220 mock survey answers and the demo history. None of it is real; its
README says how each file is made and which rates are assumptions. Rebuild and score it with:

```bash
python analysis/mock_dataset.py        # Part 4 stand-in: data/mock/requests_mock.csv
python analysis/mock_survey.py         # Part 2 stand-in: data/mock/survey_mock.csv
python analysis/survey_stats.py data/mock/survey_mock.csv --out analysis/output/mock_survey_stats.json
python analysis/evaluate_mock.py       # every engine on the mock test split, days-saved estimate (about 12 min)
python analysis/mock_demo_seed.py      # the demo's 300 requests: data/mock/demo_seed.json
```

Build the survey form by pasting `survey/create_form.gs` into a new project at https://script.google.com and running `createRmsSurvey`. Capture the RMS categories by pasting `capture/rms_taxonomy.js` into the browser console on the RMS Log Request form, once per Category Type.

## Files

| Path | What it is |
|---|---|
| `ROADMAP.md` | The 20-part plan and the status of each part |
| `backend/routing.py` | Part 8: rules engine v0 (topic scoring, place reading, confidence) |
| `backend/ml_router.py` | Part 11: ML classifier v1; Part 15: warm-started retrain on confirmed staff corrections |
| `backend/engines.py` | How the rules engine, the ML classifier and the semantic matcher are blended |
| `backend/semantic.py` | Part 12: semantic matcher v2 (bge-small-en-v1.5 on ONNX Runtime); `python semantic.py` downloads the model and caches the card vectors |
| `backend/answers.py` | Part 17: instant answers: reads the circulars, splits them into passages, finds the passage that answers a question |
| `backend/foundry_fallback.py` | Part 13: Azure AI Foundry model for requests below 75% confidence |
| `backend/claude_fallback.py` | Part 13: Claude as the AI instead, when no Foundry model is set |
| `backend/urgency.py` | Part 14: deadlines, safety words, priority and respond-by time |
| `backend/auth.py` | Part 19: password hashing, sessions, demo accounts |
| `backend/evaluation.py` | Part 18: replay of the held-out test sets through the live engines; form trial scenarios and summary |
| `backend/app.py` | FastAPI routes: routing, sign-in, filing, desk queues, "Not my department", escalation, stats, learning, evaluation, trial, instant answers, circulars, attachments, CSV export |
| `backend/store.py` | SQLite storage: requests and their event log, accounts, sessions, trial results, circulars added in the app, answer feedback, attachments (`backend/rms_demo.db`, git-ignored) |
| `backend/tests/` | API tests (`conftest.py` signs the test client in) |
| `frontend/src/Login.jsx` | Part 19: sign-in, student sign-up, one-click demo accounts |
| `frontend/src/Portal.jsx` | Part 9: describe-first student form; Part 17: instant answer before filing; attachments |
| `frontend/src/Attachments.jsx` | Screenshots and PDFs on a request (PNG, JPG or PDF, 2 MB each, 5 per request) |
| `frontend/src/Circulars.jsx` | Part 17: the admin's list of circulars; add by pasting text or uploading a PDF |
| `frontend/src/MyRequests.jsx` | Part 19: a student's own requests, where each one is and the desk's reply |
| `frontend/src/Console.jsx` | Part 10: staff console (staff: own desk; admin: any desk) |
| `frontend/src/Dashboard.jsx` | Part 16: dashboard, escalated requests; Part 15: retrain on corrections, accuracy before and after |
| `frontend/src/Evaluation.jsx` | Part 18: accuracy by engine and confidence, trial results |
| `frontend/src/Trial.jsx` | Part 18: old form vs new form trial for students |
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
| `analysis/evaluate_engines.py` | Parts 11, 12: rules vs ML vs semantic vs the blends, written to `analysis/output/engine_eval.json` |
| `data/circulars/` | Part 17: circulars that instant answers come from (`README.md` there gives the format); the current eight are mock samples |
| `data/mock/` | MOCK stand-ins for Parts 2 and 4: 2,000 requests, the phrasebook they are written from, 220 survey answers, the demo history |
| `analysis/mock_*.py`, `analysis/evaluate_mock.py` | Build and score the mock data; outputs in `analysis/output/mock_*.json` |
| `reports/pages/` | Source of the published Part 5, 6 and 7 pages (git-ignored, kept outside the repository) |

## Next steps

See [ROADMAP.md](ROADMAP.md) for the 20-part plan and where each part stands.

## Live demo on Render

One free Render service builds the React site and runs the API, which serves the site. Visitors sign in with the demo accounts. Set `DEMO_PASSWORD` in the service's Environment settings so strangers with the link cannot sign in as staff or admin.

1. Push this repository to GitHub (a private repository is fine).
2. In Render: **New → Blueprint**, pick the repository. Render reads `render.yaml`; its build step also downloads the embedding model. If that download fails, the build still passes and the app runs without the semantic matcher.
3. When asked, fill in `FOUNDRY_ENDPOINT`, `FOUNDRY_API_KEY` and `FOUNDRY_DEPLOYMENT` from your Azure AI Foundry deployment. Without them the app still runs, with rules + ML only.
4. Optional but recommended: under **Environment**, add `DEMO_PASSWORD` with a password of your own and share it with the team.
5. Open the `onrender.com` link. The free tier sleeps after 15 minutes idle, so the first visit takes about 30 seconds. Demo requests, attachments, circulars added in the app, accounts made on the sign-up page, trial results and a retrained model are cleared when the service restarts; the demo accounts, the circulars in `data/circulars/` and the 300 mock requests come back on start-up. The whole app uses about 270 MB of the free tier's 512 MB.

Locally, put the same three values in `backend/.env` (see `backend/.env.example`), then run `npm --prefix frontend run build` and `uvicorn app:app --port 8000` from `backend/`, and open http://localhost:8000.
