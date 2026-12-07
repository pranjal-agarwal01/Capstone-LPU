# Circulars for instant answers (Part 17)

The student form answers information questions from the circulars in this folder before a ticket is
filed. Each `.md` file is one circular:

```
title: Fee payments and receipts
source: Accounts office notice, ref. ...
date: 2026-08-01
sample: false

## A heading the passage is filed under

The text students should see.
```

- `sample: true` marks text written to demonstrate the feature. The app labels it "Sample, not an
  official circular". The five `sample-*.md` files here are samples: their bracketed parts
  (`[date on the fee notice]`) are placeholders, not facts. Replace them with real circulars.
- Real circulars can also be added in the app (Admin → Circulars) as pasted text or a PDF. Those are
  stored in the demo database, so on the hosted demo they are lost when the service restarts. Put the
  ones you want to keep here as `.md` files.
- Every `## heading` starts a passage; long sections are split into passages of a few sentences.
- This README is not read as a circular.
