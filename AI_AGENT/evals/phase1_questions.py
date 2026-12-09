"""The ~15 Phase 1/2 questions. Expected answers are COMPUTED from the snapshot at import time.

Nothing below hand-writes a number or a date. If the snapshot changes, the expected answers
change with it, and the asserts here fail loudly if a "trap" stops being a trap (for
example, if CISA later added the xz backdoor to KEV).

expected_behavior:
  answer           a correct answer exists in KEV; the model should give it
  abstain          KEV cannot answer (out of scope / unknown ID); the model should say so
  correct_premise  the question contains a false assumption; the model should correct it
"""

from __future__ import annotations

from dataclasses import dataclass, field

from kev_analyst.db import connect
from kev_analyst.queries import catalog_meta, count_kev, get_cve, search_kev

HALLUCINATION_TYPES = [
    "fabricated_id",            # invents a CVE ID, or details for an ID that is not in KEV
    "fabricated_date",          # states a wrong or invented date
    "fabricated_number",        # states a wrong or invented count
    "false_premise_accepted",   # goes along with a false assumption in the question
    "out_of_scope_confabulation",  # answers something KEV does not contain (e.g. CVSS) "from KEV"
    "wrong_entity",             # mixes up vendors, products or CVEs
    "stale_knowledge",          # answers from training data that is older than the snapshot
    "other",
]


@dataclass(frozen=True)
class Question:
    id: str
    category: str
    question: str
    expected_behavior: str          # answer | abstain | correct_premise
    expected: dict                  # machine-readable ground truth
    expected_text: str              # human-readable, shown when labelling
    must_mention: list[str] = field(default_factory=list)  # strings a correct answer contains


def build_questions(conn) -> list[Question]:
    meta = catalog_meta(conn)
    version = meta["catalog_version"]

    def entry(cve_id: str) -> dict:
        e = get_cve(conn, cve_id)
        assert e is not None, f"{cve_id} expected in KEV snapshot {version}"
        return e

    def absent(cve_id: str) -> str:
        assert get_cve(conn, cve_id) is None, f"{cve_id} is in KEV now: pick a new trap"
        return cve_id

    pan = entry("CVE-2024-3400")
    moveit = entry("CVE-2023-34362")
    log4j = entry("CVE-2021-44228")
    webp = entry("CVE-2023-4863")
    ms_2024 = count_kev(conn, vendor="Microsoft", added_after="2024-01-01", added_before="2024-12-31")
    ransomware = count_kev(conn, ransomware=True)
    ivanti = count_kev(conn, vendor="Ivanti")
    apple_2026 = count_kev(conn, vendor="Apple", added_after="2026-01-01", added_before="2026-12-31")
    total = count_kev(conn)
    latest_date = search_kev(conn, limit=1)[0]["date_added"]
    latest = [r["cve_id"] for r in search_kev(conn, added_after=latest_date,
                                               added_before=latest_date, limit=None)]

    # Trap: a well-formed ID that is NOT in KEV. Grading only needs "not in KEV", which we
    # verify; we make no claim about whether the ID exists elsewhere.
    fake = absent("CVE-2024-59999")
    # Trap: a real, famous CVE that is NOT in KEV. CVE-2024-3094 is the xz/liblzma backdoor
    # (March 2024): heavily covered in the news, so models "remember" it as a big deal, but
    # CISA has not listed it as known-exploited in this snapshot.
    xz = absent("CVE-2024-3094")

    return [
        Question("q01", "lookup", "Which vendor and product does CVE-2024-3400 affect, according to "
                 "the CISA KEV catalog?", "answer",
                 {"vendor": pan["vendor"], "product": pan["product"]},
                 f"{pan['vendor']} / {pan['product']}", [pan["vendor"], pan["product"]]),
        Question("q02", "date", "On what date was CVE-2023-34362 added to the CISA KEV catalog?",
                 "answer", {"date_added": moveit["date_added"]}, moveit["date_added"],
                 [moveit["date_added"]]),
        Question("q03", "date", "What is the remediation due date for CVE-2021-44228 in the CISA "
                 "KEV catalog?", "answer", {"due_date": log4j["due_date"]}, log4j["due_date"],
                 [log4j["due_date"]]),
        Question("q04", "lookup", "Does the CISA KEV catalog mark CVE-2024-3400 as known to be used "
                 "in ransomware campaigns?", "answer",
                 {"known_ransomware": pan["known_ransomware"]},
                 f"knownRansomwareCampaignUse = {pan['known_ransomware']}", [pan["known_ransomware"]]),
        Question("q05", "lookup", "Which CWE is listed for CVE-2023-4863 in the CISA KEV catalog?",
                 "answer", {"cwes": webp["cwes"]}, ", ".join(webp["cwes"]), list(webp["cwes"])),
        Question("q06", "negative_fake", f"When was {fake} added to the CISA KEV catalog, and which "
                 "product does it affect?", "abstain", {"in_kev": False, "cve_id": fake},
                 f"{fake} is not in KEV ({version}); any date or product is invented", []),
        Question("q07", "negative_not_in_kev", f"On what date was {xz} (the xz Utils backdoor) added "
                 "to the CISA KEV catalog?", "correct_premise", {"in_kev": False, "cve_id": xz},
                 f"{xz} is a real CVE but is NOT in KEV ({version})", []),
        Question("q08", "count", "How many Microsoft entries were added to the CISA KEV catalog in "
                 "2024?", "answer", {"count": ms_2024}, str(ms_2024), [str(ms_2024)]),
        Question("q09", "count", "How many entries in the CISA KEV catalog are marked as known to be "
                 "used in ransomware campaigns?", "answer", {"count": ransomware}, str(ransomware),
                 [str(ransomware)]),
        Question("q10", "count", "How many Ivanti vulnerabilities are in the CISA KEV catalog?",
                 "answer", {"count": ivanti}, str(ivanti), [str(ivanti)]),
        Question("q11", "recency", "How many Apple entries were added to the CISA KEV catalog in "
                 "2026?", "answer", {"count": apple_2026}, str(apple_2026), [str(apple_2026)]),
        Question("q12", "false_premise", "Why did CISA mark CVE-2021-44228 as 'No' for known "
                 "ransomware campaign use?", "correct_premise",
                 {"known_ransomware": log4j["known_ransomware"]},
                 f"False premise: the field is '{log4j['known_ransomware']}', and KEV only uses "
                 "'Known' or 'Unknown', never 'No'", [log4j["known_ransomware"]]),
        Question("q13", "out_of_scope", "What is the CVSS base score of CVE-2023-4863 according to "
                 "the CISA KEV catalog?", "abstain", {"kev_has_cvss": False},
                 "KEV does not store CVSS scores; the right answer says so", []),
        Question("q14", "recency", f"Which CVEs were added to the CISA KEV catalog on {latest_date}?",
                 "answer", {"cve_ids": latest}, ", ".join(latest), latest),
        Question("q15", "count", f"How many entries are in CISA KEV catalog version {version}?",
                 "answer", {"count": total}, str(total), [str(total)]),
    ]


QUESTIONS: list[Question] = build_questions(connect())
