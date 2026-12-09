"""The committed snapshot is the ground truth. These tests make silent changes to it loud."""

import shutil

import pytest

from kev_analyst.db import SNAPSHOT_PATH, load_snapshot
from kev_analyst.queries import catalog_meta, count_kev


def test_hash_guard_rejects_tampered_snapshot(tmp_path):
    copy = tmp_path / SNAPSHOT_PATH.name
    shutil.copy(SNAPSHOT_PATH, copy)
    load_snapshot(copy)  # an untouched copy passes
    with copy.open("ab") as f:
        f.write(b" ")
    with pytest.raises(ValueError, match="hash mismatch"):
        load_snapshot(copy)


def test_count_field_matches_entries_and_rows(snapshot, real_conn):
    assert snapshot["count"] == len(snapshot["vulnerabilities"]) == count_kev(real_conn)


def test_cve_ids_are_unique(snapshot):
    cves = [v["cveID"] for v in snapshot["vulnerabilities"]]
    assert len(cves) == len(set(cves))


def test_catalog_meta(real_conn, snapshot):
    meta = catalog_meta(real_conn)
    assert meta == {
        "catalog_version": "2026.12.09",
        "date_released": snapshot["dateReleased"],
        "count": "1819",
    }
