# RMS Smart Routing: 20-part roadmap

Draft v1, 30 Oct 2026. The open questions at the bottom can change parts 4, 13, 17 and the schedule.

## The problem

Today's RMS form makes a student pick Master Category → Category → Sub Category before describing the problem. There are 20+ master categories, and "Academics Concerns" alone has 18+ sub-categories. About 40% of requests land at the wrong desk, get forwarded, and wait another 3–4 days (team estimate; Part 2 measures it). A request about a placement drive tomorrow is useless after 9 days.

## How we fix it

1. **Route right the first time.** The student describes the problem first. The system fills in Master / Category / Sub Category with a confidence score and a one-line reason. When it is unsure, it shows the top 3 options in plain words.
2. **Fix a misroute in minutes, not days.** Staff press "Not my department"; the system suggests the right desk and moves the request at once. Every correction is logged and trains the model.
3. **Urgent first.** Deadlines ("placement drive tomorrow", exam dates) set the priority and a due-by time. Requests nobody picks up get escalated.
4. **Stretch: no ticket needed.** Information questions are answered from circulars before a ticket is filed.

## What we already have

- **Part 1 register (Week 1):** `RMS_Requests_Data_prashant.xlsx`, with 32 real requests (Sep 2023 to Jul 2026), 39 staff remarks and keyword rules R01–R16.
- **Prototype in this folder:** since Parts 8–10 (25 Nov 2026), a FastAPI + React app on the real category list: rules engine v0, describe-first student portal and staff console.

What the register already shows:

- The 4 requests that were forwarded inside RMS took 5.3 days on average to close, twice the 2.6 days of the non-maintenance requests the first desk solved.
- 6 of the 14 non-maintenance requests (43%) were not solved by the first desk: 4 forwarded, 2 closed with "will inform the supervisor" or "go and meet a coordinator". This matches the 40% estimate, but it is one student's data.
- Misfiled examples: a section change filed as "Elective Polling" (4 responses, then rejected); a drainage problem filed under the hostel's "Any other issue"; "fee already paid but still shown as pending" filed under "Fee Schedule and Guidelines".
- 13 of 32 descriptions are 3 words or fewer ("slow", "Work"). The router has to read the Subject too, and the form should ask for more detail.
- The rules match 30 of 32 sub-categories, but they were written from those same 32 rows. That is a fit check, not accuracy.
- 18 of the 32 are maintenance requests, which are the easy kind to route. The hard cases (academics, exams, placements, fees) need more data.

## The 20 parts

| # | Part | What we show the faculty | Needs from the team | Status |
|---|---|---|---|---|
| **A** | **Prove the problem** | | | |
| 1 | RMS request register | Workbook: 32 requests, 39 remarks, rules R01–R16 | | Done (Week 1) |
| 2 | Problem evidence | One-page problem statement: forward rate and days lost, from the register plus a student survey | Build the form from `survey/create_form.gs`, share it, export the answers to `data/raw/` | In progress: [problem statement](https://claude.ai/artifact/F47jVUA7xo8nhJ775qGAer) and survey ready; waiting for answers. **Pipeline run on 220 MOCK answers** (`analysis/mock_survey.py`, `analysis/output/mock_survey_stats.json`): the script works end to end; its numbers echo the mock dataset's assumptions and are not evidence |
| 3 | Full category map | Every Category Type → Master → Category → Sub Category, as a file and a tree diagram | | Done: [category map](https://claude.ai/artifact/57ysNWUPVuDwvsfVKYkiAv), `data/taxonomy/` (537 sub-categories, captured 30 Oct 2026) |
| 4 | Labelled dataset | 300+ anonymised requests, each labelled "student picked" vs "desk that resolved it", with a data card | Volunteers fill `data/contribute/rms_history_template.xlsx` with their own requests; the team labels the rows in `data/dataset/review.csv` | In progress: 32 of 300 real requests (Week 1 register), all labelled; builder, template, guide and data card ready. **Stand-in: 2,000 MOCK requests** (`data/mock/`, `analysis/mock_dataset.py`), Dec 2025 to Nov 2026, written from the topic names only (not the route cards), split by wording 1,215 train / 265 dev / 520 test. Misroute rate (41% of academic and admin requests) and forward cost are assumptions built into the generator |
| **B** | **Design** | | | |
| 5 | Confusion map | Heatmap of which categories get mixed up, and the extra days each forward costs | | Done: [confusion map](https://claude.ai/artifact/HZfNh29DBK4MuNitH4wXfx), `analysis/confusion_map.py`. A forward adds 3.4 days (n=4, one register) |
| 6 | Route cards | For every sub-category: what it handles, what it does not, 3–5 example requests | Optional: a staff member checks `data/route_cards/staff_check_sample.csv` | Done: [route cards](https://claude.ai/artifact/7K1moKgj668W8DVxTF9mEv), 305 cards (one per topic; hostel, library and security topics share one card across buildings), 1,220 examples; 68 meanings guessed from the name alone |
| 7 | Solution design | Architecture diagram, confidence rules, success metrics, wireframes of the student and staff screens | | Done: [solution design](https://claude.ai/artifact/8r4zHPFR5a2hjDB2WVzSZx) |
| **C** | **First working version** | | | |
| 8 | Backend + rules engine (v0) | Working API with a docs page, on the real taxonomy; first accuracy number on a held-out test set | | Done: API at `/docs` on all 539 routes, 7 API tests. Held-out accuracy: synthetic test half 83% top-1 / 94% top-3; real requests 65% / 68% (n=31: maintenance 17 of 18, academic and admin 3 of 13). At 75%+ confidence it was right 95% (synthetic) and 13 of 13 (real) |
| 9 | Student portal | Describe-first RMS form: categories auto-filled with confidence and a reason; top 3 when unsure | | Done: categories fill in as the student types; asks for the building when needed; manual dropdowns and triage as fallbacks |
| 10 | Staff console | Department queue with one-click "Not my department" that moves the request to the suggested desk | | Done: shows the next desk before the click, never returns a request to a desk that had it, logs every move |
| **D** | **Smarter routing** | | | |
| 11 | ML classifier (v1) | TF-IDF + logistic regression; accuracy vs rules vs students' own picks | | Done: `backend/ml_router.py`, trained on route cards only. Test half 89% top-1 / 96% top-3 (rules 83% / 94%); real requests 81% (rules 65%). Combined with rules for confidence: at 75%+ it was right 34 of 34 (`analysis/evaluate_engines.py`) |
| 12 | Semantic matcher (v2) | Sentence-embedding matcher for new phrasing and Hinglish; three-engine comparison | | Done: `backend/semantic.py`, bge-small-en-v1.5 on ONNX Runtime (about 100 MB of memory), matched against the route cards' examples, 20% of the vote next to ML. Alone: test half 86% top-1 / 97% top-3, real 71% / 81%. In the blend: test top-1 stays 89%, top-3 rises from 96% to 99%; tuning half 89% to 92%; real requests unchanged (81% / 84%). It does not help Hinglish (alone 7 of 11 on the test half, ML 10 of 11; a multilingual model did worse), so ML keeps most of the vote. At 75%+ confidence the blend was right 28 of 28 (test) and 7 of 7 (real), but files fewer requests on its own (28 instead of 34) |
| 13 | Claude fallback (v3) | Claude only for low-confidence requests, with personal details masked; cascade accuracy and cost | API key, if Claude is used | Done: Azure AI Foundry model (`backend/foundry_fallback.py`) for requests below 75% confidence, called once typing pauses, masked, limited to real topics, capped per hour. Live on Render with gpt-6-luna (about 3.5 s per call); on 3 unclear test requests it picked the right topic each time |
| 14 | Urgency and deadlines | Deadline and priority detection, due-by time, escalation timer; "placement drive tomorrow" demo | | Done: `backend/urgency.py` reads deadlines and safety words; priority, due date and a respond-by timer; queues sorted by urgency, overdue flagged. A request still open at its respond-by time is escalated: priority up one step, a new respond-by time, listed for the admin (at most twice) |
| 15 | Learning loop | Staff corrections retrain the model; accuracy before vs after | | Done: staff moves are sent to the AI as worked examples. A move that the new desk then resolves is a confirmed correction; the admin retrains the ML classifier on them from the Dashboard (warm start, under a minute) and sees top-1 before vs after on the corrected requests and on the 100 held-out test requests. The new model is kept only if the test accuracy drops by no more than 2 points. Unconfirmed moves are not learned from: in a demo, one "Not my department" guess sent a Wi-Fi complaint to Online Classes, and learning it cost 2 points on the test set **Upgrade (9 Dec 2026):** corrections are kept in the lasting database and reach the AI on every request; staff's sent replies teach the reply drafts. Automatic retraining is built (`AUTO_LEARN=on`) but switched off for now to stay inside Render's 512 MB; retraining waits until it is needed |
| **E** | **Prove it and ship** | | | |
| 16 | Analytics dashboard | Misroute rate, forwards and days to close by department | | Done: Dashboard view: auto-routed share, forwards, overdue, priority, engine used, time to resolve, per-desk table |
| 17 | Instant answers (stretch) | Information questions answered from circulars before a ticket is filed | Circulars and notices as PDF or text | Done on the code side: `backend/answers.py`. When the student's text reads like a question and a circular passage matches closely, the form shows the passage first; "That answered it" files no ticket and is counted on the Dashboard. The admin adds circulars on the Circulars page (pasted text or a PDF with text). The eight circulars in `data/circulars/` are MOCK (placeholders filled with invented details, three added: Wi-Fi and UMS password, certificates, placement registration), labelled "Sample, not an official circular" in the app. Still to do: real circulars |
| 18 | Evaluation | Replay of the test set, plus 10–15 students trying the old vs new form; estimated days saved | 10–15 students for a 15-minute test: give each a code (P01, P02, …) and the `#/trial` link | Tools done, trial not yet run. **On MOCK data** (`analysis/evaluate_mock.py`, shown on the Evaluation page under "Mock dataset"): the blend's first choice is right for 82% of the 520 mock test requests (rules 72%, ML 83%, semantic 77%; top 3: 92%), and 75%+ confident ones were right 54 of 54. Days saved: the old form put 24% of those requests at the wrong desk, the new form 6-12%, about 58-84 days saved per 100 requests at the mock 4.7 days per misroute: the method, not a result. Retraining the ML classifier on the mock train split lifted the mock test (82% to 83%) but lowered the separate test set (89% to 88%) and the real requests (81% to 77%), so the app keeps the route-card model. Demo opens with 300 mock requests from the last six weeks (`data/mock/demo_seed.json`) |
| 19 | Hardening and deployment | Personal-data masking, student and staff logins, tests, a hosted demo link | Render free tier (`render.yaml`); set `DEMO_PASSWORD` there | Done on the code side (live at https://rms-routing.onrender.com): sign-in for students (registration number, or sign-up), staff (desk code, own queue only) and admin; salted PBKDF2 passwords, session tokens; students track their requests and read the desk's reply; unanswered requests escalate. Students attach screenshots or PDFs (PNG, JPG, PDF, checked by content, 2 MB each); staff and the admin download requests as CSV without request text or student ids. 50 API tests. Still to do: set `DEMO_PASSWORD` on Render and redeploy **Upgrade (9 Dec 2026):** one shared demo password for every account; staff sign in by desk code, staff ID or name (one login covers all of a person's desks); names shown instead of desk codes (`backend/people.py`, from a git-ignored staff file); admin **Users** page; students get **Messages** when a request is sent, forwarded or resolved; the agent writes the student's subject and description and drafts each staff reply (`backend/drafting.py`). Data now lasts: `DATABASE_URL` switches storage to PostgreSQL (`backend/db.py`); 73 tests pass on SQLite and PostgreSQL. Still to do: create the database (Neon free tier), set `DATABASE_URL`, the staff Secret File and `DEMO_PASSWORD` on Render |
| 20 | Final report and demo | Report, poster, 2-minute demo video, presentation | Presenting | To do |

## How we measure success

- **Misroute rate:** share of requests whose first desk is not the desk that resolved them. Baseline comes from Parts 2 and 4.
- **Days to close**, split into forwarded and not forwarded.
- **Router accuracy:** top-1 and top-3 sub-category on a held-out test set, compared with the students' own picks. Never measured on the rows the rules or models were built from.
- **Auto-route share:** how many requests are routed at 75%+ confidence, and how often those turn out wrong.

## Open questions

1. **Schedule and team:** how often is progress shown to the faculty, when is the final evaluation, and who is on the team?
2. **More data:** can the team collect classmates' RMS histories in the Week 1 format (target 300+), or can the faculty get an anonymised export from the university?
3. **Paid AI:** may the router call the Claude API for unclear requests (needs an API key, costs per request, and the text leaves the server after masking), or must everything run locally for free?
4. **The 40% / 9-day figure:** where does it come from? The problem statement needs a source, or Part 2 measures it.
