"""Phase 7: the agent behind HTTP (FastAPI). The Spring Boot gateway sits in front of this.

    POST /ask                                  question (+ thread_id) -> structured answer
    GET  /tickets/pending/{thread_id}          the action waiting for human approval, if any
    POST /tickets/pending/{thread_id}/decision approve / edit / reject it
    GET  /tickets                              tickets in the configured store
    GET  /online-eval/summary                  Phase 7 online eval: graded sample of live answers
    GET  /health                               liveness + which model is configured

Run:  AGENT_MODEL=fake uv run uvicorn kev_analyst.api:app --port 8000
This service has no auth of its own: bind it to localhost or a private network and let the
gateway (API keys, rate limit, spend cap) face the outside world.
"""

from __future__ import annotations

import os
from contextlib import asynccontextmanager
from dataclasses import asdict
from typing import Annotated, Literal

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Request
from pydantic import BaseModel, Field

from kev_analyst import online_eval, service
from kev_analyst.tickets import get_store


class AskRequest(BaseModel):
    question: str = Field(max_length=10_000)  # the input guard applies the real (smaller) limit
    thread_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_.:-]{1,100}$")


class DecisionRequest(BaseModel):
    decision: Literal["approve", "edit", "reject"]
    args: dict | None = None      # for "edit": the arguments to change, e.g. {"summary": "..."}
    message: str | None = None    # for "reject": the reason, passed to the model


class AskResponse(BaseModel):
    status: Literal["answered", "pending_approval", "blocked"]
    answer: str
    thread_id: str
    trace_id: str
    cited_cve_ids: list[str]
    tool_calls: list[dict]
    pending: dict | None
    usage: dict


def model_name() -> str:
    return os.getenv("AGENT_MODEL", "anthropic:claude-haiku-5-5")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # One agent (and checkpointer) per process: threads must outlive a single request.
    app.state.agent = service.build_service_agent()
    yield


app = FastAPI(title="KEV Analyst agent service", version="0.1.0", lifespan=lifespan)


def get_agent(request: Request):
    return request.app.state.agent


Agent = Annotated[object, Depends(get_agent)]


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "model": model_name()}


# Sync endpoints: FastAPI runs them in a thread pool, so a slow model call never blocks the
# event loop. (The tools use one SQLite connection per thread.)
@app.post("/ask", response_model=AskResponse)
def ask(body: AskRequest, agent: Agent, background: BackgroundTasks) -> AskResponse:
    if body.thread_id and service.pending_action(agent, body.thread_id):
        raise HTTPException(409, "This thread has an action waiting for approval. Decide it first: "
                                 f"POST /tickets/pending/{body.thread_id}/decision")
    result = service.ask(agent, body.question, body.thread_id, model_name())
    if result.status == "answered" and online_eval.should_sample():
        # Graded AFTER the response is sent: the user never waits for a grader.
        background.add_task(online_eval.evaluate_and_store, {
            "trace_id": result.trace_id, "thread_id": result.thread_id, "question": body.question,
            "answer": result.answer, "cited_cve_ids": result.cited_cve_ids,
            "tool_calls": result.tool_calls, "model": model_name()})
    return AskResponse(**asdict(result))


@app.get("/online-eval/summary")
def online_eval_summary(days: int | None = None) -> dict:
    return online_eval.summary(days)


@app.get("/tickets/pending/{thread_id}")
def pending(thread_id: str, agent: Agent) -> dict:
    action = service.pending_action(agent, thread_id)
    if action is None:
        raise HTTPException(404, f"No action is waiting for approval on thread {thread_id!r}.")
    return action


@app.post("/tickets/pending/{thread_id}/decision", response_model=AskResponse)
def decide(thread_id: str, body: DecisionRequest, agent: Agent) -> AskResponse:
    try:
        result = service.decide(agent, thread_id, body.decision, body.args, body.message, model_name())
    except LookupError as err:
        raise HTTPException(404, str(err)) from None
    return AskResponse(**asdict(result))


@app.get("/tickets")
def list_tickets() -> list[dict]:
    return get_store().list()
