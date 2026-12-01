import os
import tempfile
from pathlib import Path

# Never let a test touch the real data/ directory: point config at a temp dir before import.
_TMP = Path(tempfile.mkdtemp(prefix="pramaan_test_"))
os.environ.setdefault("PRAMAAN_DATA", str(_TMP))

import pytest  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SAMPLE_XLSX = ROOT / "samples" / "Cost Estimate - Road works (R4) (15.09.2026).xlsx"


@pytest.fixture(scope="session")
def sample_xlsx() -> Path:
    if not SAMPLE_XLSX.exists():
        pytest.skip("sample workbook not present (samples/ is gitignored)")
    return SAMPLE_XLSX


DRAWING_FILES = [
    "Curve Reports NH-753B.xlsx",
    "NH 753B - Plan & Profile.pdf",
    "Netrang Road Furniture Drawing.pdf",
]


@pytest.fixture(scope="session")
def drawings_case(tmp_path_factory):
    """Curve Report + Plan & Profile + Road Furniture uploaded through the HTTP app (Day 3, Day 4)."""
    from fastapi.testclient import TestClient
    from app import db
    from app.main import create_app
    paths = [ROOT / "samples" / f for f in DRAWING_FILES]
    if not all(p.exists() for p in paths):
        pytest.skip("Day 3 sample documents not present")
    dbp = tmp_path_factory.mktemp("day3") / "pramaan.db"
    client = TestClient(create_app(dbp))
    r = client.post("/cases", data={"name": "NH-753B Day 3"}, follow_redirects=False)
    case_url = r.headers["location"]
    handles = [open(p, "rb") for p in paths]
    try:
        r = client.post(f"{case_url}/upload", files=[("files", (p.name, h)) for p, h in zip(paths, handles)],
                        follow_redirects=False)
    finally:
        for h in handles:
            h.close()
    assert r.status_code == 303, r.text[:500]
    con = db.connect(dbp)
    docs = {d["filename"]: d for d in con.execute("SELECT * FROM documents")}
    return client, case_url.rsplit("/", 1)[-1], con, docs


COST_FILES = [
    "Cost Estimate - Road works (R4) (15.09.2026).xlsx",
    "TCS Schedule NH-753B (02-09-2026).pdf",
]


@pytest.fixture(scope="session")
def cost_case(tmp_path_factory):
    """The cost estimate and the issued TCS Schedule uploaded through the HTTP app (Day 5)."""
    from fastapi.testclient import TestClient
    from app import db
    from app.main import create_app
    paths = [ROOT / "samples" / f for f in COST_FILES]
    if not all(p.exists() for p in paths):
        pytest.skip("Day 5 sample documents not present")
    dbp = tmp_path_factory.mktemp("day5") / "pramaan.db"
    client = TestClient(create_app(dbp))
    r = client.post("/cases", data={"name": "NH-753B Day 5"}, follow_redirects=False)
    case_url = r.headers["location"]
    handles = [open(p, "rb") for p in paths]
    try:
        r = client.post(f"{case_url}/upload", files=[("files", (p.name, h)) for p, h in zip(paths, handles)],
                        follow_redirects=False)
    finally:
        for h in handles:
            h.close()
    assert r.status_code == 303, r.text[:500]
    return client, case_url.rsplit("/", 1)[-1], db.connect(dbp)
