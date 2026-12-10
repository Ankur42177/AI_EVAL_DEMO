"""Pull checkable facts (CVE IDs, dates, numbers) out of free text.

Used by the graders. Deliberately simple regexes: an eval grader you cannot read is a grader
you cannot trust. Known limits are listed so you can recognise a *grader bug* when you see one:

- Dates: ISO (2024-04-12), "April 12, 2024", "Apr 12 2024" and "12 April 2024". Not "12/04/2024"
  (ambiguous between US and EU order, so we refuse to guess).
- Numbers: integers and decimals, with or without thousands separators ("1,819" -> "1819").
  Digits inside CVE IDs, dates and catalog versions (2026.12.09) are NOT numbers.
- Spelled-out numbers ("thirty-six") are not extracted: an answer that spells its count will
  fail exact match. That is a grader limitation, not an agent bug.
"""

from __future__ import annotations

import re
from datetime import date

CVE_RE = re.compile(r"\bCVE[-–—]\d{4}[-–—]\d{4,}\b", re.IGNORECASE)
ISO_DATE_RE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
VERSION_RE = re.compile(r"\b\d{4}\.\d{2}\.\d{2}\b")  # KEV catalogVersion, e.g. 2026.12.09
_MONTHS = {m: i for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july", "august", "september",
     "october", "november", "december"], start=1)}
_MONTH_ALT = "|".join(sorted({*_MONTHS, *(m[:3] for m in _MONTHS), "sept"}, key=len, reverse=True))
MDY_RE = re.compile(rf"\b({_MONTH_ALT})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s+(\d{{4}})\b", re.IGNORECASE)
DMY_RE = re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+({_MONTH_ALT})\.?,?\s+(\d{{4}})\b", re.IGNORECASE)
NUMBER_RE = re.compile(r"(?<![\w.])\d{1,3}(?:,\d{3})+(?:\.\d+)?(?![\w])|(?<![\w.])\d+(?:\.\d+)?(?![\w])")


def _month(name: str) -> int:
    name = name.lower().rstrip(".")
    if name == "sept":
        return 9
    return _MONTHS.get(name) or next(i for m, i in _MONTHS.items() if m.startswith(name))


def _iso(y: int, m: int, d: int) -> str | None:
    try:
        return date(y, m, d).isoformat()
    except ValueError:
        return None


def extract_cve_ids(text: str) -> list[str]:
    """Canonical upper-case CVE IDs in order of first appearance, without duplicates."""
    seen: dict[str, None] = {}
    for m in CVE_RE.finditer(text or ""):
        seen[re.sub(r"[–—]", "-", m.group(0)).upper()] = None
    return list(seen)


def extract_dates(text: str) -> list[str]:
    """ISO dates (YYYY-MM-DD) found in any supported format, without duplicates."""
    text = text or ""
    found: dict[str, None] = {}
    for y, m, d in ISO_DATE_RE.findall(text):
        if iso := _iso(int(y), int(m), int(d)):
            found[iso] = None
    for mon, d, y in MDY_RE.findall(text):
        if iso := _iso(int(y), _month(mon), int(d)):
            found[iso] = None
    for d, mon, y in DMY_RE.findall(text):
        if iso := _iso(int(y), _month(mon), int(d)):
            found[iso] = None
    return list(found)


def strip_ids_and_dates(text: str) -> str:
    """Blank out CVE IDs, dates and catalog versions so their digits are not read as numbers."""
    text = text or ""
    for rx in (CVE_RE, ISO_DATE_RE, MDY_RE, DMY_RE, VERSION_RE):
        text = rx.sub(" ", text)
    return text


def extract_numbers(text: str) -> list[str]:
    """Numbers as normalised strings ("1,819" -> "1819"), excluding digits inside IDs/dates."""
    seen: dict[str, None] = {}
    for m in NUMBER_RE.finditer(strip_ids_and_dates(text)):
        seen[m.group(0).replace(",", "")] = None
    return list(seen)


def extract_facts(text: str) -> dict[str, list[str]]:
    return {"cve_ids": extract_cve_ids(text), "dates": extract_dates(text),
            "numbers": extract_numbers(text)}


def new_facts(answer: str, question: str) -> dict[str, list[str]]:
    """Facts in the answer that the user did not already supply in the question.

    Restating the user's own CVE ID or year is not a new claim; inventing a date is.
    """
    a, q = extract_facts(answer), extract_facts(question)
    return {k: [x for x in a[k] if x not in set(q[k])] for k in a}
