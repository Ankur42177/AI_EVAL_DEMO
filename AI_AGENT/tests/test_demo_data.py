"""Offline tests for scripts/make_demo_data.py (teaching data generator). No models called."""

import json
import runpy
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
mod = runpy.run_path(str(ROOT / "scripts" / "make_demo_data.py"), run_name="under_test")


def test_unsupported_claims_flags_only_facts_missing_from_evidence():
    outputs = ['{"status":"FOUND","entry":{"cve_id":"CVE-2021-44228","date_added":"2021-12-10"}}']
    answer = "CVE-2021-44228 was added on 2021-12-10 and fixed on 2021-12-14. CVE-2021-45046 is related."
    got = mod["unsupported_claims"](answer, "When was CVE-2021-44228 added?", outputs)
    assert "2021-12-14" in got and "CVE-2021-45046" in got
    assert "2021-12-10" not in got and "CVE-2021-44228" not in got


def test_list_markers_are_not_claims():
    answer = "1. It is not in KEV.\n2) Check the ID.\n- **3.** Done."
    assert mod["unsupported_claims"](answer, "q", []) == []


def test_plan_runs_one_model_at_a_time_with_k2_for_8b_agent():
    jobs = mod["plan"](["a", "b"], {"a"}, ["ollama:qwen3:8b", "ollama:qwen3:1.7b"])
    models = [j["model"] for j in jobs]
    assert models == sorted(models, key=models.index)  # contiguous per model
    agent8 = [j for j in jobs if j["model"].endswith(":8b") and j["mode"] == "agent"]
    assert [(j["qid"], j["trial"]) for j in agent8] == [("a", 0), ("a", 1), ("b", 0)]
    assert len({mod["job_key"](j) for j in jobs}) == len(jobs)


def test_export_is_labelled_parseable_js(tmp_path):
    data = mod["compact"]([], {q: {"category": "c", "question": "q?", "expected_behavior": "answer",
                                   "expected": {}} for q in mod["QUESTION_IDS"]}, "2026-12-22T00:00:00+00:00")
    out = tmp_path / "data-runs.js"
    mod["export_js"](data, out)
    text = out.read_text()
    assert "not an experiment" in text
    body = text.split("window.KEV.runs = ", 1)[1].rstrip().rstrip(";")
    assert json.loads(body)["label"] == mod["LABEL"]
    if shutil.which("node"):  # the browser parses it; node is the closest offline check
        assert subprocess.run(["node", "--check", str(out)], capture_output=True, check=False).returncode == 0
