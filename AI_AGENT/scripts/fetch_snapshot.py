"""Download a NEW KEV snapshot to data/kev_<catalogVersion>.json.

Run deliberately, never from evals or CI:
    uv run python scripts/fetch_snapshot.py

It refuses to overwrite an existing snapshot. Snapshots are immutable ground truth.
"""

import hashlib
import json
import sys
import urllib.request
from pathlib import Path

URL = "https://www.cisa.gov/sites/default/files/feeds/known_exploited_vulnerabilities.json"
DATA_DIR = Path(__file__).resolve().parents[1] / "data"


def main() -> int:
    req = urllib.request.Request(URL, headers={"User-Agent": "kev-analyst-snapshot/0.1"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        raw = resp.read()
    doc = json.loads(raw)
    version = doc["catalogVersion"]
    out = DATA_DIR / f"kev_{version}.json"
    if out.exists():
        print(f"{out.name} already exists; snapshots are immutable. Nothing written.")
        return 1
    out.write_bytes(raw)
    digest = hashlib.sha256(raw).hexdigest()
    print(f"Wrote {out.name}: catalogVersion={version} count={doc['count']}")
    print(f"sha256={digest}")
    print("Next: set SNAPSHOT_PATH and SNAPSHOT_SHA256 in src/kev_analyst/db.py, update")
    print("data/SNAPSHOT.md, run `uv run pytest`, and record the change in EXPERIMENTS.md.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
