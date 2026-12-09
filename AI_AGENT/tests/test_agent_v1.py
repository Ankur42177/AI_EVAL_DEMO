"""The create_agent loop, run OFFLINE with a scripted fake model.

The fake model replays AIMessages we write by hand, so we test the loop's wiring
(model -> tools -> model -> end) and our helpers, not the model's intelligence.
"""

import json

from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from kev_analyst.agent_v1 import ask, build_agent, final_answer, format_trajectory, tool_calls


class ScriptedToolModel(GenericFakeChatModel):
    """GenericFakeChatModel can't bind tools; the agent only needs bind_tools to return a model."""

    def bind_tools(self, tools, **kwargs):
        return self


def scripted(*messages):
    return ScriptedToolModel(messages=iter(messages))


def usage(i, o):
    return {"input_tokens": i, "output_tokens": o, "total_tokens": i + o}


def test_tool_call_then_final_answer_trajectory():
    model = scripted(
        AIMessage("", tool_calls=[{"name": "get_cve", "args": {"cve_id": "CVE-2021-44228"}, "id": "c1"}],
                  usage_metadata=usage(300, 20)),
        AIMessage("CVE-2021-44228 (Apache Log4j2) was added on 2021-12-10.", usage_metadata=usage(500, 30)),
    )
    msgs = ask(build_agent(model), "When was Log4Shell added to KEV?")

    assert [type(m) for m in msgs] == [HumanMessage, AIMessage, ToolMessage, AIMessage]
    assert msgs[1].tool_calls[0]["name"] == "get_cve"
    # the REAL tool ran against the snapshot
    assert json.loads(msgs[2].content)["entry"]["date_added"] == "2021-12-10"
    assert final_answer(msgs).endswith("2021-12-10.")

    calls = tool_calls(msgs)
    assert calls[0]["name"] == "get_cve" and '"FOUND"' in calls[0]["output"]


def test_parallel_tool_calls_each_get_a_tool_message():
    model = scripted(
        AIMessage("", tool_calls=[
            {"name": "count_kev", "args": {"vendor": "Microsoft"}, "id": "a"},
            {"name": "count_kev", "args": {"vendor": "Ivanti"}, "id": "b"},
        ]),
        AIMessage("394 and 38."),
    )
    msgs = ask(build_agent(model), "Microsoft vs Ivanti?")
    counts = {c["id"]: json.loads(c["output"])["count"] for c in tool_calls(msgs)}
    assert counts == {"a": 394, "b": 38}


def test_answer_without_tools_ends_immediately():
    msgs = ask(build_agent(scripted(AIMessage("I am not sure."))), "Anything?")
    assert [type(m) for m in msgs] == [HumanMessage, AIMessage]
    assert tool_calls(msgs) == []


def test_bad_arguments_come_back_as_data_the_model_can_fix():
    model = scripted(
        AIMessage("", tool_calls=[{"name": "count_kev", "args": {"added_after": "2024/01/01"}, "id": "x"}]),
        AIMessage("", tool_calls=[{"name": "count_kev", "args": {"added_after": "2024-01-01"}, "id": "y"}]),
        AIMessage("done"),
    )
    calls = tool_calls(ask(build_agent(model), "Since 2024?"))
    assert json.loads(calls[0]["output"])["status"] == "INVALID_ARGUMENT"
    assert json.loads(calls[1]["output"])["status"] == "OK"


def test_format_trajectory_shows_the_loop():
    model = scripted(
        AIMessage("", tool_calls=[{"name": "get_cve", "args": {"cve_id": "CVE-2024-59999"}, "id": "c1"}]),
        AIMessage("That CVE is not in KEV."),
    )
    text = format_trajectory(ask(build_agent(model), "q"))
    assert "calls get_cve" in text and "NOT_FOUND" in text and "FINAL" in text
