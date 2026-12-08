# Mock data (stand-in for real registers)

**Everything in this folder is MOCK.** No row is a real RMS request, a real student or a real survey answer.
It exists because real registers (Part 4) and survey answers (Part 2) are not available yet, so that the whole
pipeline (dataset, survey, confusion analysis, training, evaluation, dashboard, demo) runs end to end at a
realistic volume. Numbers computed from it may be shown as "on mock data" and never as findings about LPU's RMS.
`data/dataset/` stays the real, held-out set and is not mixed with this folder.

| File | What it is | Made by |
|---|---|---|
| `phrasebook/part_1..4.json` | 8 student wordings for each of the 305 topics (2 formal, 2 informal, 1 short, 2 Hinglish, 1 urgent), with slots like `{hostel}`, `{block}`, `{date}` | Four writers working from the topic names in `data/taxonomy/rms_topics.csv` only. They did not read the route cards the classifier is trained on, the synthetic test set or the real dataset |
| `requests_mock.csv` | 2,000 requests, Dec 2025 to Nov 2026, in the same columns as `data/dataset/requests.csv` plus mock-only columns | `python analysis/mock_dataset.py` (seeded, so it rebuilds identically) |
| `survey_mock.csv` | 220 answers to the Part 2 form (`survey/create_form.gs`), in the export's column format | `python analysis/mock_survey.py` |
| `demo_seed.json` | 300 requests filed through the new form over the last six weeks, loaded into an empty demo database | `python analysis/mock_demo_seed.py` |

## How `requests_mock.csv` is made

- **Topic mix:** maintenance about 45%; the rest spread unevenly over the academic and admin masters
  (`MASTER_WEIGHT` in the script).
- **Text:** one of the topic's 8 phrases, slots filled, with some noise (lowercase, a typo, "please help").
- **What the student picked (ASSUMPTION):** wrong topic 8% of the time for maintenance, 36-60% elsewhere
  (`WRONG_PICK`). A wrong pick is a topic the route card lists as easily confused, a sibling in the same master,
  or a general "other" option. A wrong topic often still lands at the right desk, so the misroute rate comes
  out at about 41% of academic and admin requests and 0.5% of maintenance: the team's 40% estimate, built in.
- **What happened (ASSUMPTION):** at the wrong desk, 80% are forwarded (once, or twice for a quarter of them)
  and 20% closed with "contact someone else". Days to close: about 1.5 (maintenance) or 2.6 days, plus about
  3.4 days per forward (Part 5's figure from the Week 1 register, n=4).
- **Splits, by phrase:** each topic's 8 phrases are dealt 5 train, 1 dev, 2 test, so no wording in the test split
  was seen in training. About 1,215 train, 265 dev and 520 test rows.

Mock-only columns: `split`, `style`, `phrase_id`, `topic_id` (the label topic), `picked_topic_id`, `place`,
`student_hostel`, `logged_on`, `forwards`, `referred_elsewhere`, `days_to_useful_answer`, `has_deadline`,
`deadline_days`, `deadline_missed`.

## Outputs

- `analysis/output/mock_dataset_stats.json`: misroute and forwarding rates, days, deadlines.
- `analysis/output/mock_survey_stats.json`: `python analysis/survey_stats.py data/mock/survey_mock.csv --out analysis/output/mock_survey_stats.json`
- `analysis/output/mock_eval.json`: every engine on the mock test split, the separate synthetic test set and
  the real requests, with and without the mock train split in the ML classifier, and the days-saved estimate
  (`python analysis/evaluate_mock.py`). The Evaluation page shows it under "Mock dataset".

## Rebuild everything

```
python analysis/mock_dataset.py
python analysis/mock_survey.py
python analysis/survey_stats.py data/mock/survey_mock.csv --out analysis/output/mock_survey_stats.json
python analysis/evaluate_mock.py
python analysis/mock_demo_seed.py
```

## When real data arrives

Put real registers through `analysis/build_dataset.py` and real survey answers through `analysis/survey_stats.py`
as before. Report those numbers; keep the mock ones only as a check that the pipeline works. To start the demo
without the mock history, set `MOCK_DEMO_DATA=off`.
