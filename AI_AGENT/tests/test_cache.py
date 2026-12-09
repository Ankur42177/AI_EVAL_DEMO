from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from kev_analyst.cache import ResponseCache, cache_key

MSGS = [{"role": "human", "content": "How many?"}]


def test_key_is_stable_and_sensitive_to_every_input():
    base = cache_key("m", MSGS)
    assert base == cache_key("m", MSGS)
    assert base != cache_key("m2", MSGS)
    assert base != cache_key("m", [{"role": "human", "content": "How many??"}])
    assert base != cache_key("m", MSGS, tools=[{"name": "t"}])
    assert base != cache_key("m", MSGS, model_kwargs={"output_config": {"effort": "low"}})


def test_trial_index_is_part_of_the_key():
    # k trials must be k independent samples, not one cached answer repeated k times
    assert cache_key("m", MSGS, trial=0) != cache_key("m", MSGS, trial=1)


def test_roundtrip_preserves_tool_calls_and_usage(tmp_path):
    cache = ResponseCache(tmp_path)
    msgs = [
        HumanMessage("q"),
        AIMessage("", tool_calls=[{"name": "get_cve", "args": {"cve_id": "CVE-2021-44228"}, "id": "c1"}],
                  usage_metadata={"input_tokens": 5, "output_tokens": 2, "total_tokens": 7}),
        ToolMessage('{"status":"FOUND"}', tool_call_id="c1", name="get_cve"),
        AIMessage("answer"),
    ]
    assert cache.get("k") is None
    cache.put("k", msgs)
    back = cache.get("k")
    assert [type(m) for m in back] == [type(m) for m in msgs]
    assert back[1].tool_calls[0]["args"] == {"cve_id": "CVE-2021-44228"}
    assert back[1].usage_metadata["input_tokens"] == 5
    assert (cache.hits, cache.misses) == (1, 1)


def test_disabled_cache_never_stores(tmp_path):
    cache = ResponseCache(tmp_path, enabled=False)
    cache.put("k", [AIMessage("x")])
    assert cache.get("k") is None
    assert not any(tmp_path.iterdir())
