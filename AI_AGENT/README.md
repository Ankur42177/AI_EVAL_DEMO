# KEV Analyst (Python agent)

The Python half of the project: data, tools, agent, LangGraph and evals.
See the [root README](../README.md) for the whole picture.

```bash
uv sync                               # install the pinned stack (Python 3.12)
uv run python -m kev_analyst.db       # build data/kev.db from the committed snapshot
uv run pytest                         # unit tests
```
