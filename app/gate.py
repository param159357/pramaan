"""The answer-sheet gate, the normalised run report and the adjudication export.

  gate             docs/EXPECTED.yaml holds the 47 checks of build plan §6. Each entry either carries
                   a `probe` (which code check answers it and what its observation must say) or it
                   does not, and then it is NOT_IMPLEMENTED. A probe never defaults to PASS: the
                   observation must exist, have the expected status, and contain every expected figure;
                   a PASS entry must pin at least one count (a pass over nothing is not a pass).
  report           every observation of a case as JSON, with doc ids shown as filenames and the
                   case id normalised out, so two runs can be diffed.
  export-findings  one CSV row per finding with its first cited location; verdict/reason left blank.
"""
from __future__ import annotations

import csv
import json
import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path

import yaml

NOT_IMPLEMENTED, PASS, FAIL = "NOT_IMPLEMENTED", "PASS", "FAIL"


@dataclass
class GateResult:
    id: str
    kind: str          # FIND | PASS (what the answer sheet expects the check to do)
    expected: str
    got: str
    result: str        # PASS | FAIL | NOT_IMPLEMENTED


def load_expected(path: str | Path) -> list[dict]:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    return data["checks"]


def _obs_text(o: dict) -> str:
    return " ".join(str(o.get(k) or "") for k in ("title", "summary", "detail"))


def _short(s: str, n: int = 70) -> str:
    s = re.sub(r"\s+", " ", s).strip()
    return s if len(s) <= n else s[: n - 1] + "…"


def evaluate(con: sqlite3.Connection, case_id: str, spec: dict) -> GateResult:
    # `pinned`: what the probe actually verifies, where it was recounted and differs from the plan's wording
    kind, expected = spec["kind"], str(spec.get("pinned") or spec["expected"])
    probe = spec.get("probe")
    if not probe:
        return GateResult(spec["id"], kind, expected, "no check in code", NOT_IMPLEMENTED)
    if kind == "PASS" and not any(re.search(r"\d", r) for r in probe.get("require", [])):
        # a pass that does not say how many items it checked could be a pass over none
        return GateResult(spec["id"], kind, expected, "probe pins no count: a PASS must require how many items "
                          "were checked", FAIL)
    codes = probe["code_check"]
    codes = [codes] if isinstance(codes, str) else list(codes)
    q = ",".join("?" * len(codes))
    obs = [dict(r) for r in con.execute(
        f"SELECT check_id, status, title, summary, detail FROM observations WHERE case_id=? AND check_id IN ({q})"
        " ORDER BY check_id, status, title", [case_id, *codes])]
    if probe.get("select"):
        sel = re.compile(probe["select"])
        obs = [o for o in obs if sel.search(o["title"] or "")]
    label = "/".join(codes)
    if not obs:
        return GateResult(spec["id"], kind, expected, f"{label}: no observation", FAIL)
    want = probe["status"]
    hits = [o for o in obs if o["status"] == want]
    if probe.get("all_status") and len(hits) != len(obs):
        bad = next(o for o in obs if o["status"] != want)
        return GateResult(spec["id"], kind, expected, f"{label} {bad['status']}: {_short(bad['title'])}", FAIL)
    if len(hits) < probe.get("min_count", 1):
        o = obs[0]
        got = (f"{label}: {len(hits)} {want} of {probe['min_count']} needed" if hits
               else f"{label} {o['status']}: {_short(o['title'])}")
        return GateResult(spec["id"], kind, expected, got, FAIL)
    text = " ".join(_obs_text(o) for o in hits)
    missing = [r for r in probe.get("require", []) if not re.search(r, text)]
    got = "; ".join(_short(o["title"], 70 if len(hits) == 1 else 40) for o in hits[:3])
    if missing:
        return GateResult(spec["id"], kind, expected, f"{got}  [missing: {' | '.join(missing)}]", FAIL)
    return GateResult(spec["id"], kind, expected, got, PASS)


def run_gate(con: sqlite3.Connection, case_id: str, expected_path: str | Path) -> tuple[list[GateResult], dict]:
    results = [evaluate(con, case_id, s) for s in load_expected(expected_path)]
    summ = {}
    for kind in ("FIND", "PASS"):
        rs = [r for r in results if r.kind == kind]
        summ[kind] = dict(total=len(rs), passed=sum(r.result == PASS for r in rs),
                          failed=sum(r.result == FAIL for r in rs),
                          not_implemented=sum(r.result == NOT_IMPLEMENTED for r in rs))
    return results, summ


# ---- normalised report -----------------------------------------------------------------

def _doc_names(con: sqlite3.Connection, case_id: str) -> dict[str, str]:
    return {r["doc_id"]: r["filename"] for r in con.execute(
        "SELECT doc_id, filename FROM documents WHERE case_id=?", (case_id,))}


def report(con: sqlite3.Connection, case_id: str) -> dict:
    names = _doc_names(con, case_id)
    pat = re.compile("|".join(map(re.escape, sorted(names, key=len, reverse=True)))) if names else None

    def norm(v):
        if isinstance(v, str):
            if pat:
                v = pat.sub(lambda m: f"doc:{names[m.group(0)]}", v)
            return v.replace(case_id, "<case>")
        if isinstance(v, list):
            return [norm(x) for x in v]
        if isinstance(v, dict):
            return {k: norm(x) for k, x in v.items()}
        return v

    rows = []
    for r in con.execute("SELECT * FROM observations WHERE case_id=?", (case_id,)):
        d = dict(r)
        d.pop("case_id")     # obs_id stays: doc ids are now derived from case + filename, so it is stable
        for k in ("detail", "evidence"):
            d[k] = json.loads(d[k]) if d[k] else None
        rows.append(norm(d))
    rows.sort(key=lambda d: json.dumps(d, sort_keys=True, ensure_ascii=False))
    docs = sorted((r["filename"], r["sha256"], r["status"]) for r in con.execute(
        "SELECT filename, sha256, status FROM documents WHERE case_id=?", (case_id,)))
    counts: dict[str, int] = {}
    for d in rows:
        counts[d["status"]] = counts.get(d["status"], 0) + 1
    return dict(documents=[dict(filename=f, sha256=h, status=s) for f, h, s in docs],
                counts=counts, observations=rows)


# ---- adjudication export -----------------------------------------------------------------

EXPORT_COLUMNS = ["finding_id", "check_id", "severity", "claim", "doc", "page", "cell", "code_clause",
                  "suggested_action", "verdict", "reason"]


def export_findings(con: sqlite3.Connection, case_id: str, out: str | Path) -> int:
    names = _doc_names(con, case_id)
    rows = []
    for o in con.execute("SELECT obs_id, check_id, title, evidence, severity, code_clause, suggested_action FROM observations"
                         " WHERE case_id=? AND status='finding' ORDER BY check_id, title", (case_id,)):
        evs = json.loads(o["evidence"] or "[]")
        e = evs[0] if evs else {}
        doc = names.get(e.get("doc_id")) or e.get("doc") or ""
        cell = f"{e['sheet']}!{e['cell']}" if e.get("sheet") and e.get("cell") else (e.get("cell") or "")
        rows.append(dict(finding_id=o["obs_id"], check_id=o["check_id"], severity=o["severity"] or "",
                         claim=o["title"], doc=doc, code_clause=o["code_clause"] or "",
                         suggested_action=o["suggested_action"] or "",
                         page=e.get("page_no") if e.get("page_no") is not None else "",
                         cell=cell, verdict="", reason=""))
    p = Path(out)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", newline="", encoding="utf-8-sig") as f:   # BOM so Excel reads ≠, Σ, – correctly
        w = csv.DictWriter(f, fieldnames=EXPORT_COLUMNS)
        w.writeheader()
        w.writerows(rows)
    return len(rows)
