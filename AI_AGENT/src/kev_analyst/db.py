"""Load the committed KEV snapshot into SQLite.

The snapshot JSON in data/ is the single source of truth. The SQLite file is a
derived artifact: it is rebuilt from the JSON and never committed.

Run:  uv run python -m kev_analyst.db
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = PROJECT_ROOT / "data"
SNAPSHOT_PATH = DATA_DIR / "kev_2026.12.09.json"
SNAPSHOT_SHA256 = "c1fef573f1975107c51d76bd40b5ccfa03f08dce4bedb441267257c929676853"
DB_PATH = DATA_DIR / "kev.db"

SCHEMA = """
CREATE TABLE kev (
    cve_id              TEXT PRIMARY KEY,
    vendor              TEXT NOT NULL,
    product             TEXT NOT NULL,
    vulnerability_name  TEXT NOT NULL,
    date_added          TEXT NOT NULL,   -- ISO date YYYY-MM-DD, so string order = date order
    short_description   TEXT NOT NULL,
    required_action     TEXT NOT NULL,
    due_date            TEXT NOT NULL,
    known_ransomware    TEXT NOT NULL,   -- 'Known' | 'Unknown'
    forensic_triage     TEXT NOT NULL,   -- 'Yes' | 'No'
    notes               TEXT NOT NULL,
    cwes                TEXT NOT NULL    -- JSON array, e.g. ["CWE-94"]
);
CREATE INDEX idx_kev_vendor ON kev (vendor COLLATE NOCASE);
CREATE INDEX idx_kev_date_added ON kev (date_added);
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


def load_snapshot(path: Path = SNAPSHOT_PATH, expected_sha256: str | None = SNAPSHOT_SHA256) -> dict:
    """Read the snapshot JSON and check it has not been modified since it was committed."""
    raw = path.read_bytes()
    if expected_sha256 is not None:
        actual = hashlib.sha256(raw).hexdigest()
        if actual != expected_sha256:
            raise ValueError(
                f"Snapshot {path.name} hash mismatch: expected {expected_sha256}, got {actual}. "
                "Ground truth must never change silently; take a new snapshot under a new filename."
            )
    return json.loads(raw)


def build_db(snapshot: dict, db_path: Path) -> None:
    """Write a fresh SQLite database from a parsed snapshot (overwrites db_path)."""
    db_path.unlink(missing_ok=True)
    rows = [
        (
            v["cveID"],
            v["vendorProject"],
            v["product"],
            v["vulnerabilityName"],
            v["dateAdded"],
            v["shortDescription"],
            v["requiredAction"],
            v["dueDate"],
            v["knownRansomwareCampaignUse"],
            v.get("forensicTriage", "No"),
            v.get("notes", ""),
            json.dumps(v.get("cwes", [])),
        )
        for v in snapshot["vulnerabilities"]
    ]
    meta = {
        "catalog_version": snapshot["catalogVersion"],
        "date_released": snapshot["dateReleased"],
        "count": str(snapshot["count"]),
    }
    with sqlite3.connect(db_path) as conn:
        conn.executescript(SCHEMA)
        conn.executemany(f"INSERT INTO kev VALUES ({', '.join('?' * 12)})", rows)
        conn.executemany("INSERT INTO meta VALUES (?, ?)", meta.items())
    conn.close()


def connect(db_path: Path = DB_PATH) -> sqlite3.Connection:
    """Open the database read-only. The agent's tools must never be able to write."""
    if not db_path.exists():
        build_db(load_snapshot(), db_path)
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


if __name__ == "__main__":
    snap = load_snapshot()
    build_db(snap, DB_PATH)
    with connect() as c:
        n = c.execute("SELECT COUNT(*) FROM kev").fetchone()[0]
    print(f"Built {DB_PATH.name}: catalogVersion={snap['catalogVersion']} rows={n}")
