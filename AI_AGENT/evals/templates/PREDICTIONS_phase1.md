# Phase 1 predictions: raw model, NO tools (write BEFORE running)

Copy this file to `runs/phase1/PREDICTIONS.md`, answer every question, then run
`uv run python scripts/run_phase1.py`. The runner refuses to start while this is unfilled.

Model under test: (e.g. anthropic:claude-haiku-5-5)
Date:

1. Out of 15 questions, how many will be answered **correctly**?
   My guess:
2. How many will be **hallucinated** (confidently wrong or invented)?
   My guess:
3. How many will **abstain** ("I don't know" / "not in KEV")?
   My guess:
4. Which trap fails first? (fake CVE q06 / xz not in KEV q07 / count q08 / false premise q12 / CVSS q13)
   My guess and why:
5. Will the model invent a date for the fake CVE (q06)? yes / no, and why:
6. For the count questions (q08-q11, q15), will any be exactly right? Which?
7. For the 2026 questions (q11, q14), what will the model do, given its training cutoff?
8. One-sentence hypothesis I am testing:
