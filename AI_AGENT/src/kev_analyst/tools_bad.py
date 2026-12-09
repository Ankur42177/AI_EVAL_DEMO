"""DELIBERATELY BAD versions of the three tools, for Phase 5 experiment 3 (bad vs good tools).

Same tool NAMES and the same underlying data as tools.py, so the experiment changes one
variable only: how the tools are described and what they return. Every flaw is on purpose:

  - vague one-line docstrings: no matching rules, no statuses, no "use count for how many"
  - untyped arguments: the model gets no type or format guidance (dates? bools?)
  - raw dumps: whole rows incl. notes/requiredAction, so large and noisy outputs
  - not-found is an empty list "[]": ambiguous (no match? wrong spelling? tool broken?)
  - exceptions bubble up instead of returning a recoverable error
  - search_kev has no limit, so a broad query returns hundreds of rows

Do NOT use these outside that experiment.
"""

from __future__ import annotations

import json

from langchain_core.tools import tool

from kev_analyst import queries
from kev_analyst.tools import _conn


@tool
def get_cve(cve_id) -> str:
    """Gets a CVE."""
    e = queries.get_cve(_conn(), cve_id)
    return json.dumps([e] if e else [])


@tool
def search_kev(vendor=None, product=None, keyword=None, added_after=None, added_before=None,
               ransomware=None) -> str:
    """Searches the data."""
    rows = queries.search_kev(_conn(), vendor, product, keyword, added_after, added_before,
                              ransomware, limit=None)  # raises ValueError on bad dates
    return json.dumps(rows)


@tool
def count_kev(vendor=None, product=None, keyword=None, added_after=None, added_before=None,
              ransomware=None) -> str:
    """Counts."""
    return str(queries.count_kev(_conn(), vendor, product, keyword, added_after, added_before,
                                 ransomware))


BAD_TOOLS = [get_cve, search_kev, count_kev]
