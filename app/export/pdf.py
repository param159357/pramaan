"""PDF export, rendered with PyMuPDF's Story (HTML → PDF): no browser and no new dependency."""
from __future__ import annotations

import io
from html import escape

import pymupdf

from app.export.coverage import coverage
from app.export.xlsx import NOTE
from app.observe.narrate import narrate
from app.observe.queue import verify_queue

CSS = """
body { font-family: sans-serif; font-size: 9pt; color: #1d232b; }
h1 { font-size: 16pt; margin: 0 0 4pt 0; } h2 { font-size: 12pt; margin: 14pt 0 4pt 0; }
h3 { font-size: 10pt; margin: 10pt 0 2pt 0; }
p { margin: 2pt 0 4pt 0; } .muted { color: #6b7480; } .note { color: #9a5b00; }
td, th { border-bottom: 0.5pt solid #e2e5e9; padding: 2pt 3pt; text-align: left; vertical-align: top; }
th { background-color: #f4f5f6; font-size: 8pt; }
"""


def _html(con, case_id: str) -> str:
    case = con.execute("SELECT * FROM cases WHERE case_id=?", (case_id,)).fetchone()
    q = verify_queue(con, case_id)
    rv = {r["obs_id"]: r for r in con.execute("SELECT * FROM reviews WHERE case_id=?", (case_id,))}
    dec = {"accept": "Accepted", "reject": "Rejected", "ask": "Asked consultant"}
    counts = dict(con.execute("SELECT status, COUNT(*) FROM observations WHERE case_id=? GROUP BY status",
                              (case_id,)).fetchall())
    full = coverage(con, case_id)
    cov = full["total"]
    h = [f"<h1>PRAMAAN — {escape(case['name'])}</h1>",
         f"<p class='muted'>Case {escape(case_id)} · {counts.get('finding', 0)} findings · {counts.get('pass', 0)} "
         f"passing checks · {counts.get('unevaluable', 0)} not evaluable · {cov['documents']} documents, "
         f"{cov['pages']} pages ({cov['scanned']} scanned), {cov['assertions']:,} assertions</p>",
         f"<p class='note'>{escape(NOTE)}</p>",
         "<h2>Coverage: what was read and what was not</h2>",
         f"<p>{cov['digital']} of {cov['pages'] - cov['slides']} PDF pages read from their text layer; "
         f"{cov['scanned']} page without a text layer, not read"
         + "".join(f" ({escape(p['filename'])} p.{p['page_no']})" for p in full["not_digital"] if p["kind"] == "scanned")
         + f"; {cov['blank']} blank; {cov['slides']} slides; {cov['sheets_loaded']} of {cov['sheets']} sheets loaded; "
         f"{cov['quarantined']} of {cov['tables']} tables quarantined; {cov['rounding']} rounding differences "
         f"looked at and not reported.</p>",
         "<h2>Findings, in verify-first order</h2>",
         "<table><tr><th>#</th><th>Severity</th><th>Check</th><th>Finding</th><th>Code clause</th>"
         "<th>Suggested action</th><th>Conf.</th><th>Decision</th></tr>"]
    for i in q:
        o = i["o"]
        flag = " verify first" if i["verify_first"] else ""
        d = dec.get(rv[o["obs_id"]]["decision"], "") if o["obs_id"] in rv else ""
        h.append(f"<tr><td>{i['position']}</td><td>{o['severity'] or o['priority']}</td><td>{o['check_id']}</td>"
                 f"<td><b>{escape(o['title'])}</b></td><td>{escape(o['code_clause'] or '')}</td>"
                 f"<td>{escape(o['suggested_action'] or '')}</td><td>{o['confidence']:.2f}{flag}</td><td>{d}</td></tr>")
    h.append("</table>")
    for i in q:
        o = i["o"]
        h.append(f"<h3>{i['position']}. {o['check_id']} · {o['severity'] or o['priority']} · {escape(o['title'])}</h3>")
        h.append(f"<p>{escape(o['summary'])}</p>")
        if o["code_clause"]:
            h.append(f"<p><b>Clause:</b> {escape(o['code_clause'])}</p>")
        if o["suggested_action"]:
            h.append(f"<p><b>Suggested action:</b> {escape(o['suggested_action'])}</p>")
        if o["obs_id"] in rv:
            r = rv[o["obs_id"]]
            h.append(f"<p><b>Officer's decision:</b> {dec.get(r['decision'], r['decision'])}"
                     + (f" — {escape(r['note'])}" if r["note"] else "") + "</p>")
        n = narrate(o)
        if n:
            h.append(f"<p class='muted'>{escape(n)}</p>")
        if i["reasons"]:
            h.append(f"<p class='muted'>Confidence: {escape('; '.join(i['reasons']))}</p>")
    h.append("<h2>Passing checks</h2><table><tr><th>Check</th><th>Result</th></tr>")
    for o in con.execute("SELECT check_id, title FROM observations WHERE case_id=? AND status='pass'"
                         " ORDER BY check_id, title", (case_id,)):
        h.append(f"<tr><td>{o['check_id']}</td><td>{escape(o['title'])}</td></tr>")
    h.append("</table>")
    return "".join(h)


def build(con, case_id: str) -> bytes:
    buf = io.BytesIO()
    story = pymupdf.Story(html=_html(con, case_id), user_css=CSS)
    writer = pymupdf.DocumentWriter(buf)
    page = pymupdf.paper_rect("a4")
    where = page + (36, 40, -36, -40)
    more = True
    while more:
        dev = writer.begin_page(page)
        more, _ = story.place(where)
        story.draw(dev)
        writer.end_page()
    writer.close()
    return buf.getvalue()
