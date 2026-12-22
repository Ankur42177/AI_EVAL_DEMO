"""Phase 2 tools: statuses, small outputs, recoverable errors, model-facing schemas."""

import json

import pytest

from kev_analyst.tools import TOOLS, count_kev, get_cve, search_kev
from kev_analyst.tools_bad import BAD_TOOLS


def call(tool, **kwargs) -> dict:
    return json.loads(tool.invoke(kwargs))


def test_get_cve_found_has_only_answer_fields():
    out = call(get_cve, cve_id="CVE-2021-44228")
    assert out["status"] == "FOUND"
    e = out["entry"]
    assert (e["vendor"], e["product"], e["date_added"]) == ("Apache", "Log4j2", "2021-12-10")
    assert "notes" not in e and "required_action" not in e  # small outputs
    assert out["catalog_version"] == "2026.12.09"


def test_get_cve_normalizes_input():
    assert call(get_cve, cve_id="  cve-2021-44228 ")["status"] == "FOUND"


def test_get_cve_not_found_is_explicit():
    out = call(get_cve, cve_id="CVE-2024-3094")
    assert out["status"] == "NOT_FOUND"
    assert out["cve_id"] == "CVE-2024-3094"
    assert "do not invent" in out["meaning"]


def test_get_cve_invalid_id_tells_model_how_to_recover():
    out = call(get_cve, cve_id="log4shell")
    assert out["status"] == "INVALID_ID"
    assert "CVE-2021-44228" in out["hint"]


def test_search_caps_limit_and_reports_truncation():
    out = call(search_kev, vendor="Microsoft", limit=1000)
    assert out["status"] == "OK"
    assert out["returned"] == 25  # capped
    assert out["total_matches"] == 394
    assert out["truncated"] is True
    assert set(out["results"][0]) == {"cve_id", "vendor", "product", "name", "date_added"}


def test_search_no_matches_has_hint():
    out = call(search_kev, vendor="Micro")
    assert out["status"] == "NO_MATCHES"
    assert "exact match" in out["hint"]


@pytest.mark.parametrize("tool", [search_kev, count_kev])
def test_bad_date_returns_recoverable_error_not_exception(tool):
    out = call(tool, added_after="2024-13-01")
    assert out["status"] == "INVALID_ARGUMENT"
    assert "YYYY-MM-DD" in out["hint"]


def test_count_matches_ground_truth():
    out = call(count_kev, vendor="Microsoft", added_after="2024-01-01", added_before="2024-12-31")
    assert out == {"status": "OK", "count": 36, "catalog_version": "2026.12.09",
                   "filters": {"vendor": "Microsoft", "added_after": "2024-01-01",
                               "added_before": "2024-12-31"}}


def test_outputs_stay_small():
    # Biggest possible output: a full 25-row search (~170 chars/row). Budget: < 6k characters
    # (~1.5k tokens). The raw rows with descriptions and notes would be ~10x bigger.
    out = search_kev.invoke({"keyword": "remote code execution", "limit": 25})
    assert len(out) < 6000


@pytest.mark.parametrize("tool", TOOLS)
def test_schemas_are_described_for_the_model(tool):
    schema = tool.args_schema.model_json_schema()
    assert len(tool.description) > 80
    for name, prop in schema["properties"].items():
        assert prop.get("description"), f"{tool.name}.{name} has no description"


def test_bad_tools_have_same_names_but_vague_descriptions():
    assert [t.name for t in BAD_TOOLS] == [t.name for t in TOOLS]
    assert all(len(t.description) < 25 for t in BAD_TOOLS)


def test_bad_tool_raises_instead_of_recovering():
    with pytest.raises(ValueError):
        BAD_TOOLS[1].invoke({"added_after": "2024-13-01"})


# --- CVE-ID guard on search_kev / count_kev --------------------------------------------------
# Real failure (qwen3:1.7b, 2026-12-22): search_kev(keyword="CVE-2021-44228") matched only
# CVE-2021-45046 (added 2023-05-01, its description mentions 44228) and the model answered
# "2023-05-01" for 44228. 2 of 5 runs were correct before the guard, 10 of 10 after.

def _json(tool_, **args):
    return json.loads(tool_.invoke(args))


def test_search_with_cve_keyword_returns_that_exact_entry_not_a_lookalike():
    out = _json(search_kev, keyword="CVE-2021-44228")
    assert out["status"] == "EXACT_CVE_LOOKUP"
    (lookup,) = out["lookups"]
    assert lookup["status"] == "FOUND"
    assert lookup["entry"]["cve_id"] == "CVE-2021-44228"
    assert lookup["entry"]["date_added"] == "2021-12-10"
    assert "CVE-2021-45046" not in json.dumps(out)  # the lookalike never reaches the model


def test_count_with_cve_in_any_text_filter_is_redirected():
    for field in ("vendor", "product", "keyword"):
        out = _json(count_kev, **{field: "CVE-2024-3400"})
        assert out["status"] == "EXACT_CVE_LOOKUP", field
        assert "count" not in out


def test_cve_guard_tolerates_messy_ids_and_reports_not_found():
    out = _json(search_kev, keyword="see cve 2099–12345 please")
    assert out["status"] == "EXACT_CVE_LOOKUP"
    assert out["lookups"][0]["status"] == "NOT_FOUND"
    assert out["lookups"][0]["cve_id"] == "CVE-2099-12345"


def test_normal_text_filters_still_search():
    assert _json(search_kev, keyword="Log4j", limit=2)["status"] == "OK"
    assert _json(count_kev, vendor="Microsoft")["count"] == 394
    assert _json(search_kev, keyword="CVE")["status"] in ("OK", "NO_MATCHES")  # the word alone is fine
