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
