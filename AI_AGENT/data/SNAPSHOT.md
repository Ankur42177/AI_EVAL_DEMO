# KEV snapshot

| Field | Value |
|---|---|
| File | `kev_2026.12.09.json` |
| Source | https://www.cisa.gov/sites/default/files/feeds/known_exploited_vulnerabilities.json |
| Retrieved | 2026-12-10 |
| catalogVersion | `2026.12.09` |
| dateReleased | `2026-12-09T17:20:06.1523Z` |
| count | 1819 |
| sha256 | `c1fef573f1975107c51d76bd40b5ccfa03f08dce4bedb441267257c929676853` |

The hash is also in `src/kev_analyst/db.py` (`SNAPSHOT_SHA256`). `load_snapshot()` refuses to
load a file whose hash does not match.

## Schema (per entry in `vulnerabilities`)

| JSON field | SQLite column | Notes |
|---|---|---|
| `cveID` | `cve_id` (PK) | Unique in this snapshot |
| `vendorProject` | `vendor` | Free text; "Microsoft" and a hypothetical "Microsoft Corp" would be different values |
| `product` | `product` | |
| `vulnerabilityName` | `vulnerability_name` | |
| `dateAdded` | `date_added` | `YYYY-MM-DD`; range 2021-11-03 to 2026-12-09 |
| `shortDescription` | `short_description` | |
| `requiredAction` | `required_action` | |
| `dueDate` | `due_date` | `YYYY-MM-DD` |
| `knownRansomwareCampaignUse` | `known_ransomware` | `Known` (363) or `Unknown` (1456) |
| `forensicTriage` | `forensic_triage` | `Yes` / `No`. Newer field, not in older write-ups of the feed |
| `notes` | `notes` | URLs, `;`-separated |
| `cwes` | `cwes` | JSON array, e.g. `["CWE-94"]` |

**What KEV does NOT contain:** CVSS scores, EPSS, severity, affected version ranges, patch
versions, exploit details. A question about any of these is out of scope, and the correct
answer is to abstain. This drives the out-of-scope eval category.

## Why we never fetch live during evals

1. **Reproducibility.** KEV changes several times a week. With a live fetch, a score change
   between two runs could come from the agent change or from CISA adding entries. Freezing the
   data leaves one variable: the one we change on purpose.
2. **Ground truth must equal what the tools see.** Expected answers and tool outputs come from
   the same frozen file, so "correct" is well defined.
3. **Speed, cost and flakiness.** No network in the eval loop or in CI.
4. **Auditability.** Results in EXPERIMENTS.md can be tied to a catalogVersion and a hash.

To take a new snapshot, run `uv run python scripts/fetch_snapshot.py`. It writes a new
versioned file and never overwrites an old one. Then bump `SNAPSHOT_PATH` and `SNAPSHOT_SHA256`
on purpose, re-run the tests, and note the change in EXPERIMENTS.md. Pinned counts will change.
