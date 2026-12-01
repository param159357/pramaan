"""Mutation harness — both suites, scored separately, written to docs/METRICS.md.

    python -m harness.mutate.run                 # full run (about 10 minutes), writes docs/METRICS.md
    python -m harness.mutate.run --only M10 M11  # a subset, printed only
    python -m harness.mutate.run --suite logic   # one suite

1. Baseline: the sample documents in BASELINE_FILES are ingested into a fresh case and every
   check runs. Its observations are the reference.
2. E2E: for each mutation, the baseline database is copied, the target document is replaced by the
   mutated file, and that document is ingested again from the file — the whole reader, resolution
   and every check.
3. Logic-only: the baseline database is copied, the same value is written into the assertions
   that carry it, and every check runs again. No reader is involved.
4. Null controls: each file type is round-tripped through the E2E mutator with no change. Nothing
   may move.

Recall is reported per suite. The gap between them is the extraction debt.
"""
from __future__ import annotations

import argparse
import hashlib
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from app import config, db
from app.model import store
from app.validate.run import run_all

from harness.mutate import apply
from harness.mutate.catalogue import BASELINE_FILES, CATALOGUE, NULL_CONTROLS, Cell, Mutation

CASE = "metrics"
OUT = config.ROOT / "docs" / "METRICS.md"


@dataclass
class Baseline:
    db_path: Path
    docs: dict[str, str]          # filename → doc_id
    paths: dict[str, Path]        # filename → baseline copy of the source
    obs: list[dict]
    seconds: float
    case_id: str = CASE


@dataclass
class Result:
    m: Mutation
    suite: str
    detected: bool = False
    new: list[str] = field(default_factory=list)          # titles of new target-check findings
    collateral: list[str] = field(default_factory=list)   # other checks whose observations moved
    moved: int = 0                                        # every observation that moved
    injected: int | None = None                           # logic: assertions rewritten
    seconds: float = 0.0
    error: str | None = None


def observations(con, case_id: str = CASE) -> list[dict]:
    return [dict(o) for o in con.execute("SELECT * FROM observations WHERE case_id=? ORDER BY obs_id", (case_id,))]


def _sig(o: dict) -> tuple:
    return (o["obs_id"], o["status"], o["summary"], o["detail"])


def compare(base: list[dict], mut: list[dict], check: str) -> tuple[bool, list[str], list[str], int]:
    b, m = {_sig(o) for o in base}, {_sig(o) for o in mut}
    new = [o for o in mut if _sig(o) not in b]
    gone = [o for o in base if _sig(o) not in m]
    hits = [o["title"] for o in new if o["check_id"] == check and o["status"] == "finding"]
    other = sorted({o["check_id"] for o in new + gone if o["check_id"] != check})
    return bool(hits), hits, other, len(new) + len(gone)


def _copy_db(src: Path, dest: Path) -> sqlite3.Connection:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        dest.unlink()
    s, d = sqlite3.connect(src), sqlite3.connect(dest)
    s.backup(d)
    s.close()
    d.close()
    return db.connect(dest)


def from_case(db_path: Path, case_id: str) -> Baseline:
    """A baseline over an existing case (its documents must still be on disk)."""
    con = db.connect(db_path)
    docs = {d["filename"]: d["doc_id"] for d in con.execute("SELECT * FROM documents WHERE case_id=?", (case_id,))}
    paths = {d["filename"]: Path(d["path"]) for d in con.execute("SELECT * FROM documents WHERE case_id=?", (case_id,))}
    obs = observations(con, case_id)
    con.close()
    return Baseline(Path(db_path), docs, paths, obs, 0.0, case_id)


def build_baseline(work: Path, samples: Path) -> Baseline:
    t0 = time.time()
    base_dir = work / "base"
    base_dir.mkdir(parents=True, exist_ok=True)
    dbp = work / "baseline.db"
    db.init_db(dbp)
    con = db.connect(dbp)
    store.create_case(con, "Metrics baseline", case_id=CASE)
    docs, paths = {}, {}
    for i, fn in enumerate(BASELINE_FILES):
        p = apply.copy_file(samples / fn, base_dir / fn)
        docs[fn] = store.add_document(con, CASE, p, fn)
        paths[fn] = p
        store.ingest_document(con, CASE, docs[fn], validate=(i == len(BASELINE_FILES) - 1))
    obs = observations(con)
    con.close()
    return Baseline(dbp, docs, paths, obs, time.time() - t0)


def run_e2e(base: Baseline, m: Mutation, work: Path) -> Result:
    r = Result(m, "e2e")
    t0 = time.time()
    try:
        mdir = work / "e2e" / m.id
        mdir.mkdir(parents=True, exist_ok=True)
        src = base.paths[m.file]
        mutated = apply.mutate_file(m, src, mdir / m.file)
        con = _copy_db(base.db_path, work / "e2e" / f"{m.id}.db")
        doc_id = base.docs[m.file]
        con.execute("UPDATE documents SET path=? WHERE doc_id=?", (str(mutated), doc_id))
        con.commit()
        store.ingest_document(con, base.case_id, doc_id, validate=True)
        r.detected, r.new, r.collateral, r.moved = compare(base.obs, observations(con, base.case_id), m.check)
        con.close()
    except Exception as exc:          # a mutation the pipeline cannot take is a recorded miss, not a crash
        r.error = f"{type(exc).__name__}: {exc}"[:200]
    r.seconds = time.time() - t0
    return r


def run_logic(base: Baseline, m: Mutation, work: Path) -> Result:
    r = Result(m, "logic")
    t0 = time.time()
    try:
        con = _copy_db(base.db_path, work / "logic" / f"{m.id}.db")
        r.injected = apply.inject(con, base.case_id, m, base.docs[m.file], base.paths[m.file])
        run_all(con, base.case_id)
        r.detected, r.new, r.collateral, r.moved = compare(base.obs, observations(con, base.case_id), m.check)
        con.close()
    except Exception as exc:
        r.error = f"{type(exc).__name__}: {exc}"[:200]
    r.seconds = time.time() - t0
    return r


def determinism(base: Baseline, work: Path) -> dict:
    """Every check run twice more on the baseline: the observation rows must be byte-identical."""
    con = _copy_db(base.db_path, work / "determinism.db")
    runs = []
    for _ in range(2):
        run_all(con, base.case_id)
        runs.append([tuple(o.values()) for o in observations(con, base.case_id)])
    con.close()
    same = runs[0] == runs[1] == [tuple(o.values()) for o in base.obs]
    return dict(identical=same, observations=len(base.obs))


# ---- report -------------------------------------------------------------------

def _yn(r: Result | None) -> str:
    if r is None:
        return "—"
    if r.error:
        return "error"
    return "**detected**" if r.detected else "missed"


def _git() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                              cwd=config.ROOT, timeout=10).stdout.strip() or "unknown"
    except Exception:
        return "unknown"


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()[:12]


def report(base: Baseline, e2e: list[Result], logic: list[Result], nulls: list[Result], det: dict,
           samples: Path, total_s: float) -> str:
    by = lambda rs: {r.m.id: r for r in rs}
    E, L = by(e2e), by(logic)
    n = len(CATALOGUE)
    ne, nl = sum(r.detected for r in e2e), sum(r.detected for r in logic)
    counts: dict[str, int] = {}
    for o in base.obs:
        counts[o["status"]] = counts.get(o["status"], 0) + 1
    gap = [m for m in CATALOGUE if L.get(m.id) and L[m.id].detected and not (E.get(m.id) and E[m.id].detected)]
    lines = [
        "# PRAMAAN — Metrics",
        "",
        f"Generated by `python -m harness.mutate.run` on {datetime.now():%d %b %Y %H:%M}, commit `{_git()}`, "
        f"in {total_s / 60:.1f} minutes. Do not edit by hand: re-run the command.",
        "",
        "The harness plants one known defect at a time in the real sample documents and asks whether the check "
        "built to find it reports it. Two suites run from one catalogue (`harness/mutate/catalogue.py`):",
        "",
        "- **E2E** — the source file is edited (a workbook cell, a span of PDF text) and the case is re-ingested "
        "from that file: reader, resolution and every check.",
        "- **Logic-only** — the same value is written straight into the stored assertions and every check runs. "
        "No reader is involved.",
        "",
        "A mutation is **detected** when its target check emits a finding the baseline does not have. The gap "
        "between the suites is the **extraction debt**: the check works, the reader did not deliver the value.",
        "",
        "## Recall",
        "",
        "| Suite | Detected | Recall |",
        "|---|---:|---:|",
        f"| E2E (from the file) | {ne} of {n} | {ne / n:.0%} |",
        f"| Logic-only (from the assertions) | {nl} of {n} | {nl / n:.0%} |",
        f"| Extraction debt (logic detected, E2E missed) | {len(gap)} | |",
        "",
        "## Per mutation",
        "",
        "| ID | Document | Target | Planted defect | Check | E2E | Logic | Other checks moved (E2E) |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for m in CATALOGUE:
        tgt = f"`{m.target.sheet.strip()}!{m.target.cell}`" if isinstance(m.target, Cell) else \
            f"p{m.target.page} `{m.target.text}`"
        e = E.get(m.id)
        lines.append(f"| {m.id} | {m.file} | {tgt} {m.old} → {m.new} | {m.defect} | {m.check} | {_yn(e)} | "
                     f"{_yn(L.get(m.id))} | {', '.join(e.collateral) if e and e.collateral else '—'} |")
    errs = [r for r in e2e + logic if r.error]
    if errs:
        lines += ["", "Errors:", ""] + [f"- {r.m.id} {r.suite}: {r.error}" for r in errs]
    if gap:
        lines += ["", "### Extraction debt", ""] + [
            f"- **{m.id}** ({m.file}): the logic suite detects it, the file does not reach the check. "
            + (f"E2E error: {E[m.id].error}" if E.get(m.id) and E[m.id].error else "") for m in gap]
    lines += [
        "",
        "## Null controls",
        "",
        "Each file type round-tripped through the E2E mutator with no change. Any observation that moves "
        "is a harness defect, not a detection.",
        "",
        "| ID | Document | Round trip | Observations moved |",
        "|---|---|---|---:|",
    ]
    for r in nulls:
        lines.append(f"| {r.m.id} | {r.m.file} | {r.m.defect} | {'error: ' + r.error if r.error else r.moved} |")
    lines += [
        "",
        "## Determinism",
        "",
        f"Every check run twice more on the baseline database: observation rows "
        f"{'**identical**' if det['identical'] else '**DIFFER**'} across all three runs "
        f"({det['observations']} observations).",
        "",
        "## Baseline",
        "",
        f"{len(BASELINE_FILES)} documents ingested in {base.seconds:.0f} s: "
        f"{counts.get('finding', 0)} findings, {counts.get('pass', 0)} passing checks, "
        f"{counts.get('unevaluable', 0)} not evaluable.",
        "",
        "| Document | SHA-256 |",
        "|---|---|",
    ] + [f"| {fn} | `{_sha(samples / fn)}…` |" for fn in BASELINE_FILES] + [
        "",
        "## Reproduce",
        "",
        "```",
        ".venv\\Scripts\\python -m harness.mutate.run",
        "```",
        "",
        "Needs the sample package in `samples/` (gitignored). Each mutation runs on its own copy of the baseline "
        "database in a temporary directory; nothing in `data/` is touched.",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="harness.mutate.run")
    ap.add_argument("--only", nargs="*", help="mutation ids (default: all)")
    ap.add_argument("--suite", choices=("both", "e2e", "logic"), default="both")
    ap.add_argument("--samples", default=str(config.SAMPLES_DIR))
    ap.add_argument("--out", default=str(OUT))
    ap.add_argument("--work", help="working directory (default: a temporary one, removed afterwards)")
    args = ap.parse_args(argv)
    samples = Path(args.samples)
    missing = [f for f in BASELINE_FILES if not (samples / f).exists()]
    if missing:
        print(f"missing sample documents: {', '.join(missing)}", file=sys.stderr)
        return 2
    t0 = time.time()
    work = Path(args.work) if args.work else Path(tempfile.mkdtemp(prefix="pramaan_metrics_"))
    try:
        print("baseline …", flush=True)
        base = build_baseline(work, samples)
        print(f"  {len(base.obs)} observations in {base.seconds:.0f} s", flush=True)
        cat = [m for m in CATALOGUE if not args.only or m.id in args.only]
        e2e, logic = [], []
        for m in cat:
            if args.suite in ("both", "logic"):
                logic.append(run_logic(base, m, work))
                print(f"  {m.id} logic {_yn(logic[-1])} ({logic[-1].seconds:.0f} s) {logic[-1].error or ''}", flush=True)
            if args.suite in ("both", "e2e"):
                e2e.append(run_e2e(base, m, work))
                print(f"  {m.id} e2e   {_yn(e2e[-1])} ({e2e[-1].seconds:.0f} s) {e2e[-1].error or ''}", flush=True)
        full = not args.only and args.suite == "both"
        nulls = []
        if full or args.suite == "e2e":
            for m in NULL_CONTROLS:
                r = run_e2e(base, m, work)
                nulls.append(r)
                print(f"  {m.id} null  moved {r.moved} {r.error or ''}", flush=True)
        det = determinism(base, work)
        print(f"  determinism: {'identical' if det['identical'] else 'DIFFER'}", flush=True)
        if full:
            text = report(base, e2e, logic, nulls, det, samples, time.time() - t0)
            Path(args.out).parent.mkdir(parents=True, exist_ok=True)
            Path(args.out).write_text(text, encoding="utf-8")
            print(f"wrote {args.out}")
        return 0
    finally:
        if not args.work:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
