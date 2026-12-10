# Failure triage: agent bug, task bug or grader bug?

Every failing transcript in runs/evals/<run>/failures/ gets exactly one label. Do this
BEFORE changing any code: fixing the agent for what is really a grader bug teaches it to game
the grader.

| Label | Ask | Typical evidence | Fix goes in |
|---|---|---|---|
| **Agent bug** | Would a careful human analyst with the same tools have answered correctly? | Skipped a tool, invented a date, accepted a false premise, guessed instead of asking | system prompt, tool docstrings, graph (verify node) |
| **Task bug** | Is the question ambiguous, or the expected value wrong for this snapshot? | Two readings of the question; expected value computed with the wrong filter semantics | evals/tasks.py (and say why in the commit) |
| **Grader bug** | Is the answer actually fine? | Correct answer in a format the grader can't parse ("thirty-six", "12/04/2024"); "Known" matched inside "Unknown" | graders.py / claims.py, plus a regression test for the grader |

## Log (one line per failure)

| run | task | trial | label | one-line reason | fixed in |
|---|---|---|---|---|---|
|  |  |  |  |  |  |

Rules of thumb
- If the same task fails in every trial with the same wrong value, suspect the task or the grader first.
- If it fails in SOME trials only, it is almost always the agent (variance): look at pass^k.
- A grader fix must come with a test that would have caught it (tests/test_graders.py).
