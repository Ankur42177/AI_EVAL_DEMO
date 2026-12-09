"""Differential test of the ground-truth oracle.

Every expected answer in the eval harness comes from queries.py. If queries.py is
wrong, every grade is wrong. So we check it against an independent implementation
written in plain Python over the raw JSON: different code path, no SQL. If both
implementations agree on many filter combinations, a shared bug is much less likely.
"""

import pytest

from kev_analyst.queries import count_kev, search_kev


def py_filter(vulns, vendor=None, product=None, keyword=None,
              added_after=None, added_before=None, ransomware=None):
    out = []
    for v in vulns:
        if vendor and v["vendorProject"].lower() != vendor.strip().lower():
            continue
        if product and product.strip().lower() not in v["product"].lower():
            continue
        if keyword:
            k = keyword.strip().lower()
            if k not in v["vulnerabilityName"].lower() and k not in v["shortDescription"].lower():
                continue
        if added_after and v["dateAdded"] < added_after:
            continue
        if added_before and v["dateAdded"] > added_before:
            continue
        is_known = v["knownRansomwareCampaignUse"] == "Known"
        if ransomware is not None and is_known != ransomware:
            continue
        out.append(v)
    # newest first, then cve_id ascending
    out.sort(key=lambda v: v["cveID"])
    out.sort(key=lambda v: v["dateAdded"], reverse=True)
    return [v["cveID"] for v in out]


CASES = [
    {},
    {"vendor": "Microsoft"},
    {"vendor": "microsoft", "added_after": "2024-01-01", "added_before": "2024-12-31"},
    {"vendor": "Cisco"},
    {"vendor": "Apple", "ransomware": False},
    {"ransomware": True},
    {"added_after": "2026-01-01"},
    {"added_before": "2021-12-31"},
    {"added_after": "2023-06-01", "added_before": "2023-06-30"},
    {"product": "exchange"},
    {"product": "windows", "vendor": "Microsoft"},
    {"keyword": "remote code execution"},
    {"keyword": "deserialization", "ransomware": True},
    {"vendor": "Ivanti", "keyword": "authentication"},
    {"vendor": "Fortinet", "added_after": "2025-01-01"},
    {"keyword": "log4j"},
    {"vendor": "NoSuchVendor"},
]


@pytest.mark.parametrize("filters", CASES, ids=[str(c) or "all" for c in CASES])
def test_sql_matches_python(real_conn, snapshot, filters):
    expected = py_filter(snapshot["vulnerabilities"], **filters)
    assert count_kev(real_conn, **filters) == len(expected)
    assert [r["cve_id"] for r in search_kev(real_conn, **filters, limit=None)] == expected


@pytest.mark.parametrize("filters", CASES, ids=[str(c) or "all" for c in CASES])
def test_count_equals_unlimited_search(real_conn, filters):
    assert count_kev(real_conn, **filters) == len(search_kev(real_conn, **filters, limit=None))
