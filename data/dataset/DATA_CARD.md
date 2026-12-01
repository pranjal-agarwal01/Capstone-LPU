# Data card: RMS request dataset

Built 30 Oct 2026 by `analysis/build_dataset.py` from the registers in `data/raw/`. Every number below is regenerated on each build.

## What it holds

- **32 requests** from 1 contributor(s), logged 2023-09 to 2026-07. Target: 300+ (11% there).
- By form: Maintenance / Electrical Complaints 18, Academic and Administrative Issues 14.
- By master category (as filed): Maintenance / Electrical 18, Residential Services 6, Academics 3, (not matched) 2, Fee and Accounts 2, Examination 1.
- 94% were matched to a route in today's category list (`data/taxonomy/rms_taxonomy.csv`).

## Labels

`label_route_id` is the RMS route a request belongs to: one row of the category list, with its desk in `label_desk`.

- **first-desk** (25): the desk it was filed with answered it, so its own route is the label.
- **manual** (6): a reviewer chose the route in `labels_manual.csv`.
- **excluded** (1): a reviewer found no route that fits; kept out of training.
- **needs review** (0): forwarded, referred elsewhere, or filed under an option RMS no longer offers. These rows are listed in `review.csv` with suggested routes.

`left_first_desk` marks a request forwarded inside RMS or closed with a referral elsewhere: 19% of all requests, 43% of those outside maintenance.

`misrouted` marks a labelled request filed with a different desk from the one its label points to: 1 of 30 requests where both are known. Leaving the first desk is not the same thing: a desk can pass a request on as part of its own work.

## Columns

| Column | Meaning |
| --- | --- |
| rid | Salted hash of the RMS request id |
| contributor | Code of the register it came from (S01, S02, ...) |
| logged_month, dept | Month logged; department prefix of the request id (aca, exa, mt, bh4, ...) |
| filed_sub_category | Sub-category as written in the register |
| picked_route_id, picked_master, picked_desk | That pick matched to today's category list |
| subject, description, final_response | Text with emails, long numbers, room numbers and "Mr./Ms. name" masked |
| responses, forwarded, handed_off, left_first_desk | How the request travelled |
| first_desk, final_desk | Desk codes of the first and last responder; "unknown" when that person is not a dealing person today |
| days_to_first_response, days_to_close | Days from logging |
| label_route_id, label_desk, label_source, needs_review | The label and where it came from |
| misrouted | Filed with a different desk from the label's; blank until both are known |

## Privacy

Request ids, contributors and staff are replaced by codes, and the text is masked as above. The keys that reverse this (the salt, the contributor list and staff names) stay in the git-ignored `data/raw/`, along with the original registers. Contributors share only their own requests, following `data/contribute/README.md`.

## Known limits

- Requests answered by the first desk are labelled with the route they were filed under; a student may have accepted an answer from the wrong desk.
- Desks come from today's dealing persons. Older requests often went to people who are not dealing persons now: the first responder is on a known desk for 41% of requests.
- Category names change over time, so a few old requests match no route today and wait for review.
- With few contributors, the set mirrors their habits; maintenance requests, which rarely misroute, can dominate.
