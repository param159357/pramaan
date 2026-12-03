"""Read models for the seven screens. Every figure here is read from the case's own tables.

Nothing in this module invents or rounds a number for display beyond what the check stored.
"""
from __future__ import annotations

import json
import re
import threading
import time
from collections import Counter, defaultdict
from functools import lru_cache
from pathlib import Path

from app.observe.queue import PRIORITY_RANK, verify_queue

SEVERITIES = ("CRITICAL", "MAJOR", "MINOR", "ADVISORY")
FAMILIES = {"reconciliation": "Reconciliation (R)", "technical": "Technical (T)", "internal": "Internal (A/C/I)",
            "completeness": "Completeness", "template": "Template (TPL)", "geometric": "Geometric"}
DECISIONS = {"accept": "Accepted", "reject": "Rejected", "ask": "Asked consultant"}


# ---------------------------------------------------------------- reviews (Accept / Reject / Ask consultant)

def reviews(con, case_id: str) -> dict[str, dict]:
    return {r["obs_id"]: dict(r) for r in con.execute(
        "SELECT obs_id, decision, note, decided_at FROM reviews WHERE case_id=?", (case_id,))}


def set_review(con, case_id: str, obs_id: str, decision: str | None, note: str | None) -> None:
    if decision in (None, "", "clear"):
        con.execute("DELETE FROM reviews WHERE case_id=? AND obs_id=?", (case_id, obs_id))
    else:
        if decision not in DECISIONS:
            raise ValueError(decision)
        con.execute("INSERT INTO reviews(case_id, obs_id, decision, note, decided_at) VALUES (?,?,?,?,datetime('now'))"
                    " ON CONFLICT(case_id, obs_id) DO UPDATE SET decision=excluded.decision, note=excluded.note,"
                    " decided_at=excluded.decided_at", (case_id, obs_id, decision, (note or "").strip() or None))
    con.commit()


# ---------------------------------------------------------------- findings list

def _docs_of(o) -> list[str]:
    ev = json.loads(o["evidence"] or "[]")
    docs = list(dict.fromkeys(e.get("doc") or e.get("doc_id") for e in ev if e.get("doc") or e.get("doc_id")))
    if not docs and " — " in (o["title"] or ""):
        tail = o["title"].rsplit(" — ", 1)[1]
        docs = [tail.split(" · ")[0].strip()]
    return docs


def findings(con, case_id: str) -> list[dict]:
    """Every finding in verify-first order, with the documents it cites and its review state."""
    rv = reviews(con, case_id)
    out = []
    for i in verify_queue(con, case_id):
        o = i["o"]
        ev = json.loads(o["evidence"] or "[]")
        out.append(dict(i, docs=_docs_of(o), n_ev=len(ev), review=rv.get(o["obs_id"]),
                        severity=o["severity"] or ("ADVISORY" if o["priority"] == "INFO" else o["priority"])))
    return out


def neighbours(items: list[dict], obs_id: str) -> tuple[dict | None, dict | None, int]:
    ids = [i["o"]["obs_id"] for i in items]
    if obs_id not in ids:
        return None, None, 0
    k = ids.index(obs_id)
    return (items[k - 1] if k > 0 else None), (items[k + 1] if k + 1 < len(items) else None), k + 1


# ---------------------------------------------------------------- self-verification

SELF_LABELS = {
    "P-01": "Profile re-derived from the Curve Report (VCR)", "P-02": "Horizontal radius against R_min",
    "P-03": "Vertical curve K against K_min", "P-04": "Grade continuity between PVIs",
    "P-05": "Drawing HIP vs Curve Report", "P-06": "Drawing vs drawing", "P-07": "Schedule B vs TCS Schedule",
    "P-08": "Cost Estimate RECAP vs PATSC slide", "P-09": "Quantity × rate = amount",
    "P-10": "Road-sign subtotals", "P-11": "Chainage + reverse chainage invariant",
    "P-12": "KMZ alignment length vs chainage span", "P-13": "TCS interval contiguity",
    "P-14": "Gradients within limiting gradient", "P-15": "Measurement → abstract → RA carry",
    "P-16": "Divided-carriageway profile vs VCR", "RL-01": "Rule library vs consultant's stated minimums",
    "P-17": "Superelevation ≤ IRC:SP:84 maximum",
}


def _figure(o, d: dict) -> str:
    """The one number a passing check stands on, from its stored detail, else from its title."""
    cid, t = o["check_id"], o["title"] or ""
    if cid == "P-01" and "stations" in d:
        return f"{d['stations']:,} stations · max {d['max_abs_mm']:.1f} mm"
    if cid == "P-12" and "difference_pct" in d:
        return f"{d['length_sphere_m']:,.0f} m vs {d['chainage_span_m']:,} m · {abs(d['difference_pct']):.3f}%"
    if cid == "P-13" and "segments" in d:
        return f"{d['segments']} segments · {len(d.get('gaps', []))} gaps · {len(d.get('overlaps', []))} overlaps"
    if cid == "P-15" and "rows_checked" in d:
        return f"{d['rows_checked']} rows · {d['items']}/{d['items']} items"
    if cid == "P-16" and "sheets" in d:
        return f"{len(d['sheets'])} sheets · departs only at {len(d.get('flyovers', []))} flyovers"
    if cid == "P-06" and "repeated" in d:
        return f"{d['repeated']}/{d['repeated']} repeated blocks"
    if cid == "P-04" and "intervals" in d:
        return f"{d['intervals']}/{d['intervals']} grades"
    if cid == "RL-01":
        m = re.findall(r"(K_min|R_min) (\d+)/(\d+)", t)
        if m:
            return " · ".join(f"{k} {a}/{b}" for k, a, b in m)
    m = re.search(r"(\d[\d,]*) of (\d[\d,]*)", t)
    if m:
        return f"{m.group(1)}/{m.group(2)}"
    m = re.search(r"(\d[\d,]*)/(\d[\d,]*)", t)
    if m:
        return f"{m.group(1)}/{m.group(2)}"
    m = re.search(r"all (\d[\d,]*) (?:crests and (\d+) sags)?", t)
    if m:
        n = int(m.group(1).replace(",", "")) + int(m.group(2) or 0)
        return f"{n}/{n}"
    m = re.search(r"all (\d[\d,]*)", t)
    if m:
        return f"{m.group(1)}/{m.group(1)}"
    return ""


def _check_order(cid: str) -> tuple:
    p, _, n = cid.partition("-")
    return ({"P": 0, "RL": 1}.get(p, 2), p, int(n) if n.isdigit() else 0)


def self_verification(con, case_id: str) -> dict:
    rows = con.execute("SELECT * FROM observations WHERE case_id=? AND status='pass'", (case_id,)).fetchall()
    selfs, other = [], defaultdict(list)
    for o in rows:
        d = json.loads(o["detail"] or "{}")
        if o["check_id"].startswith(("P-", "RL-")):
            selfs.append(dict(o=o, figure=_figure(o, d), label=SELF_LABELS.get(o["check_id"], ""),
                              source=(o["title"].rsplit(" — ", 1)[1] if " — " in o["title"] else "")))
        else:
            other[o["check_id"]].append(o)
    selfs.sort(key=lambda r: (_check_order(r["o"]["check_id"]), r["o"]["title"]))
    arith = []
    for cid in sorted(other, key=_check_order):
        obs = other[cid]
        arith.append(dict(check_id=cid, n=len(obs), example=sorted(obs, key=lambda o: o["title"])[0]))
    return dict(selfs=selfs, ids=sorted({r["o"]["check_id"] for r in selfs}, key=_check_order), arith=arith,
                n_pass=len(rows))


# ---------------------------------------------------------------- Excel cell grid

@lru_cache(maxsize=4)
def _workbook(path: str, mtime: int, formulas: bool):
    from openpyxl import load_workbook
    return load_workbook(path, read_only=True, data_only=not formulas)


def _col(n: int) -> str:
    from openpyxl.utils import get_column_letter
    return get_column_letter(n)


def _fmt_cell(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float):  # as Excel would show a general-format number: no grouping, ≤ 3 decimals
        return (f"{v:.3f}".rstrip("0").rstrip(".") or "0") if abs(v) < 1e15 else str(v)
    return str(v)


def cell_grid(con, doc: dict, sheet: str, cell: str, rows_around: int = 9, cols_around: int = 4) -> dict:
    """A window of the sheet around one cell, with the table's header rows pinned above it."""
    from openpyxl.utils import column_index_from_string
    m = re.fullmatch(r"([A-Z]+)(\d+)", (cell or "").upper())
    if not m:
        raise ValueError(f"not a cell reference: {cell!r}")
    tc, tr = column_index_from_string(m.group(1)), int(m.group(2))
    path = str(Path(doc["path"]))
    mt = Path(path).stat().st_mtime_ns
    wv, wf = _workbook(path, mt, False), _workbook(path, mt, True)
    if sheet not in wv.sheetnames:
        raise KeyError(sheet)
    ws, wsf = wv[sheet], wf[sheet]
    c0, c1 = max(1, tc - cols_around), tc + cols_around
    r0, r1 = max(1, tr - rows_around), tr + rows_around
    header_rows: list[int] = []
    a = con.execute("SELECT table_id FROM assertions WHERE doc_id=? AND sheet=? AND cell=? AND table_id IS NOT NULL"
                    " LIMIT 1", (doc["doc_id"], sheet, cell)).fetchone()
    if a:
        t = con.execute("SELECT header_rows FROM sheet_tables WHERE table_id=?", (a["table_id"],)).fetchone()
        if t and t["header_rows"]:
            header_rows = [h for h in json.loads(t["header_rows"]) if h < r0][:4]

    def read(sh, rr):
        out = {}
        for r in rr:
            for row in sh.iter_rows(min_row=r[0], max_row=r[1], min_col=c0, max_col=c1):
                for c in row:
                    if hasattr(c, "row") and c.row is not None:
                        out[(c.row, c.column)] = c.value
        return out

    spans = [(h, h) for h in header_rows] + [(r0, r1)]
    vals, forms = read(ws, spans), read(wsf, [(tr, tr)])
    cols = [(i, _col(i)) for i in range(c0, c1 + 1)]
    body = lambda rs: [dict(n=r, cells=[dict(v=_fmt_cell(vals.get((r, c))), num=isinstance(vals.get((r, c)), (int, float)),
                                             hit=(r == tr and c == tc), col=(c == tc), row=(r == tr)) for c, _ in cols])
                       for r in rs]
    f = forms.get((tr, tc))
    return dict(sheet=sheet, cell=cell.upper(), cols=cols, head=body(header_rows), rows=body(range(r0, r1 + 1)),
                value=_fmt_cell(vals.get((tr, tc))), formula=f if isinstance(f, str) and f.startswith("=") else None,
                gap=bool(header_rows) and header_rows[-1] < r0 - 1)


# ---------------------------------------------------------------- superelevation peers (DEMO 3)

def superelevation_table(con, case_id: str) -> list[dict]:
    """Every radius/design-speed group drawn more than once, with the e% each member carries."""
    from app.rules.geometric import e_peer_groups
    from app.validate.data import doc_labels
    from app.validate.drawings import _hips, ch_dec
    labels = doc_labels(con, case_id)
    hips = _hips(con, case_id, labels)
    union: dict[str, dict] = {}
    for d in sorted(hips, key=lambda d: labels[d]):
        for st, h in hips[d].items():
            union.setdefault(st, h)
    items = []
    for st, h in union.items():
        try:
            r = float(h["radius_m"][0]["value_norm"])
            v = int(float(h["design_speed_kmph"][0]["value_norm"]))
            e = h["superelevation_pct"][0]["value_norm"]
        except (KeyError, IndexError, TypeError, ValueError):
            continue
        if r and v and e:
            items.append(dict(station=ch_dec(st), label=st, radius=r, speed=v, e=e, ref=h))
    rmin = {}
    for it in items:
        rmin[it["speed"]] = min(rmin.get(it["speed"], 1e9), it["radius"])
    out = []
    for g in e_peer_groups(items):
        if len(g["members"]) < 2:
            continue
        by = sorted(g["by_e"].items(), key=lambda t: -len(t[1]))
        majority = by[0][0]
        numeric = all(re.fullmatch(r"[\d.]+", e) for e in g["by_e"])
        members = []
        for e, ms in g["by_e"].items():
            for m in ms:
                a = m["ref"]["superelevation_pct"][0]
                members.append(dict(label=m["label"], station=m["station"], e=e, odd=(e != majority and not g["consistent"] and numeric),
                                    doc_id=a.get("doc_id"), page_no=a.get("page_no"), bbox=a.get("bbox")))
        members.sort(key=lambda m: m["station"])
        out.append(dict(radius=g["radius"], speed=g["speed"], n=len(g["members"]), consistent=g["consistent"],
                        counts=[(e, len(ms)) for e, ms in by], members=members, e_formula=g["e_formula"],
                        project_min=rmin.get(g["speed"]) == g["radius"], numeric=numeric))
    out.sort(key=lambda g: (g["speed"], g["radius"]))
    return out


# ---------------------------------------------------------------- upload → pipeline job, with live counts

class Job:
    def __init__(self, case_id: str, files: list[Path]):
        self.case_id, self.started, self.finished = case_id, time.time(), None
        self.docs = [dict(name=f.name, path=f, status="queued", secs=None, stats={}) for f in files]
        self.stage, self.error, self.observations = "queued", None, None

    @property
    def pages_read(self) -> int:
        """Pages through the reader so far, counted live inside the document being read."""
        return sum(d.get("page", 0) for d in self.docs)

    @property
    def elapsed(self) -> float:
        return (self.finished or time.time()) - self.started


JOBS: dict[str, Job] = {}


def run_job(db_path: Path, job: Job) -> None:
    from app import db
    from app.model import store
    from app.ingest import progress
    con = db.connect(db_path)
    try:
        for d in job.docs:
            d["status"], t0 = "reading", time.time()
            progress.listen(lambda n, total, d=d: d.update(page=n, of=total))
            job.stage = f"Reading {d['name']}"
            doc_id = store.add_document(con, job.case_id, d["path"], d["name"])
            try:
                d["stats"] = store.ingest_document(con, job.case_id, doc_id, validate=False)
                d["status"] = "done"
            except Exception as exc:  # recorded on the document row and shown; the rest still run
                d["status"], d["error"] = "failed", repr(exc)[:300]
            d["secs"] = time.time() - t0
        progress.listen(None)
        job.stage = "Running checks"
        from app.validate.run import run_all
        job.observations = run_all(con, job.case_id)
        job.stage = "done"
    except Exception as exc:
        job.error, job.stage = repr(exc)[:500], "failed"
    finally:
        job.finished = time.time()
        con.close()


def start_job(db_path: Path, case_id: str, files: list[Path]) -> Job:
    job = Job(case_id, files)
    JOBS[case_id] = job
    threading.Thread(target=run_job, args=(db_path, job), daemon=True).start()
    return job


def live_counts(con, case_id: str) -> dict:
    """What has been read so far, straight from the tables (each document commits when it finishes)."""
    pages = dict(con.execute("SELECT p.kind, COUNT(*) FROM pages p JOIN documents d ON d.doc_id=p.doc_id"
                             " WHERE d.case_id=? GROUP BY p.kind", (case_id,)).fetchall())
    sheets = con.execute("SELECT COUNT(*) n, COALESCE(SUM(s.loaded),0) l FROM sheets s JOIN documents d"
                         " ON d.doc_id=s.doc_id WHERE d.case_id=?", (case_id,)).fetchone()
    return dict(pages=sum(v for k, v in pages.items() if k != "slide"), slides=pages.get("slide", 0),
                sheets=sheets["n"], sheets_loaded=sheets["l"],
                assertions=con.execute("SELECT COUNT(*) FROM assertions WHERE case_id=?", (case_id,)).fetchone()[0],
                tables=con.execute("SELECT COUNT(*) FROM sheet_tables t JOIN documents d ON d.doc_id=t.doc_id"
                                   " WHERE d.case_id=?", (case_id,)).fetchone()[0],
                observations=dict(con.execute("SELECT status, COUNT(*) FROM observations WHERE case_id=?"
                                              " GROUP BY status", (case_id,)).fetchall()))


def severity_counts(items: list[dict]) -> dict:
    c = Counter(i["severity"] for i in items)
    return {s: c.get(s, 0) for s in SEVERITIES}


def by_rank(sev: str) -> int:
    return PRIORITY_RANK.get("INFO" if sev == "ADVISORY" else sev, 9)
