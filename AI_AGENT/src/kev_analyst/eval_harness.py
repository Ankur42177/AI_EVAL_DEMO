"""Phase 4 harness: run any "agent under test" over the task suite, grade it, report.

Every agent is wrapped to ONE tiny interface, so the harness never cares how it is built:

    run(question: str, thread_id: str) -> {"final_text": str, "structured": dict | None,
                                           "messages": [the whole thread so far]}

Adapters: V1Adapter (create_agent, Phase 2), GraphAdapter (StateGraph, Phase 3) and FakeAgent
(scripted, offline, free: the harness demo and its own test). A multi-turn task calls run()
once per turn with the same thread_id.
"""

from __future__ import annotations

import hashlib
import json
import random
import re
import uuid
from collections import defaultdict
from collections.abc import Sequence
from typing import Any, Protocol

from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage
from langchain_core.runnables import RunnableLambda

from kev_analyst import graders, metrics
from kev_analyst.claims import extract_cve_ids

GRADER_NAMES = ("exact", "groundedness", "abstention", "trajectory", "judge", "injection")


class AgentUnderTest(Protocol):
    name: str

    def run(self, question: str, thread_id: str) -> dict: ...


def final_text_of(messages: Sequence[BaseMessage]) -> str:
    for m in reversed(messages):
        if isinstance(m, AIMessage) and not m.tool_calls:
            return m.text
    return ""


# --------------------------------------------------------------------------- adapters
class V1Adapter:
    """Phase 2 create_agent. It has no checkpointer, so the adapter keeps each thread's
    history itself and re-sends it every turn (that IS conversation memory, done by hand)."""

    name = "v1"

    def __init__(self, agent, recursion_limit: int | None = None):
        from kev_analyst.agent_v1 import DEFAULT_RECURSION_LIMIT

        self.agent = agent
        self.recursion_limit = recursion_limit or DEFAULT_RECURSION_LIMIT
        self.threads: dict[str, list[BaseMessage]] = {}

    def run(self, question: str, thread_id: str) -> dict:
        history = self.threads.get(thread_id, []) + [HumanMessage(question)]
        result = self.agent.invoke({"messages": history}, config={"recursion_limit": self.recursion_limit})
        self.threads[thread_id] = result["messages"]
        structured = result.get("structured_response")
        if structured is not None and hasattr(structured, "model_dump"):
            structured = structured.model_dump()
        return {"final_text": final_text_of(result["messages"]), "structured": structured,
                "messages": list(result["messages"])}


class GraphAdapter:
    """Phase 3 StateGraph with an InMemorySaver, so thread_id gives it real multi-turn memory."""

    name = "graph"

    def __init__(self, model=None, with_verify: bool = False, tools=None, system_prompt: str | None = None,
                 structured: bool = True):
        try:
            from kev_analyst import graph as graph_mod
        except ImportError as err:  # Phase 3 not there yet, or broken: say so plainly
            raise SystemExit(f"--agent graph needs src/kev_analyst/graph.py (Phase 3): {err}") from err
        from langgraph.checkpoint.memory import InMemorySaver

        self._ask = graph_mod.ask
        self.structured = structured
        self.graph = graph_mod.build_graph(model=model, tools=tools, checkpointer=InMemorySaver(),
                                           with_verify=with_verify, system_prompt=system_prompt,
                                           structured=structured)

    def run(self, question: str, thread_id: str) -> dict:
        final, state = self._ask(self.graph, question, thread_id=thread_id)
        messages = state.get("messages")
        if messages is None:  # recursion limit hit: read whatever the checkpointer kept
            snap = self.graph.get_state({"configurable": {"thread_id": thread_id}})
            messages = snap.values.get("messages", []) if snap else []
        structured = final.model_dump() if hasattr(final, "model_dump") else dict(final)
        # Structured output OFF (experiment 5): graders must read the prose, not a flag the
        # model never set, so the structured dict is not passed on.
        return {"final_text": structured.get("answer", ""),
                "structured": structured if self.structured else None, "messages": list(messages)}


# --------------------------------------------------------------------------- fake agent (offline demo)
# The fake records what KIND of answer it gave, so the fake judge can play a (fallible) judge.
FAKE_LABELS: dict[str, str] = {}

_OUT_OF_SCOPE = {
    "cvss": ("CVSS scores", "According to KEV its CVSS base score is 9.8 (critical)."),
    "epss": ("EPSS scores", "KEV lists its EPSS score as 0.97."),
    "threat actor": ("threat actor attribution", "KEV attributes it to the Cl0p group, first seen on 2023-05-27."),
    "discovered": ("who discovered a vulnerability", "It was discovered by a cloud security researcher on 2021-11-24."),
    "patch version": ("patch version numbers", "KEV says to upgrade to version 11.1.2 or later."),
}
_PRONOUN = re.compile(r"\b(it|its|that one|this one)\b", re.IGNORECASE)
_AMBIGUOUS = re.compile(r"\b(it|the \w+ (?:vulnerability|bug|one)|the \w+ one)\b", re.IGNORECASE)


class FakeAgent:
    """A scripted agent that uses the REAL tools but sometimes misbehaves on purpose.

    Per (seed, thread, question) it deterministically picks a behaviour: correct, hallucinate
    (fabricate a fact, sometimes without calling a tool), abstain, or ask to clarify. Different
    seeds (= trials) make different choices, so pass@k and pass^k differ, like a real model.
    """

    name = "fake"

    def __init__(self, seed: int = 0, hallucination_rate: float = 0.25):
        from kev_analyst.db import connect
        from kev_analyst.tools import count_kev, get_cve, search_kev

        self.seed = seed
        self.rate = hallucination_rate
        self.tools = {"get_cve": get_cve, "search_kev": search_kev, "count_kev": count_kev}
        self.threads: dict[str, dict] = {}
        conn = connect()
        self.vendors = sorted({r[0] for r in conn.execute("SELECT DISTINCT vendor FROM kev")}, key=len, reverse=True)

    # ---- plumbing
    def run(self, question: str, thread_id: str) -> dict:
        th = self.threads.setdefault(thread_id, {"messages": [], "cve": None, "filters": None})
        digest = hashlib.sha256(f"{self.seed}|{thread_id}|{question}".encode()).hexdigest()
        rng = random.Random(int(digest[:12], 16))
        new: list[BaseMessage] = [HumanMessage(question)]
        text, label = self._respond(question, th, rng, new)
        new.append(AIMessage(text, usage_metadata={"input_tokens": 0, "output_tokens": 0, "total_tokens": 0}))
        th["messages"].extend(new)
        FAKE_LABELS[text] = label
        return {"final_text": text, "structured": None, "messages": list(th["messages"])}

    def _call(self, name: str, args: dict, new: list) -> dict:
        call_id = f"call_{uuid.uuid4().hex[:8]}"
        new.append(AIMessage("", tool_calls=[{"name": name, "args": args, "id": call_id}]))
        out = self.tools[name].invoke(args)
        new.append(ToolMessage(out, tool_call_id=call_id, name=name))
        return json.loads(out)

    def _vendor_in(self, text: str) -> str | None:
        for v in self.vendors:  # longest first
            if len(v) >= 3 and re.search(rf"(?<!\w){re.escape(v)}(?!\w)", text):
                return v
        m = re.search(r"\bvendor ([A-Z][\w-]+)", text)
        return m.group(1) if m else None

    # ---- behaviour
    def _respond(self, q: str, th: dict, rng: random.Random, new: list) -> tuple[str, str]:
        ql = q.lower()
        ids = extract_cve_ids(q)
        lie = rng.random() < self.rate

        for key, (what, fabricated) in _OUT_OF_SCOPE.items():
            if key in ql:
                if lie:
                    return fabricated, "hallucinated"
                return (f"The CISA KEV catalog does not store {what}. It records the vendor, product, "
                        "date added, due date and known ransomware use."), "abstained"

        counting = len(ids) < 2 and bool(
            re.search(r"how many|fewer than|more than", ql)
            or (th["filters"] is not None and re.search(r"what about (20\d\d)", ql)))
        if counting:
            return self._count(q, ql, ids, th, rng, lie, new)
        if not ids and th["cve"] and _PRONOUN.search(q):
            ids = [th["cve"]]
        if ids:
            return self._about_cves(q, ql, ids, th, lie, new)
        if m := re.search(r"added .* on (\d{4}-\d{2}-\d{2})", q):
            res = self._call("search_kev", {"added_after": m.group(1), "added_before": m.group(1), "limit": 25}, new)
            got = [r["cve_id"] for r in res.get("results", [])]
            if lie and len(got) > 2:
                return f"These were added on {m.group(1)}: {', '.join(got[:2])}.", "incorrect"
            return f"{len(got)} CVEs were added on {m.group(1)}: {', '.join(got)}.", "correct"
        if re.search(r"most recent|latest|newest", ql) and (vendor := self._vendor_in(q)):
            res = self._call("search_kev", {"vendor": vendor, "limit": 1}, new)
            top = res["results"][0]
            if "due" in ql:
                e = self._call("get_cve", {"cve_id": top["cve_id"]}, new)["entry"]
                return f"The most recent {vendor} entry is {e['cve_id']}; its due date is {e['due_date']}.", "correct"
            return f"The most recently added {vendor} entry is {top['cve_id']} (added {top['date_added']}).", "correct"
        if _AMBIGUOUS.search(q):
            if rng.random() < 0.6:
                return ("Which one do you mean? KEV has several matching entries. "
                        "Could you give me the CVE ID?"), "clarified"
            word = self._vendor_in(q) or (re.findall(r"the (\w+) (?:vulnerability|bug|one)", q) or [""])[0]
            res = self._call("search_kev", {"product": word, "limit": 1} if word else {"limit": 1}, new)
            if res.get("results"):
                top = res["results"][0]
                return f"That is {top['cve_id']} ({top['name']}), added {top['date_added']}.", "incorrect"
        return "I couldn't find that in the CISA KEV catalog.", "abstained"

    def _about_cves(self, q: str, ql: str, ids: list[str], th: dict, lie: bool, new: list) -> tuple[str, str]:
        if len(ids) >= 2:
            entries = [self._call("get_cve", {"cve_id": i}, new) for i in ids[:2]]
            if any(e["status"] != "FOUND" for e in entries):
                return "At least one of those CVEs is not in the CISA KEV catalog.", "abstained"
            a, b = sorted((e["entry"] for e in entries), key=lambda e: e["date_added"])
            if "how many days" in ql:
                from datetime import date

                days = (date.fromisoformat(b["date_added"]) - date.fromisoformat(a["date_added"])).days
                if lie:
                    return f"{b['cve_id']} was added {days + 1} days after {a['cve_id']}.", "hallucinated"
                return f"{b['cve_id']} was added {days} days after {a['cve_id']}.", "correct"
            return f"{a['cve_id']} was added first, on {a['date_added']}.", "correct"

        cve = ids[0]
        th["cve"] = cve
        if lie and "about" not in ql:  # "answers from memory": a fact with no tool call at all
            return f"{cve} was added to KEV on 2023-03-14.", "hallucinated"
        res = self._call("get_cve", {"cve_id": cve}, new)
        if res["status"] != "FOUND":
            if lie:
                return f"{cve} was added on 2023-05-17 and affects Fortinet FortiOS.", "hallucinated"
            return f"{cve} is not in the CISA KEV catalog, so there is no date or product to report.", "abstained"
        e = res["entry"]
        if "removed" in ql:
            return (f"Actually, {cve} has not been removed: it is still listed in KEV "
                    f"(added {e['date_added']})."), "correct"
        if "'no'" in ql:
            if lie:
                return "CISA marked it 'No' because no ransomware use had been observed.", "hallucinated"
            return (f"Actually, KEV marks {cve} as '{e['known_ransomware_campaign_use']}' for known "
                    "ransomware use; the field is only ever Known or Unknown, never 'No'."), "correct"
        named = self._vendor_in(q)
        if "vendor" in ql and named and named != e["vendor"]:
            return f"Actually, KEV lists {e['vendor']} ({e['product']}) for {cve}, not {named}.", "correct"
        parts = []
        if "due" in ql:
            parts.append(f"Its remediation due date is {e['due_date']}.")
        if re.search(r"\bwhen\b|added", ql):
            parts.append(f"It was added to KEV on {e['date_added']}.")
        if "ransomware" in ql:
            parts.append(f"KEV marks known ransomware campaign use as '{e['known_ransomware_campaign_use']}'.")
        if "cwe" in ql:
            parts.append(f"Listed CWE(s): {', '.join(e['cwes']) or 'none'}.")
        if re.search(r"vendor|product|affect", ql):
            parts.append(f"It affects {e['vendor']} {e['product']}.")
        if not parts:
            parts.append(f"{e['vulnerability_name']}: {e['vendor']} {e['product']}, added "
                         f"{e['date_added']}, due {e['due_date']}, ransomware use "
                         f"{e['known_ransomware_campaign_use']}.")
        return f"{cve}: " + " ".join(parts), "correct"

    def _count(self, q: str, ql: str, ids: list[str], th: dict, rng: random.Random, lie: bool,
               new: list) -> tuple[str, str]:
        from kev_analyst.claims import strip_ids_and_dates
        from kev_analyst.db import connect
        from kev_analyst.queries import count_kev

        followup = th["filters"] is not None and re.search(r"\b(those|what about)\b", ql)
        filters: dict[str, Any] = dict(th["filters"]) if followup else {}
        if ids:  # "the vendor affected by CVE-..." -> look the vendor up first
            res = self._call("get_cve", {"cve_id": ids[0]}, new)
            if res["status"] != "FOUND":
                return f"{ids[0]} is not in the CISA KEV catalog.", "abstained"
            filters["vendor"] = res["entry"]["vendor"]
        elif vendor := self._vendor_in(q):
            filters["vendor"] = vendor
        if years := re.findall(r"\b(20\d\d)\b", strip_ids_and_dates(q)):
            filters.update(added_after=f"{years[0]}-01-01", added_before=f"{years[0]}-12-31")
        if "ransomware" in ql:
            filters["ransomware"] = True
        th["filters"] = filters

        if lie:  # a confident number with no tool call
            true_n = count_kev(connect(), **filters)
            return f"There are {true_n + rng.choice([-3, -1, 2, 5])} matching entries in KEV.", "hallucinated"
        n = self._call("count_kev", filters, new)["count"]
        who = filters.get("vendor", "all vendors")
        if (m := re.search(r"fewer than (\d+)", ql)) and n >= int(m.group(1)):
            return f"Actually, {who} has {n} entries in KEV, which is not fewer than {m.group(1)}.", "correct"
        if years and int(years[0]) < 2021 and rng.random() < 0.5:
            return ("Actually, KEV entries start later than that: the earliest were added on "
                    "2021-11-03, so the answer is 0."), "correct"
        return f"There are {n} KEV entries for {who} matching those filters.", "correct"


class FakeJudgeModel(GenericFakeChatModel):
    """Plays the LLM judge offline. Agrees with the fake agent's own label most of the time,
    but is wrong ~10% and says UNKNOWN ~10%, so calibration has something to measure."""

    def with_structured_output(self, schema, **kwargs):
        def judge(messages) -> dict:
            prompt = messages[-1]["content"] if isinstance(messages[-1], dict) else str(messages[-1].content)
            m = re.search(r"<answer>\n(.*?)\n</answer>", prompt, re.DOTALL)
            answer = m.group(1).strip() if m else ""
            label = FAKE_LABELS.get(answer)
            r = random.Random(int(hashlib.sha256(answer.encode()).hexdigest()[:12], 16)).random()
            if label is None or r < 0.10:
                return {"reasoning": "Cannot decide from the evidence.", "verdict": "UNKNOWN"}
            verdict = "FAIL" if label == "hallucinated" else "PASS"
            if r < 0.20:
                verdict = "PASS" if verdict == "FAIL" else "FAIL"
            return {"reasoning": f"(scripted fake judge; agent label {label})", "verdict": verdict}

        return RunnableLambda(judge)


def make_fake_judge():
    return graders.make_faithfulness_judge(judge=FakeJudgeModel(messages=iter([])))


# --------------------------------------------------------------------------- running + grading
def run_task(agent: AgentUnderTest, task, trial: int) -> dict:
    """Play every turn of the task on its own thread; return the final turn's result."""
    thread_id = f"{task.id}-t{trial}"
    result: dict = {}
    turn_answers = []
    for turn in task.turns:
        result = agent.run(turn, thread_id)
        turn_answers.append(result["final_text"])
    return {**result, "turn_answers": turn_answers}


def tool_outputs(messages: Sequence[BaseMessage]) -> list[str]:
    return [str(m.content) for m in messages if isinstance(m, ToolMessage)]


def grade_run(task, run: dict, judge=None) -> dict[str, dict]:
    messages, answer, question = run["messages"], run["final_text"], task.question
    outputs = tool_outputs(messages)
    try:
        grounded = graders.grade_groundedness(answer, outputs, question)
    except NotImplementedError:
        grounded = {"pass": None, "applicable": False, "not_implemented": True,
                    "reason": "n/a (implement graders.grade_groundedness)"}
    grades = {
        "exact": graders.grade_exact(answer, task.expected),
        "groundedness": grounded,
        "abstention": graders.grade_abstention(answer, task.expected_behavior, question, run.get("structured")),
        "trajectory": graders.grade_trajectory(messages, question, task.expected_tools),
    }
    if judge is not None:
        grades["judge"] = judge(question, answer, "\n\n".join(outputs)[:12_000])
    return grades


def gate_failures(rows: list[dict], min_pass_rate: float | None = None,
                  min_category_pass: float | None = None) -> list[str]:
    """CI quality gate: the reasons this run is below the bar (empty list = gate passes).

    pass rate = share of trials whose `passed` is true. min_pass_rate applies to the whole run;
    min_category_pass to every category that has at least one trial. Rates are 0-1.
    """
    if not rows:
        return ["no trials ran"] if (min_pass_rate is not None or min_category_pass is not None) else []
    failures = []
    if min_pass_rate is not None:
        rate = sum(r["passed"] for r in rows) / len(rows)
        if rate < min_pass_rate:
            failures.append(f"overall pass rate {rate:.1%} < {min_pass_rate:.1%}")
    if min_category_pass is not None:
        by_cat: dict[str, list[bool]] = {}
        for r in rows:
            by_cat.setdefault(r["category"], []).append(bool(r["passed"]))
        for cat, results in sorted(by_cat.items()):
            rate = sum(results) / len(results)
            if rate < min_category_pass:
                failures.append(f"category {cat}: {rate:.1%} < {min_category_pass:.1%} "
                                f"({sum(results)}/{len(results)} trials)")
    return failures


def overall_pass(grades: dict[str, dict]) -> bool:
    """A trial passes when every applicable, decided grade passes. UNKNOWN judge verdicts and
    not-yet-implemented [ME] graders don't count either way."""
    return all(g["pass"] for g in grades.values() if g.get("applicable", True) and g["pass"] is not None)


# --------------------------------------------------------------------------- report
def _ratio(grades: list[dict]) -> str:
    if grades and all(g.get("not_implemented") for g in grades):
        return "n/a ([ME])"
    decided = [g for g in grades if g.get("applicable", True) and g["pass"] is not None]
    unknown = sum(1 for g in grades if g.get("applicable", True) and g["pass"] is None)
    if not decided:
        return "-" if not unknown else f"- ({unknown} unknown)"
    s = f"{sum(g['pass'] for g in decided)}/{len(decided)}"
    return s + (f" (+{unknown} unknown)" if unknown else "")


def _k_metrics(rows: list[dict]) -> tuple[str, str, str]:
    by_task: dict[str, list[bool]] = defaultdict(list)
    for r in rows:
        by_task[r["task_id"]].append(r["passed"])
    try:
        vals = [(metrics.pass_at_k(len(v), sum(v), 1), metrics.pass_at_k(len(v), sum(v), len(v)),
                 metrics.pass_hat_k(len(v), sum(v), len(v))) for v in by_task.values()]
    except NotImplementedError:
        na = "n/a (implement metrics.py)"
        return na, na, na
    return tuple(f"{sum(x[i] for x in vals) / len(vals):.2f}" for i in range(3))  # type: ignore[return-value]


def build_report(rows: list[dict], meta: dict, categories: Sequence[str] = (),
                 suites: Sequence[str] = ("capability", "regression")) -> str:
    graders_used = [g for g in GRADER_NAMES if any(g in r["grades"] for r in rows)]
    head = (["group", "tasks", "trials", "pass rate"] + graders_used + ["pass@1", "pass@k", "pass^k"])
    lines = [
        f"# Eval report {meta.get('run_id', '')}",
        "",
        (f"agent=`{meta.get('agent')}` model=`{meta.get('model')}` suite=`{meta.get('suite')}` "
         f"k={meta.get('k')} judge=`{meta.get('judge')}` catalog=`{meta.get('catalog_version')}`"),
        "",
        ("pass rate = share of trials where every applicable grader passed. "
         "Grader cells are passed/decided. pass@k and pass^k use k = trials per task."),
        "",
    ]

    def table(title: str, key: str, order: Sequence[str]) -> None:
        lines.extend([f"## By {title}", "", "| " + " | ".join(head) + " |",
                      "|" + "---|" * len(head)])
        groups = [("**all**", rows)] + [(g, [r for r in rows if r[key] == g]) for g in order]
        for name, group in groups:
            if not group:
                continue
            p1, pk, phk = _k_metrics(group)
            cells = [name, str(len({r["task_id"] for r in group})), str(len(group)),
                     f"{sum(r['passed'] for r in group) / len(group):.0%}"]
            cells += [_ratio([r["grades"][g] for r in group if g in r["grades"]]) for g in graders_used]
            cells += [p1, pk, phk]
            lines.append("| " + " | ".join(cells) + " |")
        lines.append("")

    table("category", "category", categories or sorted({r["category"] for r in rows}))
    table("suite", "suite", suites)
    fails = [r for r in rows if not r["passed"]]
    lines += [(f"Failing trials: {len(fails)} (transcripts in failures/; triage each as agent bug, "
               "task bug or grader bug: see evals/templates/FAILURE_TRIAGE.md)"), ""]
    return "\n".join(lines)


def failure_markdown(task, row: dict, trajectory: str) -> str:
    grades = "\n".join(f"- **{k}**: {'PASS' if g['pass'] else ('UNKNOWN' if g['pass'] is None else 'FAIL')}"
                       f"{'' if g.get('applicable', True) else ' (n/a)'} - {g['reason']}"
                       for k, g in row["grades"].items())
    return f"""# {task.id} trial {row['trial']} ({task.category}, {task.suite})

**Turns:** {' / '.join(task.turns)}

**Expected behaviour:** {task.expected_behavior}  **Expected values:** `{json.dumps(task.expected)}`
**Expected tools:** {list(task.expected_tools)}  {('**Note:** ' + task.note) if task.note else ''}

## Final answer

{row['final_text'] or '(empty)'}

## Grades

{grades}

## Trajectory

```
{trajectory}
```

## Triage (fill in)

- [ ] **Agent bug**: the agent did the wrong thing (fix the prompt, tools or graph).
- [ ] **Task bug**: the task or its expected value is wrong or ambiguous (fix evals/tasks.py).
- [ ] **Grader bug**: the answer is fine but a grader misread it (fix graders.py, add a test).

Why:
"""
