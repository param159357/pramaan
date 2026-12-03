"""The overnight mutation run: 30 mutations, two suites scored apart, written to docs/MUTATION.md.

    python -m harness.mutate.overnight                  # everything (~2-3 h with 2 workers)
    python -m harness.mutate.overnight --only S01 H02   # a subset (results merge into the same run folder)
    python -m harness.mutate.overnight --report-only    # rewrite docs/MUTATION.md from the stored results

Suite A — end to end. For each mutation samples/ is copied into a new temporary folder, the one file is
mutated in the copy, and the whole pipeline runs from an empty database in a separate process:
`app.cli ingest <copy> --case NH753B` (every document, resolution, every check), then `app.cli report`.
The temporary folder is deleted afterwards. samples/ itself is only ever read: its SHA-256 digests are
taken before and after the run and must be identical.

Suite B — logic only. The baseline database from Suite A's unmutated run is copied, the same change is
written into the assertion layer (and, for PDF text, into the stored page text), and every check runs. No
reader runs.

The two scores are reported separately. Their gap, (B − A) / 30, is the extraction debt.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from app import config

from harness.mutate import apply30
from harness.mutate.catalogue30 import CATALOGUE, NULLS, Cell, M, PdfSpan

CASE = "NH753B"
RUN_DIR = config.ROOT / "data" / "mutation_run"        # gitignored: results carry finding text from the DPR
RESULTS = RUN_DIR / "results.jsonl"
OUT = config.ROOT / "docs" / "MUTATION.md"
PY = sys.executable
PIPELINE_TIMEOUT_S = 45 * 60
_lock = threading.Lock()
# PyMuPDF is not thread-safe: the Suite A worker threads (mutating a file) and Suite B in the main thread
# (injecting and running the checks, which open PDFs) never use it at the same time
PDF_LOCK = threading.Lock()


def log(msg: str) -> None:
    with _lock:
        print(f"[{datetime.now():%H:%M:%S}] {msg}", flush=True)


def save(rec: dict) -> None:
    with _lock:
        RUN_DIR.mkdir(parents=True, exist_ok=True)
        with RESULTS.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def load_results() -> dict[tuple[str, str], dict]:
    out: dict[tuple[str, str], dict] = {}
    if RESULTS.exists():
        for line in RESULTS.read_text(encoding="utf-8").splitlines():
            if line.strip():
                r = json.loads(line)
                out[(r["suite"], r["id"])] = r          # the last record for an id wins (a re-run)
    return out


def digests(folder: Path) -> dict[str, str]:
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(folder.iterdir()) if p.is_file()}


# ---- comparing two reports --------------------------------------------------------------------------

def _sig(o: dict) -> tuple:
    return (o["obs_id"], o["status"], o["title"], o["summary"], json.dumps(o["detail"], sort_keys=True))


def compare(base: dict, mut: dict, m: M | None) -> dict:
    b = {_sig(o) for o in base["observations"]}
    k = {_sig(o) for o in mut["observations"]}
    new = [o for o in mut["observations"] if _sig(o) not in b]
    gone = [o for o in base["observations"] if _sig(o) not in k]
    moved = sorted({o["check_id"] for o in new + gone})
    finding_new = sorted({o["check_id"] for o in new if o["status"] == "finding"})
    finding_gone = sorted({o["check_id"] for o in gone if o["status"] == "finding"})
    res = dict(moved=moved, n_moved=len(new) + len(gone), finding_new=finding_new, finding_gone=finding_gone)
    if m is None or not m.checks:
        return res
    if m.expect == "cleared":
        hits = [o for o in gone if o["check_id"] in m.checks and o["status"] == "finding"]
        added = [o for o in new if o["check_id"] in m.checks and o["status"] == "finding"
                 and len(json.dumps(o["detail"])) > max((len(json.dumps(g["detail"])) for g in hits), default=0)]
        res["detected"] = bool(hits) and not added
        res["caught_by"] = sorted({o["check_id"] for o in hits})
    else:
        hits = [o for o in new if o["check_id"] in m.checks and o["status"] == "finding"]
        res["detected"] = bool(hits)
        res["caught_by"] = sorted({o["check_id"] for o in hits})
    res["hit_titles"] = [o["title"][:160] for o in hits][:3]
    return res


# ---- what the reader delivered (Suite A diagnosis) ----------------------------------------------------

def delivered(db_path: Path, m: M, info: dict) -> dict:
    """Did the new value reach the assertions / the stored page text of the mutated document?"""
    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    try:
        doc = con.execute("SELECT doc_id FROM documents WHERE filename=?", (m.file,)).fetchone()
        if not doc:
            return dict(document="not loaded")
        if isinstance(m.target, Cell):
            vals = [r[0] for r in con.execute("SELECT value_raw FROM assertions WHERE doc_id=? AND sheet=? AND cell=?",
                                               (doc[0], m.target.sheet, m.target.cell))]
            hit = any(str(v) == str(m.new) or _close(v, m.new) for v in vals)
            return dict(assertion=hit, values=[str(v)[:40] for v in vals][:4])
        page = info.get("page")
        seg_new = m.target.old.replace(str(m.old), str(m.new), 1)
        x0, y0, x1, y1 = info.get("bbox") or (0, 0, 0, 0)
        hit_a = False
        for a in con.execute("SELECT value_raw, bbox FROM assertions WHERE doc_id=? AND page_no=? AND bbox IS NOT NULL",
                             (doc[0], page)):
            try:
                bx0, by0, bx1, by1 = json.loads(a["bbox"])
            except (ValueError, TypeError):
                continue
            if bx0 <= x1 and bx1 >= x0 and by0 <= y1 and by1 >= y0 and \
                    (seg_new in (a["value_raw"] or "") or str(m.new) in (a["value_raw"] or "")):
                hit_a = True
                break
        row = con.execute("SELECT text FROM pages WHERE doc_id=? AND page_no=?", (doc[0], page)).fetchone()
        text = row[0] if row else ""
        probe = m.text_edit[1] if m.text_edit else info.get("new_span", "").strip()
        return dict(assertion=hit_a, page_text=bool(probe) and probe in (text or ""))
    finally:
        con.close()


def _close(v, new) -> bool:
    try:
        return math.isclose(float(str(v).replace(",", "")), float(new), rel_tol=1e-9, abs_tol=1e-6)
    except (TypeError, ValueError):
        return False


# ---- Suite A ----------------------------------------------------------------------------------------

def pipeline(tag: str, samples: Path, m: M | None, keep: Path | None = None) -> dict:
    """Copy samples/, mutate the copy, run the whole pipeline from an empty database, return the report."""
    t0 = time.time()
    tmp = Path(tempfile.mkdtemp(prefix=f"pramaan_mut_{tag}_"))
    rec: dict = dict(suite="A", id=tag, started=datetime.now().isoformat(timespec="seconds"))
    try:
        copy = tmp / "samples"
        shutil.copytree(samples, copy)
        if m is not None:
            with PDF_LOCK:
                info = apply30.mutate_file(m, samples / m.file, copy / m.file)
            rec["applied"] = {k: v for k, v in info.items() if k != "verified"}
            if info.get("verified"):
                rec["error"] = f"harness: mutation did not verify: {info['verified']}"
                return rec
        env = {k: v for k, v in os.environ.items() if k not in ("PRAMAAN_DB",)}
        env.update(PRAMAAN_DATA=str(tmp / "data"), PYTHONIOENCODING="utf-8", PRAMAAN_NARRATION="1")
        with (tmp / "ingest.log").open("w", encoding="utf-8") as lf:
            p = subprocess.run([PY, "-m", "app.cli", "ingest", str(copy), "--case", CASE], cwd=config.ROOT, env=env,
                               stdout=lf, stderr=subprocess.STDOUT, timeout=PIPELINE_TIMEOUT_S)
        if p.returncode:
            rec["error"] = f"pipeline exit {p.returncode}: " + (tmp / "ingest.log").read_text(encoding="utf-8")[-400:]
            return rec
        rep_path = tmp / "report.json"
        p = subprocess.run([PY, "-m", "app.cli", "report", "--case", CASE, "--out", str(rep_path)], cwd=config.ROOT,
                           env=env, capture_output=True, text=True, timeout=600)
        if p.returncode:
            rec["error"] = f"report exit {p.returncode}: {p.stderr[-400:]}"
            return rec
        rec["report"] = json.loads(rep_path.read_text(encoding="utf-8"))
        failed = [d["filename"] for d in rec["report"]["documents"] if d["status"] != "loaded"]
        if failed:
            rec["failed_documents"] = failed
        if m is not None:
            rec["delivered"] = delivered(tmp / "data" / "pramaan.db", m, rec.get("applied", {}))
        if keep is not None:                         # the baseline: its database and uploads serve Suite B
            if keep.exists():
                shutil.rmtree(keep)
            shutil.copytree(tmp / "data", keep)
            # documents.path points into the temporary folder, which is about to go; checks that read the
            # source file at validation time (workbook cells, PDF boxes) must find the kept copy instead
            con = sqlite3.connect(keep / "pramaan.db")
            old_root = str(tmp / "data")
            for doc_id, path in con.execute("SELECT doc_id, path FROM documents").fetchall():
                if path.startswith(old_root):
                    con.execute("UPDATE documents SET path=? WHERE doc_id=?", (str(keep) + path[len(old_root):], doc_id))
            con.commit()
            missing = [r[0] for r in con.execute("SELECT path FROM documents") if not Path(r[0]).exists()]
            con.close()
            if missing:
                rec["error"] = f"harness: kept baseline documents missing: {missing[:3]}"
        return rec
    except Exception as exc:
        rec["error"] = f"{type(exc).__name__}: {exc}"[:400] + " | " + traceback.format_exc()[-300:]
        return rec
    finally:
        rec["seconds"] = round(time.time() - t0)
        shutil.rmtree(tmp, ignore_errors=True)


def suite_a_one(m: M, samples: Path, base: dict) -> dict:
    rec = pipeline(m.id, samples, m)
    if "report" in rec:
        rec.update(compare(base, rec.pop("report"), m))
    rec["suite"] = "A"
    save(rec)
    log(f"A {m.id}: {_yn(rec)} ({rec['seconds']} s) {rec.get('error', '') or ', '.join(rec.get('caught_by', []))}")
    return rec


# ---- Suite B ----------------------------------------------------------------------------------------

def suite_b(base_dir: Path, base: dict, samples: Path, cat: list[M]) -> None:
    from app import db
    from app.gate import report
    from app.validate.run import run_all
    src_db = base_dir / "pramaan.db"
    work = Path(tempfile.mkdtemp(prefix="pramaan_mut_B_"))
    try:
        # null: every check run again on an untouched copy must reproduce the baseline report exactly
        with PDF_LOCK:
            con = _copy(src_db, work / "null.db")
            run_all(con, CASE)
            same = report(con, CASE)["observations"] == base["observations"]
            con.close()
        save(dict(suite="B", id="B-null", identical=same))
        log(f"B null: re-run on the baseline database {'identical' if same else 'DIFFERS'}")
        for m in cat:
            t0 = time.time()
            rec: dict = dict(suite="B", id=m.id)
            try:
                with PDF_LOCK:
                    con = _copy(src_db, work / f"{m.id}.db")
                    doc = con.execute("SELECT doc_id FROM documents WHERE case_id=? AND filename=?",
                                      (CASE, m.file)).fetchone()
                    rec["injected"] = apply30.inject(con, CASE, m, doc[0], samples / m.file)
                    run_all(con, CASE)
                    rep = report(con, CASE)
                    con.close()
                rec.update(compare(base, rep, m))
            except Exception as exc:
                rec["error"] = f"{type(exc).__name__}: {exc}"[:300]
            rec["seconds"] = round(time.time() - t0)
            save(rec)
            log(f"B {m.id}: {_yn(rec)} ({rec['seconds']} s) injected {rec.get('injected')} "
                f"{rec.get('error', '') or ', '.join(rec.get('caught_by', []))}")
            (work / f"{m.id}.db").unlink(missing_ok=True)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _copy(src: Path, dest: Path):
    from app import db
    s, d = sqlite3.connect(src), sqlite3.connect(dest)
    s.backup(d)
    s.close()
    d.close()
    return db.connect(dest)


def _yn(r: dict | None) -> str:
    if not r:
        return "—"
    if r.get("error"):
        return "error"
    return "detected" if r.get("detected") else "missed"


# ---- report -----------------------------------------------------------------------------------------

def _git() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                              cwd=config.ROOT, timeout=10).stdout.strip() or "unknown"
    except Exception:
        return "unknown"


def why(m: M, a: dict | None, b: dict | None) -> str:
    """One line: who caught it in each suite, or why not."""
    parts = []
    for name, r in (("A", a), ("B", b)):
        if not r:
            parts.append(f"{name}: not run")
            continue
        if r.get("error"):
            parts.append(f"{name}: error — {r['error'][:140]}")
            continue
        if r.get("detected"):
            extra = [c for c in r.get("finding_new", []) + r.get("finding_gone", []) if c not in r["caught_by"]]
            verb = "cleared by" if m.expect == "cleared" else "caught by"
            parts.append(f"{name}: {verb} {', '.join(r['caught_by'])}"
                         + (f" (also moved: {', '.join(sorted(set(extra)))})" if extra else ""))
            continue
        # a miss: say where the value stopped
        if name == "A":
            d = r.get("delivered") or {}
            if d.get("document"):
                reason = f"the document was {d['document']}"
            elif isinstance(m.target, Cell):
                reason = ("the new value reached the assertions; " if d.get("assertion") else
                          f"the reader did not carry the new value into the assertions (read: {d.get('values')}); ")
            else:
                reason = ("the new value reached the assertions; " if d.get("assertion") else
                          "no assertion at that box carries the new value; ") + \
                         ("the page text has it; " if d.get("page_text") else "the page text does not have it; ")
            moved = r.get("moved") or []
            reason += f"{'/'.join(m.checks)} did not report it" + (f" (moved: {', '.join(moved)})" if moved else
                                                                     " (no observation moved)")
            parts.append(f"A: missed — {reason}")
        else:
            inj = r.get("injected") or {}
            if not inj.get("assertions") and not inj.get("page_text"):
                reason = "nothing in the assertion layer or page text carries this value"
            else:
                reason = (f"written to {inj.get('assertions', 0)} assertion(s) and {inj.get('page_text', 0)} page "
                          f"text(s); {'/'.join(m.checks)} did not report it")
                moved = r.get("moved") or []
                reason += f" (moved: {', '.join(moved)})" if moved else " (no observation moved)"
            parts.append(f"B: missed — {reason}")
    return " · ".join(parts)


def write_report(meta: dict) -> str:
    res = load_results()
    A = {i: r for (s, i), r in res.items() if s == "A"}
    B = {i: r for (s, i), r in res.items() if s == "B"}
    n = len(CATALOGUE)
    x = sum(1 for m in CATALOGUE if A.get(m.id, {}).get("detected"))
    y = sum(1 for m in CATALOGUE if B.get(m.id, {}).get("detected"))
    debt = [m for m in CATALOGUE if B.get(m.id, {}).get("detected") and not A.get(m.id, {}).get("detected")]
    rev = [m for m in CATALOGUE if A.get(m.id, {}).get("detected") and not B.get(m.id, {}).get("detected")]
    both_miss = [m for m in CATALOGUE if not A.get(m.id, {}).get("detected") and not B.get(m.id, {}).get("detected")]
    errs = [(s, i) for (s, i), r in res.items() if r.get("error") and i in {m.id for m in CATALOGUE + NULLS}]
    a_run = sum(1 for m in CATALOGUE if m.id in A)
    b_run = sum(1 for m in CATALOGUE if m.id in B)
    L = [
        "# PRAMAAN — Mutation testing",
        "",
        f"Generated by `python -m harness.mutate.overnight` on {meta.get('finished', datetime.now().strftime('%d %b %Y %H:%M'))}, "
        f"commit `{meta.get('commit', _git())}`. Do not edit by hand: re-run the command "
        "(`--report-only` rewrites this file from the stored results).",
        "",
        "Thirty defects of ten kinds are planted one at a time in the real NH-753B sample package. Every mutation "
        "targets a check that exists in the code (`harness/mutate/catalogue30.py` names it), so a miss is a miss "
        "of a built check, never of a defect nobody wrote a check for.",
        "",
        "```",
        f"Suite A (end-to-end)  detected {x:>2} / {n}" + (f"   ({a_run} of {n} run)" if a_run < n else ""),
        f"Suite B (logic only)  detected {y:>2} / {n}" + (f"   ({b_run} of {n} run)" if b_run < n else ""),
        f"EXTRACTION DEBT       ({y} − {x}) / {n} = {100 * (y - x) / n:.1f} percentage points",
        "```",
        "",
        "- **Suite A — end to end.** `samples/` is copied to a new temporary folder, the one file is mutated in "
        "the copy (a workbook cell rewritten in the sheet XML; a PDF text span redacted and re-set in place), and "
        "the whole pipeline runs from an empty database in its own process: `app.cli ingest` of all 15 documents "
        "(readers, resolution, every check), then `app.cli report`. The folder is deleted afterwards.",
        "- **Suite B — logic only.** The baseline database from Suite A's unmutated run is copied and the same "
        "change is written into the assertion layer (and, for PDF text, into the stored page text) — extraction "
        "bypassed — then every check runs.",
        "- A mutation is **detected** when one of its target checks emits a finding the baseline does not have, or "
        "one of its baseline findings changes (title, summary or detail). The four reverse tests (`cleared`) repair "
        "a defect the baseline reports; they are detected when the target check's baseline finding changes or "
        "disappears.",
        "- **Extraction debt** = (B − A) / 30: defects the rule engine catches when handed the value but the "
        "end-to-end system misses because the reader did not deliver it. Neither score alone is the system's "
        "score: B alone flatters it, A alone does not say which layer is weak.",
        "",
    ]
    if debt:
        L += ["**Extraction debt — caught in B, missed in A:** " + ", ".join(m.id for m in debt) + ".", ""]
    if rev:
        L += ["**Caught in A, missed in B:** " + ", ".join(m.id for m in rev) + " — the check reads something the "
              "assertion layer does not hold (the source file itself, or a derived table), so writing the assertion "
              "alone does not reach it.", ""]
    if both_miss:
        L += ["**Missed in both suites:** " + ", ".join(m.id for m in both_miss) + " — the reader is not the "
              "problem; the check does not report this defect.", ""]
    L += ["## Per mutation", "",
          "| ID | Kind | What was changed | Target | A | B |",
          "|---|---|---|---|---|---|"]
    for m in CATALOGUE:
        L.append(f"| {m.id} | {m.kind} | {m.what} | {', '.join(m.checks)}{' (reverse)' if m.expect == 'cleared' else ''} "
                 f"| {_yn(A.get(m.id))} | {_yn(B.get(m.id))} |")
    L += ["", "### Who caught it, or why not", ""]
    for m in CATALOGUE:
        L.append(f"- **{m.id}** — {m.what}. {why(m, A.get(m.id), B.get(m.id))}")
    L += ["", "## Controls", ""]
    base = A.get("baseline")
    if base:
        c = base.get("counts", {})
        L.append(f"- **Baseline (Suite A, unmutated copy):** {c.get('finding', 0)} findings, {c.get('pass', 0)} passing, "
                 f"{c.get('unevaluable', 0)} not evaluable, {c.get('note', 0)} notes; {base.get('seconds', 0) // 60} min "
                 f"from an empty database" + (f"; failed documents: {base['failed_documents']}" if base.get("failed_documents") else "") + ".")
    for nm in NULLS:
        r = A.get(nm.id)
        if r:
            L.append(f"- **{nm.id}** ({nm.file}, {nm.what}): "
                     + (f"error — {r['error'][:160]}" if r.get("error") else
                        f"{r.get('n_moved', '?')} observations moved" + (" — harness defect" if r.get("n_moved") else "")) + ".")
    bn = B.get("B-null")
    if bn:
        L.append(f"- **Suite B null:** every check re-run on an untouched copy of the baseline database: report "
                 f"{'identical to Suite A’s baseline' if bn.get('identical') else 'DIFFERS from Suite A’s baseline'}.")
    if meta.get("samples_untouched") is not None:
        L.append(f"- **samples/ untouched:** SHA-256 of all {meta.get('n_samples', '?')} files before and after the run "
                 f"{'identical' if meta['samples_untouched'] else 'DIFFER — investigate'}.")
    if meta.get("seconds"):
        L.append(f"- Wall time {meta['seconds'] / 3600:.1f} h with {meta.get('workers', '?')} Suite A workers; a Suite A "
                 f"run took {meta.get('a_median_min', '?')} min (median).")
    if errs:
        L += ["", "## Errors", ""] + [f"- {s} {i}: {res[(s, i)]['error'][:300]}" for s, i in errs]
    L += ["", "## Notes on method", "",
          "- Workbook cells are rewritten in the sheet XML only; formulas that depend on the cell keep their cached "
          "values (no spreadsheet engine recalculates them). A changed length in `Mes-MCW(RE)` therefore leaves the "
          "cached quantity beside it unchanged — which P-15 also notices.",
          "- PDF spans are rewritten whole, in a base-14 face at the original baseline, size and direction (the "
          "drawings' HIP blocks run vertically on a page rotated 270°). Each rewrite is re-extracted and must come "
          "back as one span at the same origin before the run proceeds; null controls N02 and N03 show the round "
          "trip moves nothing.",
          "- Suite B rewrites only assertions and page text. Entities, records and anything else derived at ingest "
          "keep the reader's values, and a check that reads the source file at validation time still reads the "
          "original file.",
          "",
          "## Reproduce", "", "```", ".venv\\Scripts\\python -m harness.mutate.overnight", "```", "",
          "Needs `samples/` (gitignored). Results are kept in `data/mutation_run/results.jsonl` (gitignored: they "
          "carry finding text from the DPR).", ""]
    return "\n".join(L)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="harness.mutate.overnight")
    ap.add_argument("--only", nargs="*", help="mutation ids (default: all 30)")
    ap.add_argument("--suite", choices=("both", "a", "b"), default="both")
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--no-nulls", action="store_true")
    ap.add_argument("--fresh", action="store_true", help="discard stored results first")
    ap.add_argument("--report-only", action="store_true")
    ap.add_argument("--samples", default=str(config.SAMPLES_DIR))
    args = ap.parse_args(argv)
    meta_path = RUN_DIR / "meta.json"
    if args.report_only:
        meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
        OUT.write_text(write_report(meta), encoding="utf-8")
        print(f"wrote {OUT}")
        return 0
    samples = Path(args.samples)
    RUN_DIR.mkdir(parents=True, exist_ok=True)
    if args.fresh and RESULTS.exists():
        RESULTS.unlink()
    t0 = time.time()
    before = digests(samples)
    log(f"samples/: {len(before)} files hashed; commit {_git()}; python {PY}")
    cat = [m for m in CATALOGUE if not args.only or m.id in args.only]
    base_dir = RUN_DIR / "baseline_data"
    base_json = RUN_DIR / "baseline_report.json"
    if base_json.exists() and (base_dir / "pramaan.db").exists() and not args.fresh:
        base = json.loads(base_json.read_text(encoding="utf-8"))
        log("baseline: reusing the stored Suite A baseline")
    else:
        log("baseline: full pipeline on an unmutated copy …")
        rec = pipeline("baseline", samples, None, keep=base_dir)
        if "report" not in rec:
            log(f"baseline FAILED: {rec.get('error')}")
            save(dict(rec, suite="A", id="baseline"))
            return 1
        base = rec.pop("report")
        base_json.write_text(json.dumps(base, ensure_ascii=False), encoding="utf-8")
        save(dict(rec, suite="A", id="baseline", counts=base["counts"]))
        log(f"baseline: {base['counts']} in {rec['seconds']} s")
    a_jobs = cat + [n for n in NULLS if not args.no_nulls and (not args.only or n.id in args.only)]
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futs = []
        if args.suite in ("both", "a"):
            futs = [pool.submit(suite_a_one, m, samples, base) for m in a_jobs]
        if args.suite in ("both", "b"):
            suite_b(base_dir, base, samples, cat)       # in this thread, while the Suite A workers run
        for f in futs:
            f.result()
    after = digests(samples)
    res = load_results()
    secs = sorted(r["seconds"] for (s, i), r in res.items() if s == "A" and i in {m.id for m in CATALOGUE} and "seconds" in r)
    meta = dict(finished=datetime.now().strftime("%d %b %Y %H:%M"), commit=_git(), seconds=round(time.time() - t0),
                workers=args.workers, samples_untouched=before == after, n_samples=len(before),
                a_median_min=round(secs[len(secs) // 2] / 60, 1) if secs else None)
    meta_path.write_text(json.dumps(meta), encoding="utf-8")
    OUT.write_text(write_report(meta), encoding="utf-8")
    log(f"samples/ untouched: {before == after}; wrote {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
