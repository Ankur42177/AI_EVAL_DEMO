"""Phase 6: the side-effecting tool create_ticket and the ticket stores behind it.

Read-only tools (get_cve, search_kev, count_kev) can be retried, cached and run in
parallel with no harm. create_ticket CHANGES the world, so it is treated differently:
  1. A human must approve it (HumanInTheLoopMiddleware interrupts before it runs).
  2. It validates its input first: no ticket for a malformed or non-KEV CVE.
  3. It sends an idempotency key (the tool-call id), so a retried request can never create
     a second ticket. The Spring ticket service enforces this server-side too.

Store selection: TICKET_SERVICE_URL set -> the Spring Boot ticket service over HTTP
(X-API-Key from TICKET_SERVICE_API_KEY); otherwise a local JSON file (TICKETS_PATH).
"""

from __future__ import annotations

import json
import os
import threading
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

import httpx
from langchain_core.tools import InjectedToolCallId, tool

from kev_analyst import queries
from kev_analyst.db import PROJECT_ROOT
from kev_analyst.tools import _conn, _dump

MAX_SUMMARY_CHARS = 500


class IdempotencyConflict(ValueError):
    """An idempotency key was reused with a different payload (HTTP 409 in the Spring service)."""


class LocalTicketStore:
    """Tickets in one JSON file. A lock makes read-modify-write safe within this process."""

    _lock = threading.Lock()

    def __init__(self, path: Path):
        self.path = path

    def _read(self) -> list[dict]:
        return json.loads(self.path.read_text()) if self.path.exists() else []

    def create(self, cve_id: str, summary: str, idempotency_key: str) -> tuple[dict, bool]:
        """Return (ticket, created). An existing idempotency key returns the original ticket."""
        with self._lock:
            tickets = self._read()
            for t in tickets:
                if t["idempotency_key"] == idempotency_key:
                    if (t["cve_id"], t["summary"]) != (cve_id, summary):
                        # Same key, different request: a client bug, never a retry. Refuse it.
                        raise IdempotencyConflict(idempotency_key)
                    return t, False
            ticket = {
                "id": f"TCK-{uuid.uuid4().hex[:8]}",
                "cve_id": cve_id,
                "summary": summary,
                "idempotency_key": idempotency_key,
                "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
            }
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(tickets + [ticket], indent=2))
            return ticket, True

    def list(self) -> list[dict]:
        return self._read()


class HttpTicketStore:
    """The Spring Boot ticket service. Same interface as LocalTicketStore."""

    def __init__(self, base_url: str, api_key: str | None, timeout_s: float = 5.0):
        self.base_url = base_url.rstrip("/")
        self.headers = {"X-API-Key": api_key} if api_key else {}
        self.timeout_s = timeout_s

    def create(self, cve_id: str, summary: str, idempotency_key: str) -> tuple[dict, bool]:
        r = httpx.post(f"{self.base_url}/tickets", json={"cveId": cve_id, "summary": summary},
                       headers=self.headers | {"Idempotency-Key": idempotency_key},
                       timeout=self.timeout_s)
        if r.status_code == 409:
            raise IdempotencyConflict(idempotency_key)
        r.raise_for_status()
        body = r.json()
        ticket = {"id": body["id"], "cve_id": body["cveId"], "summary": body["summary"],
                  "idempotency_key": idempotency_key, "created_at": body.get("createdAt")}
        return ticket, r.status_code == 201  # 200 = replay of an earlier request

    def list(self) -> list[dict]:
        r = httpx.get(f"{self.base_url}/tickets", headers=self.headers, timeout=self.timeout_s)
        r.raise_for_status()
        return r.json()


def get_store() -> LocalTicketStore | HttpTicketStore:
    url = os.getenv("TICKET_SERVICE_URL")
    if url:
        return HttpTicketStore(url, os.getenv("TICKET_SERVICE_API_KEY"))
    return LocalTicketStore(Path(os.getenv("TICKETS_PATH", PROJECT_ROOT / "runs" / "tickets.json")))


@tool(parse_docstring=True)
def create_ticket(cve_id: str, summary: str,
                  tool_call_id: Annotated[str, InjectedToolCallId]) -> str:
    """Open a remediation ticket for ONE vulnerability that is in the KEV catalog.

    This tool has a side effect: it creates a real ticket, and a human must approve each
    call before it runs. Only call it when the user explicitly asks for a ticket.
    Status meanings: CREATED (new ticket), ALREADY_EXISTS (this exact request ran before),
    INVALID_ID or NOT_IN_KEV (fix the CVE ID; no ticket was created), ERROR (the ticket
    system failed; tell the user, do not retry more than once).

    Args:
        cve_id: The CVE ID the ticket is about, e.g. "CVE-2021-44228". It must be in KEV.
        summary: One or two sentences describing the remediation task (max 500 characters).
    """
    norm = queries.normalize_cve_id(cve_id)
    if norm is None:
        return _dump({"status": "INVALID_ID", "input": cve_id,
                      "hint": "Use the format CVE-YYYY-NNNN. No ticket was created."})
    if queries.get_cve(_conn(), norm) is None:
        return _dump({"status": "NOT_IN_KEV", "cve_id": norm,
                      "hint": "Tickets are only opened for KEV entries. No ticket was created."})
    summary = summary.strip()[:MAX_SUMMARY_CHARS]
    try:
        ticket, created = get_store().create(norm, summary, idempotency_key=tool_call_id)
    except IdempotencyConflict:
        return _dump({"status": "ERROR", "error": "IDEMPOTENCY_CONFLICT",
                      "hint": "This request id was already used for a different ticket. No ticket was created."})
    except (httpx.HTTPError, OSError, KeyError, ValueError) as err:
        return _dump({"status": "ERROR", "error": f"{type(err).__name__}: {err}",
                      "hint": "The ticket system is unavailable. Tell the user; no ticket was created."})
    return _dump({"status": "CREATED" if created else "ALREADY_EXISTS",
                  "ticket": {k: ticket[k] for k in ("id", "cve_id", "summary")}})
