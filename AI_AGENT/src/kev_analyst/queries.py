"""Pure query functions over the KEV SQLite database.

These are the ground truth. Phase 2 tools wrap them for the model, and the
Phase 4 eval harness calls them to compute expected answers. Both use the
same code, so "what the tool returns" and "what the grader expects" agree by
construction.

Filter semantics (written down because unclear semantics cause grader bugs):
  vendor        case-insensitive EXACT match on vendorProject ("microsoft" == "Microsoft")
  product       case-insensitive SUBSTRING match on product   ("exchange" matches "Exchange Server")
  keyword       case-insensitive SUBSTRING match on vulnerabilityName OR shortDescription
  added_after   dateAdded >= added_after   (inclusive, YYYY-MM-DD)
  added_before  dateAdded <= added_before  (inclusive, YYYY-MM-DD)
  ransomware    True -> knownRansomwareCampaignUse == 'Known'; False -> 'Unknown'; None -> any
"""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import date

CVE_RE = re.compile(r"^CVE-\d{4}-\d{4,}$")


def normalize_cve_id(raw: str) -> str | None:
    """Return the canonical form 'CVE-YYYY-NNNN+' or None if raw is not a CVE ID.

    Accepts stray whitespace, lowercase and en/em dashes, which users (and models) produce.
    """
    s = raw.strip().upper().replace("–", "-").replace("—", "-")
    return s if CVE_RE.match(s) else None


def _check_date(name: str, value: str | None) -> None:
    if value is None:
        return
    try:
        date.fromisoformat(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a date in YYYY-MM-DD format, got {value!r}") from None
    if len(value) != 10:
        raise ValueError(f"{name} must be a date in YYYY-MM-DD format, got {value!r}")


def _row_to_dict(row: sqlite3.Row) -> dict:
    d = dict(row)
    d["cwes"] = json.loads(d["cwes"])
    return d


def _where(
    vendor: str | None,
    product: str | None,
    keyword: str | None,
    added_after: str | None,
    added_before: str | None,
    ransomware: bool | None,
) -> tuple[str, list]:
    """Build one WHERE clause shared by search_kev and count_kev."""
    _check_date("added_after", added_after)
    _check_date("added_before", added_before)
    clauses, params = [], []
    if vendor:
        clauses.append("vendor = ? COLLATE NOCASE")
        params.append(vendor.strip())
    if product:
        clauses.append("instr(lower(product), lower(?)) > 0")
        params.append(product.strip())
    if keyword:
        clauses.append(
            "(instr(lower(vulnerability_name), lower(?)) > 0 "
            "OR instr(lower(short_description), lower(?)) > 0)"
        )
        params += [keyword.strip(), keyword.strip()]
    if added_after:
        clauses.append("date_added >= ?")
        params.append(added_after)
    if added_before:
        clauses.append("date_added <= ?")
        params.append(added_before)
    if ransomware is not None:
        clauses.append("known_ransomware = ?")
        params.append("Known" if ransomware else "Unknown")
    return ("WHERE " + " AND ".join(clauses)) if clauses else "", params


def get_cve(conn: sqlite3.Connection, cve_id: str) -> dict | None:
    """Return the KEV entry for cve_id, or None if it is not in the catalog (or not a CVE ID)."""
    norm = normalize_cve_id(cve_id)
    if norm is None:
        return None
    row = conn.execute("SELECT * FROM kev WHERE cve_id = ?", (norm,)).fetchone()
    return _row_to_dict(row) if row else None


def search_kev(
    conn: sqlite3.Connection,
    vendor: str | None = None,
    product: str | None = None,
    keyword: str | None = None,
    added_after: str | None = None,
    added_before: str | None = None,
    ransomware: bool | None = None,
    limit: int | None = 20,
) -> list[dict]:
    """Return matching entries, newest first (date_added DESC, then cve_id ASC for stable ties)."""
    where, params = _where(vendor, product, keyword, added_after, added_before, ransomware)
    sql = f"SELECT * FROM kev {where} ORDER BY date_added DESC, cve_id ASC"
    if limit is not None:
        if limit < 1:
            raise ValueError(f"limit must be >= 1, got {limit}")
        sql += " LIMIT ?"
        params.append(limit)
    return [_row_to_dict(r) for r in conn.execute(sql, params)]


def count_kev(
    conn: sqlite3.Connection,
    vendor: str | None = None,
    product: str | None = None,
    keyword: str | None = None,
    added_after: str | None = None,
    added_before: str | None = None,
    ransomware: bool | None = None,
) -> int:
    """Return how many entries match. Same filters and semantics as search_kev."""
    where, params = _where(vendor, product, keyword, added_after, added_before, ransomware)
    return conn.execute(f"SELECT COUNT(*) FROM kev {where}", params).fetchone()[0]


def catalog_meta(conn: sqlite3.Connection) -> dict:
    """Return snapshot metadata: catalog_version, date_released, count."""
    return {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM meta")}
