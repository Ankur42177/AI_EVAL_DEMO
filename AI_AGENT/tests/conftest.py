import pytest

from kev_analyst.db import build_db, connect, load_snapshot


def _entry(cve, vendor, product, name, added, desc="", ransomware="Unknown"):
    return {
        "cveID": cve,
        "vendorProject": vendor,
        "product": product,
        "vulnerabilityName": name,
        "dateAdded": added,
        "shortDescription": desc,
        "requiredAction": "Apply updates.",
        "dueDate": "2030-01-01",
        "knownRansomwareCampaignUse": ransomware,
        "forensicTriage": "No",
        "notes": "",
        "cwes": ["CWE-79"],
    }


TINY = {
    "catalogVersion": "test.0",
    "dateReleased": "2024-12-31T00:00:00Z",
    "count": 5,
    "vulnerabilities": [
        _entry("CVE-2024-0001", "Microsoft", "Exchange Server", "Exchange RCE", "2024-01-01",
               "Remote code execution in Exchange.", "Known"),
        _entry("CVE-2024-0002", "Microsoft", "Windows", "Windows Privilege Escalation",
               "2024-12-31", "Local privilege escalation."),
        _entry("CVE-2023-9999", "Microsoft", "Windows", "Windows SmartScreen Bypass",
               "2023-12-31", "Security feature bypass."),
        _entry("CVE-2024-0003", "Microsoft Corp", "Office", "Office Spoofing", "2024-06-01",
               "Spoofing via crafted document."),
        _entry("CVE-2024-12345", "Ivanti", "Connect Secure", "Ivanti Auth Bypass", "2024-01-01",
               "Authentication bypass enabling remote code execution.", "Known"),
    ],
}


@pytest.fixture(scope="session")
def tiny_conn(tmp_path_factory):
    """A hand-made 5-row DB where every expected answer is obvious by inspection."""
    path = tmp_path_factory.mktemp("db") / "tiny.db"
    build_db(TINY, path)
    return connect(path)


@pytest.fixture(scope="session")
def snapshot():
    return load_snapshot()


@pytest.fixture(scope="session")
def real_conn(snapshot, tmp_path_factory):
    path = tmp_path_factory.mktemp("db") / "kev.db"
    build_db(snapshot, path)
    return connect(path)


@pytest.fixture(autouse=True)
def _online_eval_sandbox(tmp_path, monkeypatch):
    """Online eval (Phase 7) samples live /ask answers into runs/online/. Tests must never
    write there: point it at a temp dir. Tests that exercise it set ONLINE_EVAL_RATE=1."""
    monkeypatch.setenv("ONLINE_EVAL_DIR", str(tmp_path / "online"))
    monkeypatch.setenv("ONLINE_EVAL_RATE", "0")
