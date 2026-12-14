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
from harness.mutate.catalogue30 import CATALOGUE, FORMAT, FRESH, NULLS, Cell, M, PdfSpan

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
        if m.mention:
            # a format mutation counts only when the finding cites the new value: a format change that merely
            # disturbs the check's other output (a row count, a page number) is not a catch
            def cites(o):
                blob = (o["title"] + " " + o["summary"] + " " + json.dumps(o["detail"], ensure_ascii=False)).replace(",", "")
                return any(tok.replace(",", "") in blob for tok in m.mention)
            res["uncited"] = [o["check_id"] for o in hits if not cites(o)]
            hits = [o for o in hits if cites(o)]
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
            ref = info.get("now_at", m.target.cell)
            vals = [r[0] for r in con.execute("SELECT value_raw FROM assertions WHERE doc_id=? AND sheet=? AND cell=?",
                                               (doc[0], m.target.sheet, ref))]
            written = (m.fmt[1].get("value") if m.fmt else None) or m.new
            hit = any(str(v) in (str(m.new), str(written)) or _close(v, m.new) for v in vals)
            return dict(assertion=hit, values=[str(v)[:40] for v in vals][:4])
        page = info.get("page")
        if m.fmt and info.get("new_page"):
            page = info["new_page"]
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

def suite_b(base_dir: Path, base: dict, samples: Path, cat: list[M], null_id: str = "B-null") -> None:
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
        save(dict(suite="B", id=null_id, identical=same))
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


# A2, first run → after the reader fixes: where each missed value was lost and what fixed it (docs/MUTATION.md)
FIX_NOTES = {
    "X01": ("I-10 reads 'N x span total' on one text line; '50' sat on the next line",
            "`unwrap_cells`: a figure ending in '.' takes the lone digits of the next line"),
    "X04": ("'Curve Radius (m)' was not mapped to `radius`; P-02 silent, R-12/T-02 changed",
            "header synonyms for radius and design speed (`ATTR_MAP`)"),
    "X05": ("I-10 needs a 'Total' header above the rows; the continuation page had none",
            "a header-less page right after a span-table page is read as its continuation"),
    "X07": ("'Rs. 156.21' stored as text; value_norm not a number", "`parse_number` in `norm_value`"),
    "X08": ("text cell '13,14,636.22' not taken as a side-block value; no assertion",
            "`parse_number` for side-block values and `norm_value`"),
    "X10": ("R-09's private chainage pattern read '136+320' only",
            "R-09 and ten other private chainage patterns now built from `CH_ROW` / `CH_TEXT`"),
    "X13": ("measurement sheet reader took numeric cells only", "`measurement._num` uses `parse_number`"),
    "X14": ("'1900,00' stored as text", "`parse_number` reads a decimal comma"),
    "X15": ("HIP field pattern was case-sensitive", "`FIELD_RE` labels read in any case"),
}
# A2-fresh, first run → after the reader fixes: where each missed value was lost and what fixed it
FRESH_FIX_NOTES = {
    "Y02": ("From and To stacked in one cell both landed in the From column; the To cell was empty",
            "`_split_from_to`: a From cell holding two chainages, with its To cell empty, gives the second to To"),
    "Y09": ("the wider 'Km 120.210' was overprinted on the Length cell's '630' (glyphs overlap, x 217–228): a defect "
            "of this mutation, not of the reader; no reader can part overprinted digits",
            "not fixed: the mutation is left as built and counted as a miss. A whole-word rebuild of rows cut at a grid "
            "line was tried and dropped: on the real samples it rewrote 300+ rows whose touching cells pdfplumber "
            "merges into one word, and moved 14 observations"),
    "Y10": ("'e(%) =' and '9.0' were two spans; the field had no value and the value no label",
            "`join_split_fields`: a label-only span takes the next bare value on its line within 10 × the font size"),
    "Y11": ("workbook sheets were matched by name only; 'Rate Analysis' matched no spec, so no RA rate was read",
            "`SheetSpec.signature`: a spec whose sheet is absent goes to the one sheet whose headers match; rate "
            "lookups key on entity type, not the sheet name"),
    "Y15": ("I-19 read dates in words only ('22nd April 2026'); '24/04/2026' matched nothing",
            "`DATE_NUMERIC` + `date_text` in normalise.py: day-first dates in figures (/ . -)"),
    "Y07": ("P-04 prints the next PVI's grade in, not the grade out this mutation changed: missed in B as well",
            "not fixed: a defect of the mutation's choice of cell; left as built"),
}
HEADER_CHECKS = {
    "H1": "'Radius' → 'Curve Radius (m)' (a synonym), radius unchanged",
    "H2": "'Radius' → 'Rad' (unrecognisable), radius unchanged",
}


def _table(L: list, cat: list[M], A: dict, B: dict, a_name: str) -> None:
    L += [f"| ID | Kind | What was changed | Target | {a_name} | B |", "|---|---|---|---|---|---|"]
    for m in cat:
        L.append(f"| {m.id} | {m.kind} | {m.what} | {', '.join(m.checks)}{' (reverse)' if m.expect == 'cleared' else ''} "
                 f"| {_yn(A.get(m.id))} | {_yn(B.get(m.id))} |")
    L += ["", "### Who caught it, or why not", ""]
    for m in cat:
        L.append(f"- **{m.id}** — {m.what}. {why(m, A.get(m.id), B.get(m.id))}")
    L.append("")


def _base_line(r: dict | None, label: str) -> str | None:
    if not r:
        return None
    c = r.get("counts", {})
    return (f"- **{label}:** {c.get('finding', 0)} findings, {c.get('pass', 0)} passing, {c.get('unevaluable', 0)} not "
            f"evaluable, {c.get('note', 0)} notes; {r.get('seconds', 0) // 60} min from an empty database"
            + (f"; failed documents: {r['failed_documents']}" if r.get("failed_documents") else "") + ".")


def fresh_section(A: dict, B: dict, meta: dict) -> list[str]:
    """A2-fresh: 15 format mutations built after the reader fixes, none repeating an X01–X15 format."""
    if not any(m.id in A or m.id in B for m in FRESH):
        return []
    n = len(FRESH)
    xa = sum(1 for m in FRESH if A.get(m.id, {}).get("detected"))
    xb = sum(1 for m in FRESH if B.get(m.id, {}).get("detected"))
    debt = [m for m in FRESH if m.id in A and B.get(m.id, {}).get("detected") and not A[m.id].get("detected")]
    both = [m for m in FRESH if m.id in A and m.id in B and not A[m.id].get("detected") and not B[m.id].get("detected")]
    ran = sum(1 for m in FRESH if m.id in A)
    old_a2 = sum(1 for m in FORMAT if A.get(m.id, {}).get("detected"))
    bf = RUN_DIR / "fresh_before.json"
    before = json.loads(bf.read_text(encoding="utf-8")) if bf.exists() else None
    L = ["## A2-fresh — the generalisation test", "",
         (f"First run {before['finished']}, commit `{before['commit']}`, own baseline, **before any reader change**; "
          f"after the reader fixes, run again {meta.get('finished', '?')}, commit `{meta.get('commit', '?')}`. "
          if before else
          f"Run {meta.get('finished', '?')}, commit `{meta.get('commit', '?')}`, own baseline, **before any reader "
          "change**. ") + "Fifteen new format mutations, each a format none of X01–X15 used (no two-line number, 'Rs.', unit in "
         "the cell, renamed header, merged value cell, footnote mark, continuation page, turned line, blank row, "
         "'136.320', capitals, thousands separator, decimal comma, split table or bold). The value changes are the same "
         "kind as A1; the format is the test. Same rule as A2: a catch must cite the new value.", "",
         "```",
         f"A2       (old 15; the reader fixes were built from them)  detected {old_a2:>2} / {len(FORMAT)}",
         f"A2-fresh (15 new formats, end to end)                    detected {xa:>2} / {n}"
         + (f"   ({ran} of {n} run)" if ran < n else ""),
         f"Suite B on the same 15 (logic only)                      detected {xb:>2} / {n}",
         f"TRUE EXTRACTION DEBT = ({n} − {xa}) / {n} = {100 * (n - xa) / n:.1f} %",
         f"   lost by the reader (caught in B, missed in A):  {len(debt)} / {n}",
         f"   not caught even in B:                           {len(both)} / {n}",
         "```", ""]
    if before:
        ba = sum(before["a"].values())
        L[-1:-1] = []
        L += ["```",
              f"before reader fixes (commit {before['commit']}):  A2-fresh {ba:>2}/{n}   true extraction debt "
              f"({n} − {ba}) / {n} = {100 * (n - ba) / n:.1f} %",
              f"after reader fixes  (commit {meta.get('commit', '?')}):  A2-fresh {xa:>2}/{n}   true extraction debt "
              f"({n} − {xa}) / {n} = {100 * (n - xa) / n:.1f} %",
              "```", "",
              "**The before-number is the generalisation score.** The after-number measures the reader on fifteen "
              "cases it has now been shown — like A2's 15/15, a regression floor. The next honest test is a third set.",
              "",
              "| ID | Format | Before | After | Where the value was lost | Fix |", "|---|---|---|---|---|---|"]
        for m in FRESH:
            lost, fix = FRESH_FIX_NOTES.get(m.id, ("—", "—"))
            L.append(f"| {m.id} | {m.kind} | {'detected' if before['a'].get(m.id) else 'missed'} | {_yn(A.get(m.id))} "
                     f"| {lost} | {fix} |")
        L.append("")
    if debt:
        L += ["**Lost by the reader (caught in B, missed end to end):** "
              + ", ".join(f"{m.id} ({m.kind})" for m in debt) + ".", ""]
    if both:
        L += ["**Missed in both suites:** " + ", ".join(f"{m.id} ({m.kind})" for m in both)
              + " — the target check does not cite this value even when handed it, so this miss is in the mutation's "
                "choice of cell or the check's output, not the reader. Counted as a miss all the same: the mutation "
                "was not changed after its result was seen.", ""]
    _table(L, FRESH, A, B, "A2-fresh")
    if meta.get("samples_untouched") is not None:
        L += [f"- samples/ untouched (A2-fresh run): SHA-256 of all {meta.get('n_samples', '?')} files before and after "
              f"{'identical' if meta['samples_untouched'] else 'DIFFER — investigate'}.",
              f"- A2-fresh run: wall time {meta.get('seconds', 0) / 3600:.1f} h with {meta.get('workers', '?')} Suite A "
              f"workers; a Suite A run took {meta.get('a_median_min', '?')} min (median)."]
    bl = _base_line(A.get("baseline-fresh"), f"Baseline for A2-fresh (commit {meta.get('commit', '?')})")
    if bl:
        L.append(bl)
    bn = B.get("B-null-fresh")
    if bn:
        L.append(f"- Suite B null (A2-fresh baseline): report {'identical' if bn.get('identical') else 'DIFFERS'}.")
    L.append("")
    return L


def write_report(metas: dict) -> str:
    res = load_results()
    A = {i: r for (s, i), r in res.items() if s == "A"}
    B = {i: r for (s, i), r in res.items() if s == "B"}
    mv, mf = metas.get("value", {}), metas.get("format", {})
    n1, n2 = len(CATALOGUE), len(FORMAT)

    def det(S, cat):
        return sum(1 for m in cat if S.get(m.id, {}).get("detected"))

    def note(S, cat):
        k = sum(1 for m in cat if m.id in S)
        return f"   ({k} of {len(cat)} run)" if k < len(cat) else ""
    x1, x2 = det(A, CATALOGUE), det(A, FORMAT)
    y1, y2 = det(B, CATALOGUE), det(B, FORMAT)
    y, n = y1 + y2, n1 + n2
    allc = CATALOGUE + FORMAT
    debt = [m for m in allc if B.get(m.id, {}).get("detected") and not A.get(m.id, {}).get("detected")]
    rev = [m for m in allc if A.get(m.id, {}).get("detected") and not B.get(m.id, {}).get("detected")]
    both_miss = [m for m in allc if m.id in A and m.id in B and not A[m.id].get("detected") and not B[m.id].get("detected")]
    errs = [(s, i) for (s, i), r in res.items() if r.get("error") and i in {m.id for m in allc + NULLS}]
    bf, hf = RUN_DIR / "format_before.json", RUN_DIR / "header_checks.json"
    before = json.loads(bf.read_text(encoding="utf-8")) if bf.exists() else None
    header = json.loads(hf.read_text(encoding="utf-8")) if hf.exists() else {}
    b_x2 = sum(before["a2"].values()) if before else None
    ff = RUN_DIR / "fresh_before.json"
    fresh_before = json.loads(ff.read_text(encoding="utf-8")) if ff.exists() else None
    fb_a = sum(fresh_before["a"].values()) if fresh_before else det(A, FRESH)
    b_y = (before["b1"] + sum(before["b2"].values())) if before else None
    L = [
        "# PRAMAAN — Mutation testing",
        "",
        "Generated by `python -m harness.mutate.overnight` (`--catalogue value`, `--catalogue format`). Value "
        f"mutations: {mv.get('finished', '?')}, commit `{mv.get('commit', '?')}`. Format mutations: "
        f"{mf.get('finished', '?')}, commit `{mf.get('commit', '?')}`. `--report-only` rewrites this file from the "
        "stored results.",
        "",
        "Defects are planted one at a time in the real NH-753B sample package. Every mutation targets a check that "
        "exists in the code (`harness/mutate/catalogue30.py` names it), so a miss is a miss of a built check, never "
        "of a defect nobody wrote a check for. Two categories:",
        "",
        "- **A1 value (30).** One number changed in place, in the same format. This tests the rule engine far more "
        "than the reader: the reader already reads that format, so A1 and B agree almost by construction.",
        "- **A2 format (15).** One number changed **and** written the way real documents make it hard to read "
        "(broken over two lines, a footnote mark, 'Rs.', a decimal comma, a merged cell, a renamed header, a row "
        "pushed to a new page …). This is the test of the reader.",
        "",
        "```",
        f"Suite A1 value   (end-to-end)  detected {x1:>2} / {n1}{note(A, CATALOGUE)}",
        f"Suite A2 format  (end-to-end)  detected {x2:>2} / {n2}{note(A, FORMAT)}",
        f"Suite B          (logic only)  detected {y:>2} / {n}   (value {y1}/{n1}, format {y2}/{n2})",
        f"EXTRACTION DEBT  ({y} − {x1} − {x2}) / {n} = {100 * (y - x1 - x2) / n:.1f} percentage points",
        *([f"Suite A2-fresh   (end-to-end)  detected {fb_a:>2} / {len(FRESH)}   (15 new formats, measured "
           f"before any reader change)",
           f"TRUE EXTRACTION DEBT  ({len(FRESH)} − {fb_a}) / {len(FRESH)} = {100 * (len(FRESH) - fb_a) / len(FRESH):.1f} %"]
          + ([f"A2-fresh after the reader fixes it led to: {det(A, FRESH)} / {len(FRESH)}   (a regression floor, "
              f"not a generalisation score)"] if fresh_before else [])
          if any(m.id in A for m in FRESH) else []),
        "```",
        *([
            "",
            "```",
            f"before reader fixes (commit {before['commit']}):  A2 {b_x2:>2}/{n2}   debt "
            f"({b_y} − {before['a1']} − {b_x2}) / {n} = {100 * (b_y - before['a1'] - b_x2) / n:.1f} pp",
            f"after reader fixes  (commit {mf.get('commit', '?')}):  A2 {x2:>2}/{n2}   debt "
            f"({y} − {x1} − {x2}) / {n} = {100 * (y - x1 - x2) / n:.1f} pp",
            "```",
            "",
            "Measured, every miss traced to the reader code that dropped it, fixed there, measured again. "
            "Neither number alone says as much as the two together.",
        ] if before else []),
        "",
        "- **Suite A — end to end.** `samples/` is copied to a new temporary folder, the one file is mutated in the "
        "copy, and the whole pipeline runs from an empty database in its own process: `app.cli ingest` of all 15 "
        "documents (readers, resolution, every check), then `app.cli report`. The folder is deleted afterwards.",
        "- **Suite B — logic only.** The baseline database from Suite A's unmutated run is copied and the same value "
        "change is written into the assertion layer (and, for PDF text, into the stored page text) — extraction "
        "bypassed, so the format part of an A2 mutation does not exist for B — then every check runs.",
        "- A mutation is **detected** when one of its target checks emits a finding the baseline does not have, or "
        "one of its baseline findings changes. The four reverse tests (`cleared`) are detected when the target "
        "check's baseline finding changes or disappears. **A2 is stricter:** the finding must also cite the new value "
        "(B is held to the same rule for those 15), so a format change that only disturbs a check's other output — "
        "a row count, a page number — is never counted as a catch.",
        "- **Extraction debt** = (B − A1 − A2) / 45: defects the rule engine catches when handed the value but the "
        "end-to-end system misses because the reader did not deliver it.",
        "",
    ]
    if debt:
        L += ["**Extraction debt — caught in B, missed in A:** " + ", ".join(f"{m.id} ({m.kind})" for m in debt) + ".", ""]
    if rev:
        L += ["**Caught in A, missed in B:** " + ", ".join(m.id for m in rev) + " — the check reads something the "
              "assertion layer does not hold, so writing the assertion alone does not reach it.", ""]
    if both_miss:
        L += ["**Missed in both suites:** " + ", ".join(m.id for m in both_miss) + " — the check does not report "
              "this defect even when handed the value.", ""]
    L += fresh_section(A, B, metas.get("fresh", {}))
    L += ["## A2 — format mutations", ""]
    if before:
        L += ["### Measured, traced, fixed, measured again", "",
              f"The first A2 run (commit `{before.get('commit')}`) caught {b_x2}/15. Every one of the nine misses was "
              "traced from its per-mutation diagnosis to the line of reader code that dropped the value, fixed there, "
              "and the whole A2 suite run again from an empty database. The fix is never in the mutation or the check's "
              "target; it is in the reader, and the full pipeline on the untouched samples gives the same report as "
              "before the fixes (0 observations moved).", "",
              "**Read the after-number with this in mind:** the fixes were found *from* these fifteen mutations, so the "
              "second run measures the reader on cases it has now been shown. The fixes are general — one number "
              "parser, one set of chainage patterns, header synonyms, case-insensitive labels, line and page joins — "
              "but the honest test of that is a fresh set of format mutations the fixes were not built from. That "
              "set is A2-fresh, above: its score is the generalisation number; 15/15 here is a regression floor.", "",
              "| ID | Format | Before | After | Where the value was lost | Fix |",
              "|---|---|---|---|---|---|"]
        for m in FORMAT:
            lost, fix = FIX_NOTES.get(m.id, ("—", "—"))
            L.append(f"| {m.id} | {m.kind} | {'detected' if before['a2'].get(m.id) else 'missed'} | {_yn(A.get(m.id))} "
                     f"| {lost} | {fix} |")
        L += ["",
              "**The architecture fix behind X10.** R-09 kept its own chainage pattern beside a central "
              "`parse_chainage` that already read `136.320`. A sweep of the code found the same habit in eleven places "
              "for chainage, eight for numbers and three for dates. `app/model/normalise.py` is now the only place those "
              "patterns are written: checks build their row patterns from its fragments (`CH_ROW` where the position "
              "already proves a chainage, `CH_TEXT` in free prose where a dotted chainage cannot be told from a decimal, "
              "`CH_DEC` for stations with decimal metres; `NUM`, `NUM_GROUPED`, `parse_number`, `first_number`; "
              "`DATE_DMY`, `DATE_ORDINAL`).", "",
              "**X04 is different from the other eight.** Before the fix the system did not just go quiet, it said "
              "wrong things: the renamed radius header made R-12 and T-02 emit changed findings and P-05 report "
              "'no Curve Report loaded' although the workbook was loaded. After the fix, two controls (header renamed, "
              "no value changed):"]
        for hid, h in HEADER_CHECKS.items():
            r = header.get(hid)
            if r:
                L.append(f"- **{hid}** — {h}: {len(r['changed'])} observations changed; new or changed findings: "
                         f"{', '.join(r['finding_new']) or 'none'}" + (f". Changed: " + "; ".join(
                             f"{c[0]} {c[1]} — {c[2]}" for c in r["changed"][:6]) if r["changed"] else "") + ".")
        L += ["",
              "A header the reader recognises (H1) now changes nothing. A header it cannot recognise (H2) loses the "
              "curves; the checks that need them now say so in their own words ('… is loaded, but no horizontal curve "
              "with a radius was read from it — the column headers were not recognised') and become not-evaluable, "
              "instead of passing on nothing (P-02 had vanished, RL-01 claimed 'R_min 0/0 agrees') or blaming a "
              "missing document. R-12 and T-02 are not new findings: they are the baseline findings with their Curve "
              "Report part withdrawn — identical claims about the drawings and the schedules, R-12's 'project minimum "
              "radius' column now reads 'unknown (Curve Report curves not read)' instead of a blank that reads as 'no', "
              "and T-02 no longer says '0 of 0 Curve Report curves are designed below 100 km/h'.", "",
              "## Passing on nothing — the empty-input sweep", "",
              "RL-01's 'R_min 0/0 agrees' was not alone. `tests/test_empty_input.py` (permanent) runs every check on "
              "thin input — no documents; documents with blank pages and their files gone; one assertion of each kind; "
              "and the real documents with one needed column removed — and fails on any PASS there, on any observation "
              "that states '0 of 0', and on any crash. On the real case, 88 columns the checks read were removed one at "
              "a time.", "",
              "Passing on nothing, now not-evaluable: P-09 (0 priced rows), R-12 (0 groups), P-17 (0 values), "
              "TPL-01 (689 blank pages), T-09 (workbooks never profiled), T-10 (no growth-rate derivation read), "
              "P-05 (0 of 0 HIPs), RL-01 (K_min 0/0 as well as R_min), P-02 (vanished instead of saying why).", "",
              "Worse than passing on nothing — a missing value read as a difference or as agreement: **I-15 passed** "
              "with the measurement lengths removed (the full case reports a finding there); **P-05 reported "
              "'R differs'** for HIPs whose radius was simply not read; **P-15 reported 'quantity ≠ Say'** for abstract "
              "items whose quantity was not read. A value not read is now 'not compared', never a mismatch and never "
              "a match.", "",
              "Crashes on thin input, fixed: quantity (a side block without its value cell; a row without its block "
              "label; consumers without a BOQ item), geometry and divided (a vertical curve without both grades; no "
              "grade read at all, P-14; a curve without its PI station), schedule_d (a curve without a stated R_min), drawings (evidence for a "
              "field not read), consistency R-11 (issued intervals without a TCS code), arithmetic (an assertion outside any table).", "",
              "The gate's pass count is a count of claims. After the sweep, none of them is a claim about nothing; "
              "the full pipeline on the real samples gives the same report as before (0 observations moved).", ""]
    _table(L, FORMAT, A, B, "A2")
    L += ["## A1 — value mutations", ""]
    _table(L, CATALOGUE, A, B, "A1")
    L += ["## Controls", ""]
    for line in (_base_line(A.get("baseline"), f"Baseline for A1 (commit {mv.get('commit', '?')})"),
                 _base_line(A.get("baseline-format"), f"Baseline for A2 (commit {mf.get('commit', '?')})")):
        if line:
            L.append(line)
    for nm in NULLS:
        r = A.get(nm.id)
        if r:
            L.append(f"- **{nm.id}** ({nm.file}, {nm.what}): "
                     + (f"error — {r['error'][:160]}" if r.get("error") else
                        f"{r.get('n_moved', '?')} observations moved" + (" — harness defect" if r.get("n_moved") else "")) + ".")
    for bid, lab in (("B-null", "A1"), ("B-null-format", "A2")):
        bn = B.get(bid)
        if bn:
            L.append(f"- **Suite B null ({lab} baseline):** every check re-run on an untouched copy of the baseline "
                     f"database: report {'identical' if bn.get('identical') else 'DIFFERS'}.")
    for lab, mm in (("A1", mv), ("A2", mf)):
        if mm.get("samples_untouched") is not None:
            L.append(f"- **samples/ untouched ({lab} run):** SHA-256 of all {mm.get('n_samples', '?')} files before and "
                     f"after {'identical' if mm['samples_untouched'] else 'DIFFER — investigate'}.")
    for lab, mm in (("A1", mv), ("A2", mf)):
        if mm.get("wall_note") or mm.get("seconds"):
            L.append(f"- {lab} run: " + (mm.get("wall_note") or f"wall time {mm['seconds'] / 3600:.1f} h with "
                     f"{mm.get('workers', '?')} Suite A workers; a Suite A run took {mm.get('a_median_min', '?')} min (median)."))
    if errs:
        L += ["", "## Errors", ""] + [f"- {s} {i}: {res[(s, i)]['error'][:300]}" for s, i in errs]
    L += ["", "## Notes on method", "",
          "- **Format ops (A2).** PDF: the target span is redacted and re-set in a base-14 face (split over two "
          "lines, joined into the neighbouring cell, turned 90°, bold capitals, or the rows moved to a page inserted "
          "after it, header repeated or not). Workbook: the sheet XML is edited directly (a text cell, a merge, a "
          "renamed header, an empty row with every row below renumbered). Each op re-reads the file and must find "
          "what it wrote before the run proceeds; a failed check is a harness error, never a miss.",
          "- Workbook cells are rewritten in the sheet XML only; formulas that depend on the cell keep their cached "
          "values (no spreadsheet engine recalculates them).",
          "- A1 PDF spans are rewritten whole, in a base-14 face at the original baseline, size and direction. Null "
          "controls N01–N03 show the round trip moves nothing.",
          "- Suite B rewrites only assertions and page text. Entities, records and anything else derived at ingest "
          "keep the reader's values, and a check that reads the source file at validation time still reads the "
          "original file.",
          "- P-17 (absolute superelevation ≤ 7 %, IRC:SP:84) was added with A2. In the final A1 run S01–S03 (e = 9 %) "
          "are reported by P-17 as well as by their target checks R-12 and P-06; a 9 % curve with no peer is now "
          "caught by P-17 alone.",
          "",
          "## Reproduce", "", "```",
          ".venv\\Scripts\\python -m harness.mutate.overnight --catalogue value",
          ".venv\\Scripts\\python -m harness.mutate.overnight --catalogue format",
          ".venv\\Scripts\\python -m harness.mutate.overnight --catalogue fresh",
          "```", "",
          "Needs `samples/` (gitignored). Results are kept in `data/mutation_run/results.jsonl` (gitignored: they "
          "carry finding text from the DPR).", ""]
    return "\n".join(L)


def _metas() -> dict:
    out = {}
    for k, name in (("value", "meta.json"), ("format", "meta_format.json"), ("fresh", "meta_fresh.json")):
        f = RUN_DIR / name
        out[k] = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="harness.mutate.overnight")
    ap.add_argument("--only", nargs="*", help="mutation ids (default: all 30)")
    ap.add_argument("--suite", choices=("both", "a", "b"), default="both")
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--no-nulls", action="store_true")
    ap.add_argument("--fresh", action="store_true", help="discard stored results first")
    ap.add_argument("--report-only", action="store_true")
    ap.add_argument("--samples", default=str(config.SAMPLES_DIR))
    ap.add_argument("--catalogue", choices=("value", "format", "fresh"), default="value",
                    help="value: the 30 value mutations (A1); format: the 15 format mutations (A2), own baseline; "
                         "fresh: 15 new format mutations (A2-fresh), own baseline")
    args = ap.parse_args(argv)
    meta_path = RUN_DIR / {"format": "meta_format.json", "fresh": "meta_fresh.json"}.get(args.catalogue, "meta.json")
    if args.report_only:
        OUT.write_text(write_report(_metas()), encoding="utf-8")
        print(f"wrote {OUT}")
        return 0
    samples = Path(args.samples)
    RUN_DIR.mkdir(parents=True, exist_ok=True)
    if args.fresh and RESULTS.exists():
        RESULTS.unlink()
    t0 = time.time()
    before = digests(samples)
    log(f"samples/: {len(before)} files hashed; commit {_git()}; python {PY}")
    fmt = args.catalogue in ("format", "fresh")
    pool_ = {"format": FORMAT, "fresh": FRESH}.get(args.catalogue, CATALOGUE)
    cat = [m for m in pool_ if not args.only or m.id in args.only]
    sfx = {"format": "_format", "fresh": "_fresh"}.get(args.catalogue, "")
    base_id = "baseline" + {"format": "-format", "fresh": "-fresh"}.get(args.catalogue, "")
    base_dir = RUN_DIR / f"baseline_data{sfx}"
    base_json = RUN_DIR / f"baseline_report{sfx}.json"
    if base_json.exists() and (base_dir / "pramaan.db").exists() and not args.fresh:
        base = json.loads(base_json.read_text(encoding="utf-8"))
        log("baseline: reusing the stored Suite A baseline")
    else:
        log("baseline: full pipeline on an unmutated copy …")
        rec = pipeline("baseline", samples, None, keep=base_dir)
        if "report" not in rec:
            log(f"baseline FAILED: {rec.get('error')}")
            save(dict(rec, suite="A", id=base_id))
            return 1
        base = rec.pop("report")
        base_json.write_text(json.dumps(base, ensure_ascii=False), encoding="utf-8")
        save(dict(rec, suite="A", id=base_id, counts=base["counts"]))
        log(f"baseline: {base['counts']} in {rec['seconds']} s")
    a_jobs = cat + ([] if fmt else [n for n in NULLS if not args.no_nulls and (not args.only or n.id in args.only)])
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futs = []
        if args.suite in ("both", "a"):
            futs = [pool.submit(suite_a_one, m, samples, base) for m in a_jobs]
        if args.suite in ("both", "b"):
            suite_b(base_dir, base, samples, cat, "B-null" + {"format": "-format", "fresh": "-fresh"}.get(args.catalogue, ""))  # this thread, alongside A
        for f in futs:
            f.result()
    after = digests(samples)
    res = load_results()
    secs = sorted(r["seconds"] for (s, i), r in res.items() if s == "A" and i in {m.id for m in cat} and "seconds" in r)
    meta = dict(finished=datetime.now().strftime("%d %b %Y %H:%M"), commit=_git(), seconds=round(time.time() - t0),
                workers=args.workers, samples_untouched=before == after, n_samples=len(before),
                a_median_min=round(secs[len(secs) // 2] / 60, 1) if secs else None)
    meta_path.write_text(json.dumps(meta), encoding="utf-8")
    OUT.write_text(write_report(_metas()), encoding="utf-8")
    log(f"samples/ untouched: {before == after}; wrote {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
