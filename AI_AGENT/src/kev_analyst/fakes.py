"""A scripted fake chat model for offline demos and tests (no API key, no network).

Why not langchain_core's GenericFakeChatModel directly: it cannot bind tools, and when it is
STREAMED (e.g. graph.stream(stream_mode="messages")) it drops tool_calls, so the graph
silently routes to "no tool call". This one streams text word by word and then emits the
tool calls as tool_call_chunks, like a real provider does.
"""

from __future__ import annotations

import json
from collections.abc import Iterator

from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, AIMessageChunk
from langchain_core.outputs import ChatGenerationChunk


class ScriptedChatModel(GenericFakeChatModel):
    """Replays a fixed list of AIMessages, one per call. Build with scripted(*messages)."""

    def bind_tools(self, tools, **kwargs):
        return self  # the script already decides which tools get called

    def _stream(self, messages, stop=None, run_manager=None, **kwargs) -> Iterator[ChatGenerationChunk]:
        msg = next(self.messages)
        words = msg.text.split(" ") if msg.text else []
        for i, word in enumerate(words):
            token = word if i == len(words) - 1 else word + " "
            if run_manager:
                run_manager.on_llm_new_token(token)
            yield ChatGenerationChunk(message=AIMessageChunk(content=token, id=msg.id))
        if msg.tool_calls or not words:
            yield ChatGenerationChunk(message=AIMessageChunk(
                content="", id=msg.id, usage_metadata=msg.usage_metadata,
                tool_call_chunks=[{"name": tc["name"], "args": json.dumps(tc["args"]), "id": tc["id"],
                                   "index": i} for i, tc in enumerate(msg.tool_calls)]))


def scripted(*messages: AIMessage) -> ScriptedChatModel:
    return ScriptedChatModel(messages=iter(messages))


def tool_call(name: str, args: dict, call_id: str, text: str = "") -> AIMessage:
    return AIMessage(text, tool_calls=[{"name": name, "args": args, "id": call_id}])


def final_json(answer: str, cves=(), evidence=(), insufficient: bool = False) -> AIMessage:
    return AIMessage(json.dumps({"answer": answer, "cited_cve_ids": list(cves),
                                 "evidence": list(evidence), "insufficient_evidence": insufficient}))
