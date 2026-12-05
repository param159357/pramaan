"""Command line: python -m app.cli <command>

  init-db                         create the SQLite schema
  ingest <files…> [--case ID]     create a case (or reuse one); load xlsx/pdf/pptx, resolve, validate
  validate <case_id> [--all]      re-run every check and print the observations
  explore <case_id> [--type T]    print the model explorer: entities by chainage
  entity <case_id> <entity_key>   every assertion of one entity with sheet and cell
  gate [--case ID] [--expected Y]  the 47-check answer sheet (docs/EXPECTED.yaml), one line per check
  report [--case ID] --out F       every observation as normalised JSON, for determinism diffs
  export-findings [--case ID]      every finding as CSV for hand adjudication (verdict/reason blank)
"""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

from app import config, db
from app.model import store
from app.model.normalise import format_chainage


def cmd_init_db(args) -> int:
    p = db.init_db(args.db)
    print(f"initialised {p}")
    return 0


SUPPORTED = (".xlsx", ".pdf", ".pptx", ".kmz")


def _case_arg(args) -> str:
    case = getattr(args, "case_opt", None) or getattr(args, "case", None)
    if not case:
        raise SystemExit("a case id is required (positional or --case)")
    return case


def cmd_ingest(args) -> int:
    db.init_db(args.db)
    con = db.connect(args.db)
    srcs: list[Path] = []
    for f in args.files:
        p = Path(f)
        if p.is_dir():   # a folder: every file in it, in name order so two runs ingest identically
            for c in sorted(p.iterdir(), key=lambda x: x.name.lower()):
                if not c.is_file():
                    continue
                if c.suffix.lower() in SUPPORTED:
                    srcs.append(c)
                else:
                    print(f"  skipped {c.name}: no reader for {c.suffix or 'this file type'}")
        else:
            srcs.append(p)
    missing = [str(p) for p in srcs if not p.exists()]
    if missing:
        print(f"no such file: {', '.join(missing)}", file=sys.stderr)
        return 2
    if not srcs:
        print("nothing to ingest", file=sys.stderr)
        return 2
    # the case is named for the project: --name, else the folder that was ingested, else the first file
    folders = [Path(f).resolve() for f in args.files if Path(f).is_dir()]
    name = args.name or (folders[0].name if folders else srcs[0].stem)
    case_id = args.case or store.create_case(con, name)
    if args.case and not con.execute("SELECT 1 FROM cases WHERE case_id=?", (case_id,)).fetchone():
        store.create_case(con, name, case_id=case_id)
    dest_dir = config.UPLOAD_DIR / case_id
    dest_dir.mkdir(parents=True, exist_ok=True)
    print(f"case {case_id}")
    for i, src in enumerate(srcs):
        dest = dest_dir / src.name
        if src.resolve() != dest.resolve():
            shutil.copy2(src, dest)
        doc_id = store.add_document(con, case_id, dest, src.name)
        stats = store.ingest_document(con, case_id, doc_id, validate=(i == len(srcs) - 1))
        print(f"  {src.name}  doc {doc_id}")
        for k, v in stats.items():
            print(f"    {k}: {v}")
    return 0


def cmd_validate(args) -> int:
    from app.validate.run import run_all
    con = db.connect(args.db)
    case = _case_arg(args)
    print(run_all(con, case))
    for o in store.list_observations(con, case, None if args.all else "finding"):
        flag = o["priority"] if o["status"] == "finding" else o["status"].upper()
        print(f"  {o['check_id']:7} {flag:11} {o['confidence_band']:6} {o['title']}")
    return 0


def cmd_explore(args) -> int:
    con = db.connect(args.db)
    rows, total = store.list_entities(con, args.case, args.type, args.q, args.limit, args.offset,
                                      include_keyed=not args.chainage_only)
    print(f"{total} entities" + (f" of type {args.type}" if args.type else ""))
    print(f"{'chainage':>21}  {'datum':7} {'type':18} {'n':>3}  key")
    for e in rows:
        ch = format_chainage(e["ch_from_m"])
        if e["ch_to_m"] is not None and e["ch_to_m"] != e["ch_from_m"]:
            ch += f"–{format_chainage(e['ch_to_m'])}"
        flag = "  [outside extent]" if e["in_extent"] == 0 else ""
        print(f"{ch:>21}  {e['datum'] or '-':7} {e['entity_type']:18} {e['n_assertions']:>3}  {e['entity_key']}{flag}")
    return 0


def cmd_entity(args) -> int:
    con = db.connect(args.db)
    e, assertions, res = store.entity_detail(con, args.case, args.key)
    if not e:
        print("no such entity", file=sys.stderr)
        return 2
    print(f"{e['entity_key']}  type={e['entity_type']}  datum={e['datum']}  "
          f"ch={format_chainage(e['ch_from_m'])}–{format_chainage(e['ch_to_m'])}")
    for r in res:
        print(f"  record {r['record_id']}  {r['tier']} score={r['score']}  ({r['reason']})")
    for a in assertions:
        print(f"  {a['sheet']}!{a['cell']:7} {a['attribute']:32} {str(a['value_raw'])[:40]:40} "
              f"norm={a['value_norm']} {a['unit'] or ''} datum={a['datum'] or '-'}")
    return 0


def _resolve_case(con, args) -> str:
    """--case if given, else the database's only case."""
    if args.case:
        return args.case
    ids = [r[0] for r in con.execute("SELECT case_id FROM cases ORDER BY case_id")]
    if len(ids) != 1:
        raise SystemExit(f"--case is required ({len(ids)} cases in the database: {', '.join(ids) or 'none'})")
    return ids[0]


def cmd_gate(args) -> int:
    from app.gate import run_gate
    con = db.connect(args.db)
    case = _resolve_case(con, args)
    results, summ = run_gate(con, case, args.expected)
    for r in results:
        print(f"{r.id:5} {r.kind:4}  expect {r.expected[:52]:52}  got {r.got[:90]:90}  {r.result}")
    f, p = summ["FIND"], summ["PASS"]
    ni = f["not_implemented"] + p["not_implemented"]
    fail = f["failed"] + p["failed"]
    print(f"SUMMARY  FIND {f['passed']}/{f['total']}   PASS {p['passed']}/{p['total']}   "
          f"total {f['passed'] + p['passed']}/{f['total'] + p['total']}   "
          f"(FAIL {fail}, NOT_IMPLEMENTED {ni})")
    if args.out:
        import json
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(json.dumps(dict(summary=summ, checks=[r.__dict__ for r in results]),
                                             indent=2, ensure_ascii=False), encoding="utf-8")
    return 0


def cmd_report(args) -> int:
    import json
    from app.gate import report
    con = db.connect(args.db)
    rep = report(con, _resolve_case(con, args))
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(rep, indent=1, sort_keys=True, ensure_ascii=False), encoding="utf-8")
    print(f"wrote {args.out}: {rep['counts']}")
    return 0


def cmd_export_findings(args) -> int:
    from app.gate import export_findings
    con = db.connect(args.db)
    n = export_findings(con, _resolve_case(con, args), args.out)
    print(f"wrote {args.out}: {n} findings")
    return 0


TIER_SETS = {"T1": ("T1",), "T1+T2": ("T1", "T2"), "T1-T3": ("T1", "T2", "T3"),
             "T1-T4": ("T1", "T2", "T3", "T4")}


def run_handcheck(xlsx: str, fixture: str) -> dict[str, dict]:
    from app.ingest.load import load_records
    from app.ingest.workbook import profile_workbook
    from app.model.handcheck import evaluate, load_items
    from app.model.resolve import resolve_all
    profiles, _ = profile_workbook(xlsx, "hc")
    records, _ = load_records("hc", "hc", profiles)
    items = load_items(fixture)
    out = {}
    for name, tiers in TIER_SETS.items():
        _, res = resolve_all(records, tiers=tiers)
        out[name] = evaluate(items, records, res)
    return out


def cmd_handcheck(args) -> int:
    results = run_handcheck(args.file, args.fixture)
    active = "+".join(config.RESOLUTION_TIERS) if len(config.RESOLUTION_TIERS) <= 2 else None
    print(f"{'tiers':8} {'precision':>10} {'correct/decided':>16} {'unsure':>7} {'merge precision':>16}")
    for name, r in results.items():
        mp = "—" if r["merge_precision"] is None else f"{r['merge_precision']:.0%} ({r['merges_checked']})"
        mark = "  ← active" if name == active else ""
        print(f"{name:8} {r['accuracy']:>10.0%} {r['correct']:>7}/{r['n_decided']:<8} {r['n_unsure']:>7} {mp:>16}{mark}")
    if args.verbose:
        name = active or "T1-T4"
        print(f"\nitems under {name}:")
        for o in results[name]["outcomes"]:
            flag = {True: "ok  ", False: "MISS", None: "--  "}[o.correct]
            print(f"  {flag} #{o.item.item:<3} {o.item.verdict:9} {o.detail:18} {' ; '.join(o.item.refs)}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="pramaan")
    ap.add_argument("--db", default=str(config.DB_PATH))
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init-db").set_defaults(fn=cmd_init_db)
    p = sub.add_parser("ingest")
    p.add_argument("files", nargs="+")
    p.add_argument("--case")
    p.add_argument("--name")
    p.set_defaults(fn=cmd_ingest)
    p = sub.add_parser("explore")
    p.add_argument("case")
    p.add_argument("--type")
    p.add_argument("--q")
    p.add_argument("--limit", type=int, default=50)
    p.add_argument("--offset", type=int, default=0)
    p.add_argument("--chainage-only", action="store_true")
    p.set_defaults(fn=cmd_explore)
    p = sub.add_parser("entity")
    p.add_argument("case")
    p.add_argument("key")
    p.set_defaults(fn=cmd_entity)
    p = sub.add_parser("validate")
    p.add_argument("case", nargs="?")
    p.add_argument("--case", dest="case_opt")
    p.add_argument("--all", action="store_true", help="include passing and unevaluable checks")
    p.set_defaults(fn=cmd_validate)
    p = sub.add_parser("handcheck")
    p.add_argument("file")
    p.add_argument("--fixture", default=str(config.ROOT / "tests" / "fixtures" / "resolution_handcheck.csv"))
    p.add_argument("-v", "--verbose", action="store_true")
    p.set_defaults(fn=cmd_handcheck)
    p = sub.add_parser("gate", help="run the 47-check answer sheet against a case")
    p.add_argument("--case")
    p.add_argument("--expected", default=str(config.ROOT / "docs" / "EXPECTED.yaml"))
    p.add_argument("--out", help="also write the results as JSON")
    p.set_defaults(fn=cmd_gate)
    p = sub.add_parser("report", help="every observation as normalised JSON (for determinism diffs)")
    p.add_argument("--case")
    p.add_argument("--out", required=True)
    p.set_defaults(fn=cmd_report)
    p = sub.add_parser("export-findings", help="one CSV row per finding for adjudication")
    p.add_argument("--case")
    p.add_argument("--out", default=str(config.ROOT / "out" / "adjudication.csv"))
    p.set_defaults(fn=cmd_export_findings)
    args = ap.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    raise SystemExit(main())
