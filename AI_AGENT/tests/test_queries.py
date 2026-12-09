"""Exact filter semantics, checked on a 5-row fixture where every answer is obvious."""

import pytest

from kev_analyst.queries import count_kev, get_cve, normalize_cve_id, search_kev


def ids(rows):
    return [r["cve_id"] for r in rows]


# --- vendor: case-insensitive EXACT match ---------------------------------------------

def test_vendor_is_case_insensitive(tiny_conn):
    assert count_kev(tiny_conn, vendor="microsoft") == 3
    assert count_kev(tiny_conn, vendor="MICROSOFT") == 3


def test_vendor_is_exact_not_substring(tiny_conn):
    assert count_kev(tiny_conn, vendor="Micro") == 0
    assert count_kev(tiny_conn, vendor="Microsoft Corp") == 1


def test_vendor_strips_whitespace(tiny_conn):
    assert count_kev(tiny_conn, vendor="  Microsoft ") == 3


# --- product / keyword: case-insensitive SUBSTRING --------------------------------------

def test_product_substring(tiny_conn):
    assert ids(search_kev(tiny_conn, product="exchange")) == ["CVE-2024-0001"]
    assert count_kev(tiny_conn, product="win") == 2


def test_keyword_matches_name_or_description(tiny_conn):
    # "remote code execution" is in the description of 0001 and 12345, in no name
    assert set(ids(search_kev(tiny_conn, keyword="Remote Code Execution"))) == {
        "CVE-2024-0001",
        "CVE-2024-12345",
    }
    # "SmartScreen" is only in a vulnerability name
    assert ids(search_kev(tiny_conn, keyword="smartscreen")) == ["CVE-2023-9999"]


# --- dates: both bounds inclusive --------------------------------------------------------

def test_date_bounds_are_inclusive(tiny_conn):
    in_2024 = count_kev(tiny_conn, added_after="2024-01-01", added_before="2024-12-31")
    assert in_2024 == 4  # 0001 and 12345 on Jan 1, 0003 mid-year, 0002 on Dec 31


def test_single_day_window(tiny_conn):
    assert count_kev(tiny_conn, added_after="2023-12-31", added_before="2023-12-31") == 1


def test_microsoft_in_2024_excludes_other_vendor_string(tiny_conn):
    n = count_kev(tiny_conn, vendor="Microsoft", added_after="2024-01-01",
                  added_before="2024-12-31")
    assert n == 2  # "Microsoft Corp" is a different vendorProject value


@pytest.mark.parametrize("bad", ["2024-1-1", "01/01/2024", "2024-13-01", "yesterday", "20240101"])
def test_bad_date_raises_helpful_error(tiny_conn, bad):
    with pytest.raises(ValueError, match="YYYY-MM-DD"):
        count_kev(tiny_conn, added_after=bad)
    with pytest.raises(ValueError, match="YYYY-MM-DD"):
        search_kev(tiny_conn, added_before=bad)


# --- ransomware ----------------------------------------------------------------------

def test_ransomware_filter(tiny_conn):
    assert count_kev(tiny_conn, ransomware=True) == 2
    assert count_kev(tiny_conn, ransomware=False) == 3
    assert count_kev(tiny_conn, ransomware=None) == 5


# --- ordering and limit -------------------------------------------------------------

def test_ordering_newest_first_with_stable_tie_break(tiny_conn):
    assert ids(search_kev(tiny_conn, limit=None)) == [
        "CVE-2024-0002",   # 2024-12-31
        "CVE-2024-0003",   # 2024-06-01
        "CVE-2024-0001",   # 2024-01-01, tie broken by cve_id ASC (string order)
        "CVE-2024-12345",  # 2024-01-01
        "CVE-2023-9999",   # 2023-12-31
    ]


def test_limit_truncates(tiny_conn):
    assert len(search_kev(tiny_conn, limit=2)) == 2


@pytest.mark.parametrize("bad", [0, -1])
def test_limit_must_be_positive(tiny_conn, bad):
    with pytest.raises(ValueError, match="limit"):
        search_kev(tiny_conn, limit=bad)


def test_no_match_returns_empty(tiny_conn):
    assert search_kev(tiny_conn, vendor="NoSuchVendor") == []
    assert count_kev(tiny_conn, vendor="NoSuchVendor") == 0


# --- normalize_cve_id ---------------------------------------------------------------

@pytest.mark.parametrize(
    "raw, expected",
    [
        ("CVE-2024-0001", "CVE-2024-0001"),
        ("cve-2024-0001", "CVE-2024-0001"),
        ("  CVE-2024-12345\n", "CVE-2024-12345"),
        ("CVE–2024–0001", "CVE-2024-0001"),  # en dashes
        ("CVE—2024—0001", "CVE-2024-0001"),  # em dashes
        ("CVE-2024-001", None),     # sequence number too short
        ("CVE-24-0001", None),      # 2-digit year
        ("2024-0001", None),        # missing prefix
        ("CVE 2024 0001", None),    # spaces instead of dashes
        ("CVE-2024-0001 extra", None),
        ("", None),
    ],
)
def test_normalize_cve_id(raw, expected):
    assert normalize_cve_id(raw) == expected


# --- get_cve ---------------------------------------------------------------------

def test_get_cve_found_and_parses_cwes(tiny_conn):
    row = get_cve(tiny_conn, "cve-2024-0001")
    assert row["cve_id"] == "CVE-2024-0001"
    assert row["vendor"] == "Microsoft"
    assert row["cwes"] == ["CWE-79"]


def test_get_cve_well_formed_but_absent(tiny_conn):
    assert get_cve(tiny_conn, "CVE-2024-9999") is None


def test_get_cve_malformed(tiny_conn):
    assert get_cve(tiny_conn, "not-a-cve") is None


def test_connection_is_read_only(tiny_conn):
    import sqlite3

    with pytest.raises(sqlite3.OperationalError, match="readonly"):
        tiny_conn.execute("DELETE FROM kev")
