"""FastAPI app: cases, upload, case view, model explorer.

Run:  uvicorn app.main:app --reload
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app import config, db
from app.model import store
from app.model.normalise import format_chainage

WEB = Path(__file__).parent / "web"
templates = Jinja2Templates(directory=str(WEB / "templates"))
templates.env.filters["ch"] = format_chainage
templates.env.filters["fromjson"] = lambda s: json.loads(s) if s else []

SAFE_NAME = re.compile(r"[^A-Za-z0-9._() &+-]")
ACCEPTED = (".xlsx", ".pdf", ".pptx")
PAGE = 100


def create_app(db_path: str | Path | None = None) -> FastAPI:
    app = FastAPI(title="PRAMAAN")
    app.state.db_path = Path(db_path or config.DB_PATH)
    db.init_db(app.state.db_path)
    app.mount("/static", StaticFiles(directory=str(WEB / "static")), name="static")

    def con():
        return db.connect(app.state.db_path)

    @app.get("/", response_class=HTMLResponse)
    def index(request: Request):
        return templates.TemplateResponse(request, "index.html", {"cases": store.list_cases(con())})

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
    def findings(request: Request, case_id: str, status: str = "finding"):
        c = con()
        case = c.execute("SELECT * FROM cases WHERE case_id=?", (case_id,)).fetchone()
        if not case:
            raise HTTPException(404, "no such case")
        rows = store.list_observations(c, case_id, status if status != "all" else None)
        counts = dict(c.execute("SELECT status, COUNT(*) FROM observations WHERE case_id=? GROUP BY status",
                                (case_id,)).fetchall())
        return templates.TemplateResponse(request, "findings.html",
                                          dict(case=case, rows=rows, counts=counts, status=status))

    @app.get("/cases/{case_id}/findings/{obs_id}", response_class=HTMLResponse)
    def finding(request: Request, case_id: str, obs_id: str):
        c = con()
        o = c.execute("SELECT * FROM observations WHERE case_id=? AND obs_id=?", (case_id, obs_id)).fetchone()
        if not o:
            raise HTTPException(404, "no such observation")
        case = c.execute("SELECT * FROM cases WHERE case_id=?", (case_id,)).fetchone()
        from app.observe.narrate import narrate
        from app.observe.queue import reasons
        return templates.TemplateResponse(request, "finding.html", dict(
            case=case, o=o, detail=json.loads(o["detail"] or "{}"), evidence=json.loads(o["evidence"] or "[]"),
            narration=narrate(o), reasons=reasons(o) if o["status"] == "finding" else []))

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
    def evidence(request: Request, case_id: str, doc_id: str, page: int, bbox: str | None = None,
                 value: str | None = None, note: str | None = None):
        """The evidence viewer: the page as rendered, with a highlight at the stored bbox."""
        from app.drawings.render import page_geometry
        c = con()
        case = c.execute("SELECT * FROM cases WHERE case_id=?", (case_id,)).fetchone()
        d = c.execute("SELECT * FROM documents WHERE doc_id=? AND case_id=?", (doc_id, case_id)).fetchone()
        if not case or not d:
            raise HTTPException(404, "no such document")
        box = None
        if bbox:
            try:
                box = [float(x) for x in json.loads(bbox)]
            except (ValueError, TypeError):
                raise HTTPException(400, "bbox must be a JSON list of four numbers")
        geo, text = None, None
        if d["kind"] == "pdf":
            try:
                geo = page_geometry(d["path"], page, box)
            except IndexError:
                raise HTTPException(404, "no such page")
        else:  # slides are not rendered; show their text
            row = c.execute("SELECT text FROM pages WHERE doc_id=? AND page_no=?", (doc_id, page)).fetchone()
            text = row["text"] if row else ""
        on_page = c.execute(
            "SELECT attribute, value_raw, bbox, entity_key FROM assertions WHERE case_id=? AND doc_id=? AND page_no=?"
            " AND bbox=? ORDER BY attribute", (case_id, doc_id, page, bbox)).fetchall() if bbox else []
        return templates.TemplateResponse(request, "evidence.html", dict(
            case=case, d=d, page=page, bbox=bbox, box=box, geo=geo, text=text, value=value, note=note,
            on_page=on_page))

    def _profile(c, case_id: str):
        from app.rules.geometric import rederive
        from app.validate.data import doc_labels
        from app.validate.geometry import drawn_frl, load_pvis
        labels = doc_labels(c, case_id)
        pvis = load_pvis(c, case_id, labels)
        drawn, _ = drawn_frl(c, case_id, labels)
        return pvis, (rederive(pvis, drawn) if len(pvis) >= 2 and drawn else [])

    @app.get("/cases/{case_id}/geometry", response_class=HTMLResponse)
    def geometry(request: Request, case_id: str):
        """DEMO 1 (profile re-derived vs drawn FRL) and DEMO 3 (superelevation) on one page."""
        from app.web.charts import line_chart
        c = con()
        case = c.execute("SELECT * FROM cases WHERE case_id=?", (case_id,)).fetchone()
        if not case:
            raise HTTPException(404, "no such case")
        pvis, res = _profile(c, case_id)
        charts = None
        if res:
            xs = [r.chainage / 1000 for r in res]
            km = "{:g}"
            charts = dict(
                overlay=line_chart("ch-overlay", xs, [
                    dict(name="FRL printed on the Plan & Profile", short="Drawing", ys=[r.drawn for r in res],
                         color="--series-2", width=5),
                    dict(name="FRL recomputed from the Curve Report PVIs", short="Recomputed",
                         ys=[r.computed for r in res], color="--series-1", width=2)],
                    height=320, y_label="FRL (m)", x_label="design chainage (km)", x_fmt=km, y_fmt="{:g}"),
                residual=line_chart("ch-residual", xs, [
                    dict(name="drawn − recomputed", short="Residual", ys=[r.mm for r in res], color="--series-1")],
                    height=220, y_label="drawn − recomputed (mm)", x_label="design chainage (km)", x_fmt=km,
                    refs=[(5, "+5 mm limit"), (-5, "−5 mm limit")], y_range=(-6.5, 6.5)),
                data=[[r.chainage, round(r.drawn, 3), round(r.computed, 4), round(r.mm, 2)] for r in res])
        obs = {o["check_id"]: o for o in c.execute(
            "SELECT * FROM observations WHERE case_id=? AND check_id IN ('P-01','P-02','P-03','P-04','P-14','RL-01',"
            "'R-12','T-04','I-14') ORDER BY status", (case_id,))}
        r12 = json.loads(obs["R-12"]["detail"]) if "R-12" in obs else {}
        return templates.TemplateResponse(request, "geometry.html", dict(
            case=case, charts=charts, n_pvis=len(pvis), obs=obs, e_groups=r12.get("groups", []),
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

    def _case(c, case_id: str):
        case = c.execute("SELECT * FROM cases WHERE case_id=?", (case_id,)).fetchone()
        if not case:
            raise HTTPException(404, "no such case")
        return case

    @app.get("/cases/{case_id}/ribbon", response_class=HTMLResponse)
    def ribbon(request: Request, case_id: str):
        """Every chainage-indexed thing in the case on one strip of DESIGN chainage."""
        from app.web.ribbon import render
        c = con()
        case = _case(c, case_id)
        svg, lanes = render(c, case_id)
        return templates.TemplateResponse(request, "ribbon.html", dict(case=case, svg=svg, lanes=lanes))

    @app.get("/cases/{case_id}/queue", response_class=HTMLResponse)
    def queue(request: Request, case_id: str):
        from app.observe.queue import verify_queue
        c = con()
        case = _case(c, case_id)
        return templates.TemplateResponse(request, "queue.html", dict(case=case, items=verify_queue(c, case_id)))

    @app.get("/cases/{case_id}/coverage", response_class=HTMLResponse)
    def coverage_page(request: Request, case_id: str):
        from app.export.coverage import coverage
        c = con()
        case = _case(c, case_id)
        return templates.TemplateResponse(request, "coverage.html", dict(case=case, cov=coverage(c, case_id)))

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
