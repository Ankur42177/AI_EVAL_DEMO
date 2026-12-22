"""The agent's tools: thin, well-described wrappers over queries.py (the ground truth).

Tool-design rules applied here (each one is a Phase 2 lesson):
  1. Typed args, with per-argument descriptions (parse_docstring=True puts them in the schema).
  2. Docstrings are written FOR THE MODEL: when to use the tool, exact matching rules, and
     what each status means. The model only sees the name, the docstring and the schema.
  3. Explicit statuses: FOUND / NOT_FOUND / INVALID_ID / NO_MATCHES / OK / INVALID_ARGUMENT.
     An empty string or a None is ambiguous; "NOT_FOUND" is not.
  4. Small outputs: only the fields an answer needs. Big tool outputs cost tokens and bury
     the fact the model needs.
  5. Errors never raise into the loop. They come back as data with a hint that says how to
     recover ("use YYYY-MM-DD"), so the model can retry with corrected arguments.
  6. Guard against the wrong tool. A CVE ID passed to search_kev / count_kev returns that exact
     entry (EXACT_CVE_LOOKUP) instead of a keyword search. Measured root cause (2026-12-22, qwen3:1.7b): the model
     called search_kev(keyword="CVE-2021-44228"); the only keyword match was CVE-2021-45046
     (added 2023-05-01, its description mentions 44228) and the model credited that date to
     44228. 3 of 5 runs took that path, and all 3 were wrong.
Every tool returns a compact JSON string.
"""

from __future__ import annotations

import json
import re
import threading
from functools import lru_cache

from langchain_core.tools import tool

from kev_analyst import queries
from kev_analyst.db import connect

MAX_SEARCH_LIMIT = 25
MAX_DESCRIPTION_CHARS = 300


_local = threading.local()


def _conn():
    """One read-only connection per thread: create_agent may run parallel tool calls in a
    thread pool, and a sqlite3 connection must not be used by two threads at once."""
    if not hasattr(_local, "conn"):
        _local.conn = connect()
    return _local.conn


@lru_cache(maxsize=1)
def _catalog_version() -> str:
    return queries.catalog_meta(_conn())["catalog_version"]


def _dump(obj: dict) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def _filters(**kw) -> dict:
    return {k: v for k, v in kw.items() if v is not None}


# A CVE ID anywhere in a text filter, tolerant of case, spaces, underscores and en/em dashes.
_CVE_IN_TEXT = re.compile(r"CVE[\s_\-\u2013\u2014]*(\d{4})[\s_\-\u2013\u2014]*(\d{4,})", re.IGNORECASE)


def _cve_redirect(**text_filters: str | None) -> str | None:
    """If a text filter contains a CVE ID, answer with THAT exact entry instead of searching.

    Searching names and descriptions for a CVE ID matches OTHER entries that merely mention it
    (CVE-2021-45046's description mentions CVE-2021-44228), and the model then credits the
    wrong entry's facts to the CVE it asked about. Measured on qwen3:1.7b: a hint-only reply
    ("call get_cve instead") was ignored 5 of 5 times and the model invented a date, so the
    tool now does the exact lookup itself. Deterministic code beats asking a small model.
    """
    found = []
    for value in text_filters.values():
        for year, num in _CVE_IN_TEXT.findall(value or ""):
            cve = f"CVE-{year}-{num}"
            if cve not in found:
                found.append(cve)
    if not found:
        return None
    lookups = [json.loads(get_cve.func(cve)) for cve in found[:5]]
    return _dump({
        "status": "EXACT_CVE_LOOKUP",
        "note": "A CVE ID was passed as a search filter, so this is the exact get_cve result for "
                "that ID (searching would return OTHER CVEs that only mention it). Answer from "
                "these entries only. For one specific CVE, call get_cve.",
        "lookups": lookups,
    })


@tool(parse_docstring=True)
def get_cve(cve_id: str) -> str:
    """Look up ONE vulnerability in the CISA Known Exploited Vulnerabilities (KEV) catalog.

    Use this whenever the question names a specific CVE ID. Status meanings:
    FOUND: the entry is in KEV; answer only from the returned fields.
    NOT_FOUND: the CVE is NOT in the KEV catalog. Say so plainly. Do not guess dates,
    vendors or products for it.
    INVALID_ID: the input is not a CVE ID; fix the format (e.g. CVE-2021-44228) and retry.
    KEV does not contain CVSS scores, exploit code or patch versions.

    Args:
        cve_id: A CVE identifier such as "CVE-2021-44228". Case and surrounding spaces are ignored.
    """
    norm = queries.normalize_cve_id(cve_id)
    if norm is None:
        return _dump({
            "status": "INVALID_ID",
            "input": cve_id,
            "hint": "CVE IDs look like CVE-YYYY-NNNN (4+ digits), e.g. CVE-2021-44228. Retry with that format.",
        })
    e = queries.get_cve(_conn(), norm)
    if e is None:
        return _dump({
            "status": "NOT_FOUND",
            "cve_id": norm,
            "catalog_version": _catalog_version(),
            "meaning": "This CVE is not listed in the KEV catalog snapshot. That is the answer; "
                       "do not invent details for it.",
        })
    desc = e["short_description"]
    return _dump({
        "status": "FOUND",
        "catalog_version": _catalog_version(),
        "entry": {
            "cve_id": e["cve_id"],
            "vendor": e["vendor"],
            "product": e["product"],
            "vulnerability_name": e["vulnerability_name"],
            "date_added": e["date_added"],
            "due_date": e["due_date"],
            "known_ransomware_campaign_use": e["known_ransomware"],
            "cwes": e["cwes"],
            "short_description": desc[:MAX_DESCRIPTION_CHARS] + ("…" if len(desc) > MAX_DESCRIPTION_CHARS else ""),
        },
    })


@tool(parse_docstring=True)
def search_kev(
    vendor: str | None = None,
    product: str | None = None,
    keyword: str | None = None,
    added_after: str | None = None,
    added_before: str | None = None,
    ransomware: bool | None = None,
    limit: int = 10,
) -> str:
    """List KEV entries matching filters, newest first. Returns at most `limit` rows.

    Use this to SEE which CVEs match. To answer "how many", call count_kev instead:
    results here are truncated, so never count them yourself. All filters are combined with AND.
    If you get NO_MATCHES, the vendor name may be spelled differently in KEV; try product or keyword.
    For one specific CVE ID, call get_cve instead.

    Args:
        vendor: Exact vendor name as KEV spells it, case-insensitive, e.g. "Microsoft", "Ivanti". Not a partial match.
        product: Partial, case-insensitive match on the product name, e.g. "Exchange".
        keyword: Partial, case-insensitive match on the vulnerability name or description, e.g. "deserialization".
        added_after: Only entries added on or after this date (inclusive), format YYYY-MM-DD.
        added_before: Only entries added on or before this date (inclusive), format YYYY-MM-DD.
        ransomware: true = only entries with known ransomware campaign use; false = only 'Unknown'.
        limit: Maximum rows to return, 1-25. Default 10.
    """
    redirect = _cve_redirect(vendor=vendor, product=product, keyword=keyword)
    if redirect:
        return redirect
    limit = max(1, min(int(limit), MAX_SEARCH_LIMIT))
    filters = _filters(vendor=vendor, product=product, keyword=keyword, added_after=added_after,
                       added_before=added_before, ransomware=ransomware)
    try:
        total = queries.count_kev(_conn(), **filters)
        rows = queries.search_kev(_conn(), **filters, limit=limit)
    except ValueError as err:
        return _dump({"status": "INVALID_ARGUMENT", "error": str(err),
                      "hint": "Dates must be YYYY-MM-DD, e.g. added_after='2024-01-01'. Fix and retry."})
    if total == 0:
        return _dump({"status": "NO_MATCHES", "filters": filters, "catalog_version": _catalog_version(),
                      "hint": "vendor is an exact match. Check spelling, or try product/keyword instead."})
    return _dump({
        "status": "OK",
        "catalog_version": _catalog_version(),
        "filters": filters,
        "total_matches": total,
        "returned": len(rows),
        "truncated": total > len(rows),
        "results": [
            {"cve_id": r["cve_id"], "vendor": r["vendor"], "product": r["product"],
             "name": r["vulnerability_name"], "date_added": r["date_added"]}
            for r in rows
        ],
    })


@tool(parse_docstring=True)
def count_kev(
    vendor: str | None = None,
    product: str | None = None,
    keyword: str | None = None,
    added_after: str | None = None,
    added_before: str | None = None,
    ransomware: bool | None = None,
) -> str:
    """Count KEV entries matching filters. Use this for every "how many" question.

    Filters have exactly the same meaning as in search_kev and are combined with AND.
    With no filters it returns the size of the whole catalog snapshot.
    For "added in 2024" use added_after="2024-01-01" and added_before="2024-12-31".
    For one specific CVE ID, call get_cve instead.

    Args:
        vendor: Exact vendor name as KEV spells it, case-insensitive, e.g. "Microsoft". Not a partial match.
        product: Partial, case-insensitive match on the product name.
        keyword: Partial, case-insensitive match on the vulnerability name or description.
        added_after: Only entries added on or after this date (inclusive), format YYYY-MM-DD.
        added_before: Only entries added on or before this date (inclusive), format YYYY-MM-DD.
        ransomware: true = only entries with known ransomware campaign use; false = only 'Unknown'.
    """
    redirect = _cve_redirect(vendor=vendor, product=product, keyword=keyword)
    if redirect:
        return redirect
    filters = _filters(vendor=vendor, product=product, keyword=keyword, added_after=added_after,
                       added_before=added_before, ransomware=ransomware)
    try:
        n = queries.count_kev(_conn(), **filters)
    except ValueError as err:
        return _dump({"status": "INVALID_ARGUMENT", "error": str(err),
                      "hint": "Dates must be YYYY-MM-DD, e.g. added_after='2024-01-01'. Fix and retry."})
    return _dump({"status": "OK", "count": n, "filters": filters, "catalog_version": _catalog_version()})


TOOLS = [get_cve, search_kev, count_kev]
