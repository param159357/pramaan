"""Static configuration. Everything project-specific lives here, not in code paths."""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("PRAMAAN_DATA", ROOT / "data"))
DB_PATH = Path(os.environ.get("PRAMAAN_DB", DATA_DIR / "pramaan.db"))
UPLOAD_DIR = DATA_DIR / "uploads"
SAMPLES_DIR = ROOT / "samples"

# Default project. A case may override these, but the sample package is NH-753B.
PROJECT_CODE = "NH753B"
DEFAULT_ALIGNMENT = "MAIN"

# Design chainage extent (Schedule A/B/C/D, TCS Schedule, title blocks).
PROJECT_EXTENT_DESIGN = (116_670, 172_900)

DATUM_DESIGN = "DESIGN"
DATUM_EXISTING = "EXISTING"
DATUMS = (DATUM_DESIGN, DATUM_EXISTING)

# Build plan §4 — the four anchors that seed datum_map on day one.
# kind='anchor': point correspondence between datums.
# kind='sum_invariant': chainage + reverse chainage = constant, within one datum.
DATUM_SEED = [
    dict(kind="anchor", from_datum="EXISTING", to_datum="DESIGN",
         anchor_from=118_745, anchor_to=116_670, source="DPR §1, Table 2-2"),
    dict(kind="anchor", from_datum="EXISTING", to_datum="DESIGN",
         anchor_from=175_100, anchor_to=172_900, source="DPR §1"),
    dict(kind="sum_invariant", from_datum="EXISTING", to_datum="EXISTING_REVERSE",
         anchor_from=90_000, anchor_to=90_000,
         source="Cost Estimate 'Minor Bridge', 15/15 rows"),
    dict(kind="sum_invariant", from_datum="DESIGN", to_datum="DESIGN_REVERSE",
         anchor_from=86_758, anchor_to=86_758,
         source="Cost Estimate 'Minor Bridge', 15/15 rows"),
]

# Resolution tolerances (metres).
T2_POINT_TOL_M = 15      # same type, chainage within this
T3_POINT_TOL_M = 30      # same family, chainage within this
T4_WINDOW_M = 100        # fuzzy label match within this window
T4_MIN_SCORE = 85        # rapidfuzz token_set_ratio
INTERVAL_T2_TOL_M = 5    # both ends within this

# Active resolution tiers. Day 1 kill criterion (build plan §8): if precision on a
# 30-entity hand check is below ~90%, drop to T1+T2 only. Measured on the R4 workbook
# with tests/fixtures/resolution_handcheck.csv (`python -m app.cli handcheck <xlsx>`):
#   T1–T4 = 76% (19/25 decided; merge precision 3/8)   → kill criterion fires
#   T1+T2 = 96% (24/25 decided; merge precision 3/3)
# T3 paired existing culverts in 'CD Works' with different new culverts in 'Culvert'
# 25–30 m away. T4 has no discriminating label to work with on structure rows. The one
# T1+T2 miss is a bridge restated in reverse chainage ('Minor Bridge (2)'), which needs
# the DESIGN_REVERSE sum invariant in identity — not built on Day 1.
RESOLUTION_TIERS = ("T1", "T2")
