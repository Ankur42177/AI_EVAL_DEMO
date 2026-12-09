# INTERVIEW_NOTES.md

STAR stories use **only real numbers from EXPERIMENTS.md**. Never invent a metric. If a number
is not measured yet, the story waits.

---

## 2-minute pitch (draft, to be finished in Phase 8)
> I built a question-answering agent over CISA's Known Exploited Vulnerabilities catalog. I
> chose the domain because every answer is checkable: CVE IDs, dates and counts. LLMs are known
> to invent CVE IDs, so hallucination is easy to provoke and measure. The app is small; the
> rigour is in the evaluation: frozen ground truth, code-computed expected answers, separate
> graders, a calibrated LLM judge, and one-variable experiments. _[results go here after
> Phase 5]_

## Phase 0 talking points

**Q: How do you make agent evals reproducible?**
Freeze the data. I committed a versioned KEV snapshot with its catalogVersion and a sha256 hash.
The loader refuses a file whose hash changed, and evals never touch the network. A score change
can then only come from the variable I changed.

**Q: Where do your expected answers come from?**
From code over the snapshot, not from hand labels. The agent's tools and the grader call the
same query functions, so they agree by construction. I also differential-tested the oracle
against an independent pure-Python implementation over the raw JSON, across 17 filter
combinations, because a bug in the oracle would silently corrupt every grade.

**Q: What is a grader bug, and how do you prevent one?**
A grader bug is when the grader marks a correct answer wrong, for example because "added in
2024" meant inclusive bounds for the tool but exclusive bounds for the grader. Prevention:
write the semantics down, test the boundaries explicitly, and use one implementation for tool
and grader.

**Q: How do you limit what an agent's tools can do?**
Least privilege in the infrastructure, not the prompt. The DB connection is opened read-only,
and a test asserts that writes fail. Prompt injection can change what the model *wants*; it
cannot change what the connection *allows*.

## STAR stories
_(filled from EXPERIMENTS.md as experiments run)_

1. Situation / Task / Action / Result: _pending Phase 1–5 numbers_

## Prepared answers (Phase 8)
- How do you know your agent isn't hallucinating?
- LangChain vs LangGraph: when to use each?
- How do you evaluate an agent with no ground truth?
- pass@k vs pass^k?
- How do you defend against prompt injection through tool outputs?
- What changes to take this to 1M users?
