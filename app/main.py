"""FastAPI app: cases, upload, case view, model explorer.

Run:  uvicorn app.main:app --reload
"""
from __future__ import annotations

import json
import mimetypes
import re
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app import config, db
from app.model import store
from app.model.normalise import format_chainage

WEB = Path(__file__).parent / "web"
mimetypes.add_type("text/javascript", ".mjs")  # Windows registry often maps .mjs to text/plain
templates = Jinja2Templates(directory=str(WEB / "templates"))
templates.env.filters["ch"] = format_chainage
templates.env.filters["fromjson"] = lambda s: json.loads(s) if s else []
# figures inside running text: Rs amounts, chainages, Sheet!A1 cells, then bare numbers (not ids like IRC:SP:84,
# R-06, p51 or 2-lane). Runs on escaped text, so '#' and '&' are excluded to leave entities like &#39; alone.
_FIGURE = re.compile(r"Rs\.?\s?\d[\d,]*(?:\.\d+)?(?:\s?(?:Cr|crore|lakh)\b)?"
                     r"|(?<![\w.])\d{1,3}\+\d{3}(?:\.\d+)?"
                     r"|\b[A-Z][\w()-]*!\$?[A-Z]{1,3}\$?\d+\b"
                     r"|(?<![\w:./+#&-])\d[\d,]*(?:\.\d+)?%?(?![\w-])")


def monofy(text) -> "Markup":
    from markupsafe import Markup, escape
    return Markup(_FIGURE.sub(lambda m: f'<span class="fig">{m.group(0)}</span>', str(escape(text or ""))))


templates.env.filters["monofy"] = monofy
templates.env.globals["decisions"] = {"accept": "Accepted", "reject": "Rejected", "ask": "Asked consultant"}
templates.env.globals["families"] = {"reconciliation": "Reconciliation", "technical": "Technical",
                                     "internal": "Internal consistency", "completeness": "Completeness",
                                     "template": "Template"}

SAFE_NAME = re.compile(r"[^A-Za-z0-9._() &+-]")
ACCEPTED = (".xlsx", ".pdf", ".pptx", ".kmz")
PAGE = 100


def create_app(db_path: str | Path | None = None) -> FastAPI:
    app = FastAPI(title="PRAMAAN")
    app.state.db_path = Path(db_path or config.DB_PATH)
    db.init_db(app.state.db_path)
    app.mount("/static", StaticFiles(directory=str(WEB / "static")), name="static")

    def con():
        return db.connect(app.state.db_path)

    def _case(c, case_id: str):
        case = c.execute("SELECT * FROM cases WHERE case_id=?", (case_id,)).fetchone()
        if not case:
            raise HTTPException(404, "no such case")
        return case

    @app.get("/", response_class=HTMLResponse)
    def index(request: Request):
        """Step 1: one drop zone for the whole DPR folder."""
        return templates.TemplateResponse(request, "index.html", dict(cases=store.list_cases(con()), step="upload",
                                                                      accepted=ACCEPTED))

    @app.post("/upload")
    async def upload_folder(files: list[UploadFile] = File(...), folder: str = Form("")):
        """A dropped folder becomes a case; the pipeline runs in the background and step 2 watches it."""
        from app.web import screens
        keep = [f for f in files if Path(f.filename or "").suffix.lower() in ACCEPTED]
        if not keep:
            raise HTTPException(400, f"nothing readable in the folder (accepted: {', '.join(ACCEPTED)})")
        c = con()
        name = (folder or "").strip() or Path(keep[0].filename or "DPR").stem
        cid = store.create_case(c, name)
        dest_dir = app.state.db_path.parent / "uploads" / cid
        dest_dir.mkdir(parents=True, exist_ok=True)
        paths = []
        for f in sorted(keep, key=lambda f: Path(f.filename or "").name.lower()):  # name order: two runs identical
            dest = dest_dir / SAFE_NAME.sub("_", Path(f.filename or "upload").name)
            dest.write_bytes(await f.read())
            paths.append(dest)
        screens.start_job(app.state.db_path, cid, paths)
        return RedirectResponse(f"/cases/{cid}/progress", status_code=303)

    @app.get("/cases/{case_id}/progress", response_class=HTMLResponse)
    def progress(request: Request, case_id: str, frag: int = 0):
        """Step 2: live counts while the pipeline reads; polled by HTMX every second."""
        from app.web import screens
        c = con()
        case = _case(c, case_id)
        job = screens.JOBS.get(case_id)
        docs = [dict(r) for r in c.execute("SELECT * FROM documents WHERE case_id=? ORDER BY filename", (case_id,))]
        ctx = dict(case=case, job=job, live=screens.live_counts(c, case_id), docs=docs, step="progress")
        if frag and job and job.stage == "done":
            r = Response(status_code=200)
            r.headers["HX-Redirect"] = f"/cases/{case_id}/coverage"
            return r
        return templates.TemplateResponse(request, "_progress.html" if frag else "progress.html", ctx)

    @app.post("/cases")
    def new_case(name: str = Form(...)):
        cid = store.create_case(con(), name.strip() or "Untitled case")
        return RedirectResponse(f"/cases/{cid}", status_code=303)

    @app.post("/cases/{case_id}/upload")
    async def upload(case_id: str, files: list[UploadFile] | None = File(None),
                     file: UploadFile | None = File(None)):
        c = con()
        if not c.execute("SELECT 1 FROM cases WHERE case_id=?", (case_id,)).fetchone():
            raise HTTPException(404, "no such case")
        files = list(files or []) + ([file] if file is not None else [])  # 'file' is the Day 1 field name
        if not files:
            raise HTTPException(400, "no file uploaded")
        names = [SAFE_NAME.sub("_", Path(f.filename or "upload").name) for f in files]
        bad = [n for n in names if Path(n).suffix.lower() not in ACCEPTED]
        if bad:
            raise HTTPException(400, f"unsupported file type: {', '.join(bad)} (accepted: {', '.join(ACCEPTED)})")
        dest_dir = app.state.db_path.parent / "uploads" / case_id
        dest_dir.mkdir(parents=True, exist_ok=True)
        for i, (f, name) in enumerate(zip(files, names)):
            dest = dest_dir / name
            dest.write_bytes(await f.read())
            doc_id = store.add_document(c, case_id, dest, name)
            # validate once, after the last document, not after each
            store.ingest_document(c, case_id, doc_id, validate=(i == len(files) - 1))
        return RedirectResponse(f"/cases/{case_id}", status_code=303)

    @app.get("/cases/{case_id}/findings", response_class=HTMLResponse)
    def findings(request: Request, case_id: str, sev: list[str] = Query(default=[]), doc: str = "",
                 fam: str = "", status: str = "finding"):
        """Step 5: every finding in verify-first order. Severity and confidence are separate columns."""
        from app.web import screens
        c = con()
        case = _case(c, case_id)
        if status != "finding":   # the other observation kinds live on the coverage and self-check screens
            return RedirectResponse(f"/cases/{case_id}/{'self-check' if status == 'pass' else 'coverage'}",
                                    status_code=303)
        items = screens.findings(c, case_id)
        all_docs = sorted({d for i in items for d in i["docs"]})
        all_fams = sorted({i["o"]["family"] for i in items})
        rows = [i for i in items if (not sev or i["severity"] in sev) and (not doc or doc in i["docs"])
                and (not fam or i["o"]["family"] == fam)]
        ctx = dict(case=case, rows=rows, items=items, sev=sev, doc=doc, fam=fam, all_docs=all_docs,
                   all_fams=all_fams, counts=screens.severity_counts(items), severities=screens.SEVERITIES,
                   reviewed=sum(1 for i in items if i["review"]), step="findings")
        tpl = "_findings_rows.html" if request.headers.get("HX-Request") and request.headers.get("HX-Target") == "rows" \
            else "findings.html"
        return templates.TemplateResponse(request, tpl, ctx)

    def _viewer_ctx(c, case_id: str, ev: dict | None) -> dict:
        """What the right-hand pane needs to show one cited value where it was printed."""
        from app.web import screens
        if not ev or not ev.get("doc_id"):
            return dict(ev=ev, d=None, kind="none")
        d = c.execute("SELECT * FROM documents WHERE doc_id=? AND case_id=?", (ev["doc_id"], case_id)).fetchone()
        if not d:
            return dict(ev=ev, d=None, kind="error", error="The cited document is not in this case.")
        if d["kind"] == "xlsx" and ev.get("sheet") and ev.get("cell"):
            try:
                return dict(ev=ev, d=d, kind="xlsx", grid=screens.cell_grid(c, dict(d), ev["sheet"], ev["cell"]))
            except (KeyError, ValueError, OSError) as exc:
                return dict(ev=ev, d=d, kind="error", error=f"Could not open {ev['sheet']}!{ev['cell']}: {exc}")
        if d["kind"] == "pdf" and ev.get("page_no"):
            n = c.execute("SELECT COUNT(*) FROM pages WHERE doc_id=?", (d["doc_id"],)).fetchone()[0]
            return dict(ev=ev, d=d, kind="pdf", pages=n or None)
        if d["kind"] == "pptx" and ev.get("page_no"):
            from html import escape
            row = c.execute("SELECT text FROM pages WHERE doc_id=? AND page_no=?", (d["doc_id"], ev["page_no"])).fetchone()
            text = escape(row["text"] if row else "")
            v = escape(str(ev.get("value") or ""))
            if v:
                # a short value such as a serial "5" would otherwise mark the first "5" anywhere (inside
                # "56.230 km"); prefer the value as a whole token at the start of a row, then as a whole token
                tok = re.escape(v)
                for rx in (rf"(?m)^(\s*)({tok})(?![\w.])", rf"(^|(?<![\w.]))({tok})(?![\w.])", rf"()({tok})"):
                    m = re.search(rx, text)
                    if m:
                        text = text[:m.start(2)] + f"<mark>{m.group(2)}</mark>" + text[m.end(2):]
                        break
            return dict(ev=ev, d=d, kind="slide", slide_html=text)
        return dict(ev=ev, d=d, kind="none")

    def _obs(c, case_id: str, obs_id: str):
        o = c.execute("SELECT * FROM observations WHERE case_id=? AND obs_id=?", (case_id, obs_id)).fetchone()
        if not o:
            raise HTTPException(404, "no such observation")
        return o

    @app.get("/cases/{case_id}/review")
    def review_start(case_id: str):
        """Step 6 from the nav: the first finding not yet reviewed, in verify-first order."""
        from app.web import screens
        c = con()
        _case(c, case_id)
        items = screens.findings(c, case_id)
        rv = screens.reviews(c, case_id)
        first = next((i for i in items if i["o"]["obs_id"] not in rv), items[0] if items else None)
        if not first:
            return RedirectResponse(f"/cases/{case_id}/findings", status_code=303)
        return RedirectResponse(f"/cases/{case_id}/findings/{first['o']['obs_id']}", status_code=303)

    @app.get("/cases/{case_id}/findings/{obs_id}", response_class=HTMLResponse)
    def finding(request: Request, case_id: str, obs_id: str, ev: int | None = None):
        """The evidence viewer: the claim on the left, the cited value where it was printed on the right."""
        from app.observe.narrate import narrate
        from app.observe.queue import first_look, reasons
        from app.web import screens
        c = con()
        case = _case(c, case_id)
        o = _obs(c, case_id, obs_id)
        evidence = json.loads(o["evidence"] or "[]")
        if ev is None:
            look = first_look(o)
            located = [i for i, e in enumerate(evidence) if e.get("bbox") or e.get("cell")]
            if look in evidence and (look.get("bbox") or look.get("cell")):
                ev = evidence.index(look)
            else:
                ev = located[0] if located else 0
        ev = min(max(ev, 0), max(len(evidence) - 1, 0))
        items = screens.findings(c, case_id) if o["status"] == "finding" else []
        prev, nxt, pos = screens.neighbours(items, obs_id)
        review = screens.reviews(c, case_id).get(obs_id)
        sev = o["severity"] or ("ADVISORY" if o["priority"] == "INFO" else o["priority"])
        ctx = dict(case=case, o=o, detail=json.loads(o["detail"] or "{}"), evidence=evidence, ev_i=ev,
                   narration=narrate(o), reasons=reasons(o) if o["status"] == "finding" else [], step="evidence",
                   severity=sev, prev=prev, next=nxt, pos=pos, total=len(items), review=review,
                   next_id=nxt["o"]["obs_id"] if nxt else None)
        ctx.update(_viewer_ctx(c, case_id, evidence[ev] if evidence else None))
        return templates.TemplateResponse(request, "finding.html", ctx)

    @app.get("/cases/{case_id}/findings/{obs_id}/viewer/{i}", response_class=HTMLResponse)
    def finding_viewer(request: Request, case_id: str, obs_id: str, i: int):
        c = con()
        o = _obs(c, case_id, obs_id)
        evidence = json.loads(o["evidence"] or "[]")
        if not 0 <= i < len(evidence):
            raise HTTPException(404, "no such evidence row")
        ctx = dict(case=_case(c, case_id), o=o)
        ctx.update(_viewer_ctx(c, case_id, evidence[i]))
        return templates.TemplateResponse(request, "_viewer.html", ctx)

    @app.post("/cases/{case_id}/findings/{obs_id}/review", response_class=HTMLResponse)
    def finding_review(request: Request, case_id: str, obs_id: str, decision: str = Form(""),
                       note: str = Form("")):
        from app.web import screens
        c = con()
        case = _case(c, case_id)
        o = _obs(c, case_id, obs_id)
        try:
            screens.set_review(c, case_id, obs_id, decision, note)
        except ValueError:
            raise HTTPException(400, "decision must be accept, reject, ask or clear")
        _, nxt, _ = screens.neighbours(screens.findings(c, case_id), obs_id)
        return templates.TemplateResponse(request, "_review.html", dict(
            case=case, o=o, review=screens.reviews(c, case_id).get(obs_id),
            next_id=nxt["o"]["obs_id"] if nxt else None))

    @app.get("/docs/{doc_id}/file.pdf")
    def doc_file(doc_id: str):
        d = con().execute("SELECT * FROM documents WHERE doc_id=?", (doc_id,)).fetchone()
        if not d or d["kind"] != "pdf" or not Path(d["path"]).exists():
            raise HTTPException(404, "no such PDF")
        return FileResponse(d["path"], media_type="application/pdf", headers={"Cache-Control": "max-age=86400"})

    @app.get("/docs/{doc_id}/page/{page_no}.png")
    def page_image(doc_id: str, page_no: int, zoom: float = 2.0):
        from app.drawings.render import page_png
        d = con().execute("SELECT * FROM documents WHERE doc_id=?", (doc_id,)).fetchone()
        if not d or d["kind"] != "pdf":
            raise HTTPException(404, "no such PDF")
        try:
            png = page_png(d["path"], page_no, zoom, app.state.db_path.parent / "cache" / "pages")
        except IndexError:
            raise HTTPException(404, "no such page")
        return Response(png, media_type="image/png", headers={"Cache-Control": "max-age=86400"})

    @app.get("/cases/{case_id}/evidence", response_class=HTMLResponse)
    def evidence(request: Request, case_id: str, doc_id: str, page: int | None = None, bbox: str | None = None,
                 value: str | None = None, note: str | None = None, sheet: str | None = None,
                 cell: str | None = None):
        """Any one cited place, outside a finding: a page (with an optional box) or a sheet cell."""
        c = con()
        case = _case(c, case_id)
        d = c.execute("SELECT * FROM documents WHERE doc_id=? AND case_id=?", (doc_id, case_id)).fetchone()
        if not d:
            raise HTTPException(404, "no such document")
        if bbox:
            try:
                if len([float(x) for x in json.loads(bbox)]) != 4:
                    raise ValueError
            except (ValueError, TypeError):
                raise HTTPException(400, "bbox must be a JSON list of four numbers")
        page = page or 1
        ev = dict(doc_id=doc_id, doc=d["role_label"], page_no=None if sheet else page, bbox=bbox, value=value,
                  note=note, sheet=sheet, cell=cell)
        on_page = c.execute(
            "SELECT attribute, value_raw, bbox, entity_key FROM assertions WHERE case_id=? AND doc_id=? AND page_no=?"
            " AND bbox=? ORDER BY attribute", (case_id, doc_id, page, bbox)).fetchall() if bbox else []
        page_row = c.execute("SELECT * FROM pages WHERE doc_id=? AND page_no=?", (doc_id, page)).fetchone()
        ctx = dict(case=case, page=page, bbox=bbox, value=value, note=note, on_page=on_page, page_row=page_row)
        ctx.update(_viewer_ctx(c, case_id, ev))
        ctx["d"] = d
        return templates.TemplateResponse(request, "evidence.html", ctx)

    def _profile(c, case_id: str):
        from app.rules.geometric import rederive
        from app.validate.data import doc_labels
        from app.validate.geometry import drawn_frl, load_pvis
        labels = doc_labels(c, case_id)
        pvis = load_pvis(c, case_id, labels)
        drawn, _ = drawn_frl(c, case_id, labels)
        return pvis, (rederive(pvis, drawn) if len(pvis) >= 2 and drawn else [])

    @app.get("/cases/{case_id}/geometry", response_class=HTMLResponse)
    @app.get("/cases/{case_id}/profile", response_class=HTMLResponse)
    @app.get("/cases/{case_id}/superelevation", response_class=HTMLResponse)
    def geometry(request: Request, case_id: str):
        """DEMO 1 (profile re-derived vs drawn FRL) and DEMO 3 (superelevation) on one page."""
        from app.web.charts import line_chart
        c = con()
        case = c.execute("SELECT * FROM cases WHERE case_id=?", (case_id,)).fetchone()
        if not case:
            raise HTTPException(404, "no such case")
        pvis, res = _profile(c, case_id)
        charts = None
        if res and not request.url.path.endswith("/superelevation"):
            xs = [r.chainage / 1000 for r in res]
            km = "{:g}"
            charts = dict(
                overlay=line_chart("ch-overlay", xs, [
                    dict(name="FRL printed on the Plan & Profile", short="Drawing", ys=[r.drawn for r in res],
                         color="--series-2", width=5),
                    dict(name="FRL recomputed from the Curve Report PVIs", short="Recomputed",
                         ys=[r.computed for r in res], color="--series-1", width=2)],
                    height=250, y_label="FRL (m)", x_label="design chainage (km)", x_fmt=km, y_fmt="{:g}"),
                residual=line_chart("ch-residual", xs, [
                    dict(name="drawn − recomputed", short="Residual", ys=[r.mm for r in res], color="--series-1")],
                    height=150, y_label="drawn − recomputed (mm)", x_label="design chainage (km)", x_fmt=km,
                    refs=[(5, "+5 mm limit"), (-5, "−5 mm limit")], y_range=(-6.5, 6.5)),
                data=[[r.chainage, round(r.drawn, 3), round(r.computed, 4), round(r.mm, 2)] for r in res])
        obs = {o["check_id"]: o for o in c.execute(
            "SELECT * FROM observations WHERE case_id=? AND check_id IN ('P-01','P-02','P-03','P-04','P-14','RL-01',"
            "'R-12','T-04','I-14') ORDER BY status", (case_id,))}
        r12 = json.loads(obs["R-12"]["detail"]) if "R-12" in obs else {}
        part = request.url.path.rsplit("/", 1)[-1]
        from app.web import screens
        se = screens.superelevation_table(c, case_id) if part in ("geometry", "superelevation") else []
        return templates.TemplateResponse(request, "geometry.html", dict(
            case=case, charts=charts, n_pvis=len(pvis), obs=obs, e_groups=r12.get("groups", []), se=se, part=part,
            step={"profile": "profile", "superelevation": "se"}.get(part, ""),
            stats=json.loads(obs["P-01"]["detail"]) if "P-01" in obs else None))

    @app.get("/cases/{case_id}/profile.csv")
    def profile_csv(case_id: str):
        _, res = _profile(con(), case_id)
        lines = ["chainage_m,datum,frl_drawn_m,frl_recomputed_m,residual_mm"]
        lines += [f"{r.chainage},DESIGN,{r.drawn:.3f},{r.computed:.4f},{r.mm:.2f}" for r in res]
        return Response("\n".join(lines) + "\n", media_type="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="{case_id}_profile.csv"'})

    @app.get("/cases/{case_id}/quantity", response_class=HTMLResponse)
    def quantity(request: Request, case_id: str):
        """The quantity engine: Mes-MCW(RE) re-measured on the issued TCS lengths, and the earthwork totals."""
        from app.quantity import exposure as X
        from app.quantity.derive import analyse
        c = con()
        case = c.execute("SELECT * FROM cases WHERE case_id=?", (case_id,)).fetchone()
        if not case:
            raise HTTPException(404, "no such case")
        obs = {o["check_id"]: o for o in c.execute(
            "SELECT * FROM observations WHERE case_id=? AND check_id IN ('R-13','I-15','I-16','P-15','I-01')"
            " ORDER BY status DESC", (case_id,))}
        q = analyse(c, case_id)
        r13 = json.loads(obs["R-13"]["detail"]) if "R-13" in obs else {}
        i01 = json.loads(obs["I-01"]["detail"]) if "I-01" in obs else {}
        codes = r13.get("codes", [])
        worst = max((-(r["difference_m"] or 0) for r in codes), default=0) or 1
        return templates.TemplateResponse(request, "quantity.html", dict(
            case=case, q=q, obs=obs, r13=r13, i01=i01, codes=codes, worst=worst, X=X))

    @app.get("/cases/{case_id}/quantity.csv")
    def quantity_csv(case_id: str):
        from app.quantity.derive import analyse
        q = analyse(con(), case_id)
        lines = ["boq_item,block,comparison,share,tcs_code,datum,measured_m,issued_m,difference_m,nos,width_m,"
                 "depth_m,quantity_stated,quantity_at_issued_length,sheet,cell"]
        for b in (q.blocks if q else []):
            for cc in b.codes:
                r = cc.row
                now, full = r.recomputed(), r.recomputed(cc.issued)
                lines.append(",".join(str(x) for x in (
                    b.block.item, f'"{b.block.label or ""}"', b.kind, b.share, cc.code, "DESIGN", cc.stated,
                    round(cc.issued, 4), round(cc.diff, 4), r.num("nos") if r.num("nos") is not None else "",
                    r.num("width_m"), r.num("depth_m") if r.num("depth_m") is not None else "",
                    r.num("quantity"), round(full, 4) if full is not None else "",
                    r.attrs["length_m"]["sheet"], r.attrs["length_m"]["cell"])))
        return Response("\n".join(lines) + "\n", media_type="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="{case_id}_quantity.csv"'})

    @app.get("/cases/{case_id}/ribbon", response_class=HTMLResponse)
    def ribbon(request: Request, case_id: str, lo: int | None = None, hi: int | None = None):
        """DEMO 2: the three TCS segmentations on one strip, then everything else chainage-indexed."""
        from app.web.ribbon import render, tcs_ribbon
        c = con()
        case = _case(c, case_id)
        svg, lanes = render(c, case_id)
        r01 = c.execute("SELECT * FROM observations WHERE case_id=? AND check_id='R-01' ORDER BY status DESC",
                        (case_id,)).fetchone()
        return templates.TemplateResponse(request, "ribbon.html", dict(
            case=case, svg=svg, lanes=lanes, tcs=tcs_ribbon(c, case_id, lo, hi), r01=r01,
            r01d=json.loads(r01["detail"]) if r01 else {}, step="ribbon"))

    @app.get("/cases/{case_id}/queue", response_class=HTMLResponse)
    def queue(request: Request, case_id: str):
        from app.observe.queue import verify_queue
        c = con()
        case = _case(c, case_id)
        return templates.TemplateResponse(request, "queue.html", dict(case=case, items=verify_queue(c, case_id)))

    @app.get("/cases/{case_id}/coverage", response_class=HTMLResponse)
    def coverage_page(request: Request, case_id: str):
        """Step 3: what was read and what was not — shown before any finding."""
        from app.export.coverage import coverage
        c = con()
        case = _case(c, case_id)
        return templates.TemplateResponse(request, "coverage.html", dict(case=case, cov=coverage(c, case_id),
                                                                         step="coverage"))

    @app.get("/cases/{case_id}/self-check", response_class=HTMLResponse)
    def self_check(request: Request, case_id: str):
        """Step 4: the passing checks that prove the reader before it points at anyone."""
        from app.web import screens
        c = con()
        case = _case(c, case_id)
        return templates.TemplateResponse(request, "selfcheck.html", dict(
            case=case, sv=screens.self_verification(c, case_id), step="self"))

    @app.get("/cases/{case_id}/export", response_class=HTMLResponse)
    def export_page(request: Request, case_id: str):
        """Step 7: the PDF report and the XLSX workbook, both with severity, clause and action."""
        from app.web import screens
        c = con()
        case = _case(c, case_id)
        items = screens.findings(c, case_id)
        rv = [i["review"]["decision"] for i in items if i["review"]]
        return templates.TemplateResponse(request, "export.html", dict(
            case=case, items=items, counts=screens.severity_counts(items), step="export",
            decided={k: rv.count(k) for k in ("accept", "reject", "ask")}))

    @app.get("/cases/{case_id}/export.xlsx")
    def export_xlsx(case_id: str):
        from app.export import xlsx
        c = con()
        _case(c, case_id)
        return Response(xlsx.build(c, case_id),
                        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": f'attachment; filename="pramaan_{case_id}.xlsx"'})

    @app.get("/cases/{case_id}/export.pdf")
    def export_pdf(case_id: str):
        from app.export import pdf
        c = con()
        _case(c, case_id)
        return Response(pdf.build(c, case_id), media_type="application/pdf",
                        headers={"Content-Disposition": f'attachment; filename="pramaan_{case_id}.pdf"'})

    @app.get("/cases/{case_id}", response_class=HTMLResponse)
    def case_view(request: Request, case_id: str):
        s = store.case_summary(con(), case_id)
        if not s["case"]:
            raise HTTPException(404, "no such case")
        s["step"] = "case"
        return templates.TemplateResponse(request, "case.html", s)

    @app.get("/cases/{case_id}/explorer", response_class=HTMLResponse)
    def explorer(request: Request, case_id: str, type: str | None = None, q: str | None = None,
                 page: int = 1, chainage_only: int = 0):
        c = con()
        case = c.execute("SELECT * FROM cases WHERE case_id=?", (case_id,)).fetchone()
        if not case:
            raise HTTPException(404, "no such case")
        page = max(page, 1)
        rows, total = store.list_entities(c, case_id, type or None, q or None, PAGE, (page - 1) * PAGE,
                                          include_keyed=not chainage_only)
        types = [r[0] for r in c.execute(
            "SELECT DISTINCT entity_type FROM entities WHERE case_id=? ORDER BY entity_type", (case_id,))]
        return templates.TemplateResponse(request, "explorer.html", dict(
            case=case, rows=rows, total=total, page=page, pages=max(1, -(-total // PAGE)),
            types=types, type=type or "", q=q or "", chainage_only=chainage_only))

    @app.get("/cases/{case_id}/entity", response_class=HTMLResponse)
    def entity(request: Request, case_id: str, key: str):
        c = con()
        e, assertions, res = store.entity_detail(c, case_id, key)
        if not e:
            raise HTTPException(404, "no such entity")
        case = c.execute("SELECT * FROM cases WHERE case_id=?", (case_id,)).fetchone()
        return templates.TemplateResponse(request, "entity.html",
                                          dict(case=case, e=e, assertions=assertions, res=res))

    return app


app = create_app()
