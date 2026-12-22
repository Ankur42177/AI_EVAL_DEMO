# PROJ-FINISH notes (2026-12-22)

## 1. search_kev / count_kev CVE-ID guard
- Before (5 runs, qwen3:1.7b, real agent, "When was CVE-2021-44228 added to KEV?"): 2/5 correct.
  All 3 failures called `search_kev(keyword="CVE-2021-44228")`, matched CVE-2021-45046
  (added 2023-05-01) and reported 2023-05-01 or "May 1, 2023".
- Attempt 1, hint only (`USE_GET_CVE` + docstring "never pass a CVE ID"): 0/5. The model chose
  `search_kev` every time, ignored the hint and invented "on or after January 1, ...".
- Kept: the tool returns the exact get_cve result (`EXACT_CVE_LOOKUP`); the priming docstring
  lines were reduced to "For one specific CVE ID, call get_cve instead.": 10/10 correct.
- Trap checks after the change (1 run each): fake CVE -> not in KEV; CVE-2024-3094 -> not in
  KEV; CVE-2024-3400 -> 2024-04-12 (correct); Microsoft 2024 -> 36; Ivanti list -> listed.
- `tools_bad.py` is unchanged (the experiment's bad arm).

## 2. Grader false negative (demo t27)
"The CVSS base score for CVE-2023-4863 is not provided in the CISA KEV catalog." was classified
as an answer. Added: "not (provided|stored|recorded|tracked|reported|given|specified|captured)
(in|by)" and the verbs have|hold|carry|report|cover|specify after "does not". Tests cover four
abstention phrasings and three real answers that must stay answers.

## 3. CI gate
`--min-pass-rate`, `--min-category-pass` (0-1) -> exit 1 with the failing categories.
Fake agent, regression suite, k=1: 68.2% (15/22), deterministic across runs; lowest category
out_of_scope 50% (1/2), filter_aggregate 57.1%. CI bars: 0.65 overall, 0.5 per category.
Also fixed: `--out-dir` outside the project crashed on `Path.relative_to`.

## 4. Live local test
`LOCAL_TEST_MODEL` defaults to `ollama:qwen3:1.7b`; `uv run pytest -m local`: 1 passed in 1.45 s.

## 5. Docker
Docker Desktop 28.4 client is installed, but the daemon was not running ("Cannot connect to the
Docker daemon"). Not started on purpose (it costs several GB of RAM; the user asked to keep the
Mac light). `docker compose config` is valid (services: agent, gateway). Images NOT built.
To verify later: open Docker Desktop, then `docker compose build && docker compose up -d`,
check `curl localhost:8080/actuator/health` and `curl localhost:8000/health`, then `docker compose down`.
