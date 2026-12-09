"""HTTP-level tests for the local explorer. It must add no logic of its own:
every number it returns has to equal what queries.py returns directly."""

import pytest
from fastapi.testclient import TestClient

from kev_analyst import queries
from kev_analyst.explorer import app, get_conn

MS_2024 = {"vendor": "Microsoft", "added_after": "2024-01-01", "added_before": "2024-12-31"}


@pytest.fixture(scope="module")
def client(real_conn):
    app.dependency_overrides[get_conn] = lambda: real_conn
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_index_serves_the_page(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "text/html" in r.headers["content-type"]
    assert "KEV Explorer" in r.text


def test_meta(client, snapshot):
    m = client.get("/api/meta").json()
    assert m["catalog_version"] == snapshot["catalogVersion"]
    assert m["rows_in_db"] == len(snapshot["vulnerabilities"])
    assert len(m["snapshot_sha256"]) == 64
    assert m["read_only"] is True


def test_cve_found(client):
    b = client.get("/api/cve/CVE-2021-44228").json()
    assert b["status"] == "FOUND" and b["found"] is True
    assert b["entry"]["cve_id"] == "CVE-2021-44228"
    assert b["entry"]["date_added"] == "2021-12-10"


def test_cve_messy_input_is_normalized(client):
    b = client.get("/api/cve/%20cve-2021-44228%20").json()
    assert b["status"] == "FOUND"
    assert b["normalized_id"] == "CVE-2021-44228"


def test_cve_well_formed_but_absent_is_not_found(client):
    b = client.get("/api/cve/CVE-2099-12345").json()
    assert b["status"] == "NOT_FOUND"
    assert b["found"] is False and b["entry"] is None
    assert b["normalized_id"] == "CVE-2099-12345"


def test_cve_malformed_is_invalid_id(client):
    b = client.get("/api/cve/cve%202021%2044228").json()
    assert b["status"] == "INVALID_ID"
    assert b["normalized_id"] is None
    assert "CVE-YYYY-NNNN" in b["message"]


def test_count_microsoft_2024_matches_query_function(client, real_conn):
    b = client.get("/api/count", params=MS_2024).json()
    assert b["count"] == queries.count_kev(real_conn, **MS_2024) == 36
    assert "COLLATE NOCASE" in b["debug"]["where"]
    assert b["debug"]["params"] == ["Microsoft", "2024-01-01", "2024-12-31"]


def test_search_agrees_with_count(client):
    b = client.get("/api/search", params={**MS_2024, "limit": 100}).json()
    assert b["returned"] == b["total_matching"] == 36
    assert b["truncated"] is False


def test_search_truncation_is_reported(client):
    b = client.get("/api/search", params={"vendor": "Microsoft", "limit": 5}).json()
    assert b["returned"] == 5 and b["total_matching"] == 394 and b["truncated"] is True


def test_empty_form_fields_are_ignored(client):
    b = client.get("/api/count", params={"vendor": "", "product": "  ", "ransomware": "true"}).json()
    assert b["count"] == 363


@pytest.mark.parametrize("bad", ["2024-13-01", "20240101", "yesterday"])
def test_bad_date_is_400_with_format_hint(client, bad):
    r = client.get("/api/count", params={"added_after": bad})
    assert r.status_code == 400
    assert "YYYY-MM-DD" in r.json()["detail"]


@pytest.mark.parametrize("limit, status", [(0, 422), (1, 200), (100, 200), (101, 422)])
def test_limit_bounds(client, limit, status):
    assert client.get("/api/search", params={"limit": limit}).status_code == status
