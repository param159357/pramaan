"""FastAPI app: cases, upload, case view, model explorer.

Run:  uvicorn app.main:app --reload
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app import config, db
from app.model import store
from app.model.normalise import format_chainage

WEB = Path(__file__).parent / "web"
templates = Jinja2Templates(directory=str(WEB / "templates"))
templates.env.filters["ch"] = format_chainage
templates.env.filters["fromjson"] = lambda s: json.loads(s) if s else []

SAFE_NAME = re.compile(r"[^A-Za-z0-9._() +-]")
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
    async def upload(case_id: str, file: UploadFile = File(...)):
        c = con()
        if not c.execute("SELECT 1 FROM cases WHERE case_id=?", (case_id,)).fetchone():
            raise HTTPException(404, "no such case")
        name = SAFE_NAME.sub("_", Path(file.filename or "upload").name)
        if Path(name).suffix.lower() != ".xlsx":
            raise HTTPException(400, "Day 1 ingests .xlsx workbooks only")
        dest_dir = app.state.db_path.parent / "uploads" / case_id
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = dest_dir / name
        dest.write_bytes(await file.read())
        doc_id = store.add_document(c, case_id, dest, name)
        store.ingest_workbook(c, case_id, doc_id)
        return RedirectResponse(f"/cases/{case_id}", status_code=303)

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
