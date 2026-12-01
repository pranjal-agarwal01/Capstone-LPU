# Share your RMS history

Part 4 of our capstone builds a labelled set of real RMS requests, so the new router can be trained and tested on what students actually write. We are aiming for 300+ requests from many students. Each one tells us where a request was filed and where it was finally answered.

Sharing is optional. Share only requests you raised yourself.

## What to send

1. Open `rms_history_template.xlsx`.
2. In UMS, go to **RMS → RMS History** and copy your closed requests into the **RMS Data** sheet, one row per request. The "How to fill" sheet explains each column.
3. If you can, add each request's remarks to **Response Timeline**, one row per remark. That is what shows whether a request was forwarded.
4. Before sending, delete anything in the text you would rather not share, such as phone numbers. Leave a category blank if you don't remember it.
5. Name the file something that is not your name or registration number, for example `history_07.xlsx`, and send it to the team.

## What happens to your file

- The team keeps it in a private folder that is never uploaded or shared (`data/raw/`).
- Before any analysis, `analysis/build_dataset.py` replaces request ids and staff ids with codes and replaces you with a code (S01, S02, ...). It also masks phone numbers, email addresses, room numbers and names.
- Only that anonymised table appears in our report.
- The team deletes your original file when the project ends.
- You can ask us to remove your requests at any time. We delete your file and rebuild the dataset without it.

## For the team

1. Put each file you receive in `data/raw/`.
2. Run `python analysis/build_dataset.py`.
3. Open `data/dataset/review.csv`. For each row, choose the route the request belongs to: the `suggestions` column lists candidates, and every route id is in `data/taxonomy/rms_taxonomy.csv`.
4. Add `rid,label_route_id,note` rows to `data/dataset/labels_manual.csv`, then run the builder again.
5. Check `data/dataset/DATA_CARD.md` for the new counts.
