"""On-disk response cache so re-running an eval (or a report over it) costs $0.

Key = sha256 of (model, model kwargs actually sent, input messages, tool schemas, trial). Value = the
messages the run produced, serialised with langchain_core's messages_to_dict.

GOTCHA: a cache hides variance. If trial 2 of a question hit trial 1's cache entry, every
"repeat" would return the identical answer and pass^k would look perfect. That is why the
trial index is part of the key: k trials means k distinct, independently sampled entries.

GOTCHA 2: anything that changes behaviour must be in the key. Change the system prompt, a
tool docstring or the effort level and the key changes, so you never get a stale answer from
the old config. (We key on the kwargs actually sent, not on "temperature": current Claude
models reject a temperature, so it is never sent.)
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from langchain_core.messages import BaseMessage, messages_from_dict, messages_to_dict

from kev_analyst.db import PROJECT_ROOT

CACHE_DIR = PROJECT_ROOT / ".cache" / "responses"


def cache_key(
    model: str,
    messages: list[dict],
    tools: list[dict] | None = None,
    model_kwargs: dict | None = None,
    trial: int = 0,
) -> str:
    payload = {
        "model": model,
        "model_kwargs": model_kwargs or {},
        "messages": messages,
        "tools": tools or [],
        "trial": trial,
    }
    blob = json.dumps(payload, sort_keys=True, ensure_ascii=False)  # sorted: stable key
    return hashlib.sha256(blob.encode()).hexdigest()


class ResponseCache:
    def __init__(self, directory: Path | None = None, enabled: bool = True):
        # Resolved at call time, not def time, so tests can redirect CACHE_DIR.
        self.directory = directory or CACHE_DIR
        self.enabled = enabled
        self.hits = 0
        self.misses = 0

    def _path(self, key: str) -> Path:
        return self.directory / key[:2] / f"{key}.json"

    def get(self, key: str) -> list[BaseMessage] | None:
        if not self.enabled:
            return None
        path = self._path(key)
        if not path.exists():
            self.misses += 1
            return None
        self.hits += 1
        return messages_from_dict(json.loads(path.read_text()))

    def put(self, key: str, messages: list[BaseMessage]) -> None:
        if not self.enabled:
            return
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(messages_to_dict(messages), ensure_ascii=False))
        tmp.replace(path)  # atomic rename: a crash never leaves a half-written entry
