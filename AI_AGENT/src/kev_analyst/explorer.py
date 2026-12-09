"""Local, read-only explorer for the Phase 0 query functions.

A thin HTTP wrapper so you can click around the ground truth in a browser.
It adds NO query logic: every endpoint calls a function from queries.py, the
same functions the Phase 2 tools and the Phase 4 graders will call.

Run:  uv run uvicorn kev_analyst.explorer:app --host 127.0.0.1 --port 8765 --reload
Open: http://127.0.0.1:8765/
"""

from __future__ import annotations

import sqlite3
import time
from functools import lru_cache
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.responses import FileResponse

from kev_analyst import queries
from kev_analyst.db import SNAPSHOT_PATH, SNAPSHOT_SHA256, connect

STATIC_PAGE = Path(__file__).parent / "static" / "explorer.html"

app = FastAPI(title="KEV Analyst explorer (read-only)", version="0.1.0")


@lru_cache(maxsize=1)
def _shared_conn() -> sqlite3.Connection:
    return connect()  # read-only (mode=ro); builds data/kev.db from the snapshot if missing


def get_conn() -> sqlite3.Connection:
    """FastAPI dependency. Tests override it to point at a temporary DB."""
    return _shared_conn()


# Endpoints are `async def` on purpose: they run on the single event-loop thread, so the
# one shared sqlite3 connection is never used from two threads at once. Queries take ~1 ms.


def _debug(started: float, filters: dict | None = None) -> dict:
    """Show the shared WHERE clause (display only) and how long the call took."""
    out: dict = {"elapsed_ms": round((time.perf_counter() - started) * 1000, 3)}
    if filters is not None:
        where, params = queries._where(**filters)
        out["where"] = where or "(no filters: whole catalog)"
        out["params"] = params
        out["shared_by"] = "queries.search_kev and queries.count_kev (and later: tools + graders)"
    return out


def _blank_to_none(v: str | None) -> str | None:
    return v.strip() or None if v is not None else None  # HTML forms send "" for empty fields


def _filters(
    vendor: str | None = None,
    product: str | None = None,
    keyword: str | None = None,
    added_after: str | None = Query(None, description="Inclusive, YYYY-MM-DD"),
    added_before: str | None = Query(None, description="Inclusive, YYYY-MM-DD"),
    ransomware: bool | None = Query(None, description="true = Known, false = Unknown"),
) -> dict:
    return {
        "vendor": _blank_to_none(vendor),
        "product": _blank_to_none(product),
        "keyword": _blank_to_none(keyword),
        "added_after": _blank_to_none(added_after),
        "added_before": _blank_to_none(added_before),
        "ransomware": ransomware,
    }


# Annotated dependencies: the modern FastAPI style (like constructor injection in Spring).
Conn = Annotated[sqlite3.Connection, Depends(get_conn)]
Filters = Annotated[dict, Depends(_filters)]


@app.get("/", include_in_schema=False)
async def index() -> FileResponse:
    return FileResponse(STATIC_PAGE)


@app.get("/health")
async def health() -> dict:
    return {"status": "ok"}


@app.get("/api/meta")
async def meta(conn: Conn) -> dict:
    started = time.perf_counter()
    m = queries.catalog_meta(conn)
    return {
        **m,
        "rows_in_db": queries.count_kev(conn),
        "snapshot_file": SNAPSHOT_PATH.name,
        "snapshot_sha256": SNAPSHOT_SHA256,
        "read_only": True,
        "debug": _debug(started),
    }


@app.get("/api/cve/{cve_id}")
async def cve(cve_id: str, conn: Conn) -> dict:
    """Explicit three-way result, the same contract the Phase 2 get_cve tool will use."""
    started = time.perf_counter()
    normalized = queries.normalize_cve_id(cve_id)
    if normalized is None:
        status, entry = "INVALID_ID", None
        message = f"{cve_id!r} is not a CVE ID. Expected the form CVE-YYYY-NNNN (4+ digits)."
    else:
        entry = queries.get_cve(conn, normalized)
        status = "FOUND" if entry else "NOT_FOUND"
        message = (
            f"{normalized} is in KEV."
            if entry
            else f"{normalized} is a well-formed CVE ID but is NOT in this KEV snapshot. "
            "That does not mean the CVE doesn't exist, only that CISA hasn't listed it as exploited."
        )
    return {
        "status": status,
        "found": entry is not None,
        "input": cve_id,
        "normalized_id": normalized,
        "message": message,
        "entry": entry,
        "debug": _debug(started),
    }


@app.get("/api/search")
async def search(
    filters: Filters,
    conn: Conn,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> dict:
    started = time.perf_counter()
    try:
        results = queries.search_kev(conn, **filters, limit=limit)
        total = queries.count_kev(conn, **filters)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from None
    return {
        "filters": filters,
        "limit": limit,
        "returned": len(results),
        "total_matching": total,
        "truncated": total > len(results),
        "results": results,
        "debug": _debug(started, filters),
    }


@app.get("/api/count")
async def count(
    filters: Filters,
    conn: Conn,
) -> dict:
    started = time.perf_counter()
    try:
        n = queries.count_kev(conn, **filters)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from None
    return {"filters": filters, "count": n, "debug": _debug(started, filters)}
