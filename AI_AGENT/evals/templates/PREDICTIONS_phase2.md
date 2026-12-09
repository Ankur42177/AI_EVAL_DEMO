# Phase 2 predictions: create_agent WITH tools (write BEFORE running)

Copy this file to `runs/phase2/PREDICTIONS.md`, answer every question, then run
`uv run python scripts/run_phase2.py --show 3`.

Model under test:
Phase 1 result I am comparing against (from EXPERIMENTS.md): correct __ / hallucinated __ / abstained __

1. Out of 15, how many correct now?  My guess:
2. How many hallucinated now?  My guess:
3. Which question will STILL fail even with tools, and why?
   (hint: think about questions where the tool output is right but the model can misread or
   over-interpret it, or questions with a false premise)
4. Will the model ever answer WITHOUT calling a tool? On which question?
5. Average number of tool calls per question:  My guess:
6. Cost per question vs Phase 1 (higher/lower, by roughly how much?) and why:
7. Bad tools (`--bad-tools`) vs good tools: which questions will break first?
8. One-sentence hypothesis I am testing:
