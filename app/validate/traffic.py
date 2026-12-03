"""Traffic-forecast provenance.

T-10  Traffic growth rate derived from another state's data. A growth rate is the input to every
      traffic projection, the MSA, and from there the pavement crust: deriving it from the
      vehicle registrations of a state the project is not in is a Major technical finding, not
      template residue. The finding quotes the sentence, the rate it yields, every place that
      rate is then used, and any document of the same package that derives it from the
      project's own state.
"""
from __future__ import annotations

import re

from app.observe import priority as P
from app.observe.observation import FINDING, PASS, UNEVALUABLE, Observation

GROWTH_RE = re.compile(r"(?i)growth\s+rate|traffic\s+growth|elasticity|regression\s+of\s+vehicles|"
                       r"traffic\s+(?:volume\s+)?forecast")
RATE_RE = re.compile(r"(?i)growth\s+rate[^.%]{0,80}?(\d{1,2}(?:\.\d+)?)\s*%")
TOC_RE = re.compile(r"\.{6,}")
PROJECT_STATES = ("Gujarat", "Maharashtra")


ABBREV_RE = re.compile(r"(?i)\b(?:viz|e\.g|i\.e|etc|no|nos|ch|km|sq|approx|fig|vs)\.$")


def _stops(text: str) -> list[int]:
    """Positions of sentence-ending full stops ('viz.', 'Ch.', 'No.' are not)."""
    out = []
    for m in re.finditer(r"\.(?=\s)", text):
        if not ABBREV_RE.search(text[max(0, m.start() - 6):m.start() + 1]):
            out.append(m.start())
    return out


def _sentence(text: str, start: int, end: int) -> tuple[int, int, str]:
    stops = _stops(text)
    a = max([i for i in stops if i < start] + [text.rfind("\n\n", 0, start)])
    a = a + 1 if a != -1 else 0
    b = min([i for i in stops if i >= end] + [len(text) - 1]) + 1
    return a, b, re.sub(r"\s+", " ", text[a:b]).strip()


def _snip(text: str, start: int, end: int, pad: int = 70) -> str:
    a, b = max(0, start - pad), min(len(text), end + pad)
    return ("…" if a else "") + re.sub(r"\s+", " ", text[a:b]).strip() + ("…" if b < len(text) else "")


def _rate_tokens(rate: str) -> re.Pattern:
    v = float(rate)
    whole = f"{v:g}"
    return re.compile(rf"(?<![\d.]){re.escape(whole)}(?:\.0+)?\s*%|(?<![\d.]){re.escape(f'{v:.2f}')}(?![\d])")


def _use(q: dict, tok: re.Pattern) -> dict | None:
    """Where a page uses the rate: a sentence naming growth and the rate, or table rows of it
    (three or more on one line) under a growth caption. TOC lines are not uses."""
    qt = q["text"] or ""
    if not GROWTH_RE.search(qt):
        return None
    sentences, rows, last = [], [], 0
    for g in GROWTH_RE.finditer(qt):
        a, b, sent = _sentence(qt, g.start(), g.end())
        if tok.search(sent) and not TOC_RE.search(sent) and sent not in sentences and len(sent) < 400:
            sentences.append(sent)
            last = max(last, b)
    for m in re.finditer(r"(?m)^.*$", qt):
        line = m.group(0)
        if len(tok.findall(line)) >= 3 and not TOC_RE.search(line):
            rows.append(line.strip())
            last = max(last, m.end())
    if not sentences and not rows:
        return None
    caption = None
    if rows:
        first = qt.find(rows[0])
        caps = [c.group(0).strip() for c in re.finditer(r"(?im)^.*(?:table\s+[\d-]+|growth rate).*$", qt[:first])]
        caption = caps[-1] if caps else None
    msa = re.search(r"(?is)(?:MSA|million standard axles).{0,400}?(\d{2,3}\.\d{2})\s*$", qt[last:last + 900], re.M)
    return dict(doc=q["doc"], doc_id=q["doc_id"], page=q["page_no"],
                quote=(sentences[0] if sentences else f"{caption or ''} … {rows[0]}").strip(" …"),
                table_rows=len(rows) or None, table_caption=caption, msa_after=msa.group(1) if msa else None)


def run(con, case_id: str) -> list[Observation]:
    from app.validate.template import STATE_RE
    pages = [dict(r) for r in con.execute(
        "SELECT p.doc_id, p.page_no, p.kind, p.text, COALESCE(d.role_label, d.filename) doc FROM pages p"
        " JOIN documents d ON d.doc_id=p.doc_id WHERE d.case_id=? ORDER BY d.filename, p.page_no", (case_id,))]
    out = []
    n_derivations = 0                  # growth-rate sentences that name a state: what a pass is a pass over
    for p in pages:
        text = p["text"] or ""
        for m in STATE_RE.finditer(text):
            a, b, sent = _sentence(text, m.start(), m.end())
            if not GROWTH_RE.search(sent) or TOC_RE.search(sent):
                continue
            n_derivations += 1
            follow = text[a:b + 400]
            rm = RATE_RE.search(follow)
            rate = rm.group(1) if rm else None
            rate_sentence = _sentence(text, a + rm.start(), a + rm.end())[2] if rm else None
            uses, contrast = [], []
            if rate:
                tok = _rate_tokens(rate)
                for q in pages:
                    u = _use(q, tok)
                    if u:
                        uses.append(u)
            for q in pages:
                qt = q["text"] or ""
                for st in PROJECT_STATES:
                    for sm in re.finditer(st, qt, re.I):
                        line = qt[max(0, qt.rfind("\n", 0, sm.start())):qt.find("\n", sm.end()) % (len(qt) + 1)]
                        if GROWTH_RE.search(line) and not TOC_RE.search(line):
                            contrast.append(dict(doc=q["doc"], doc_id=q["doc_id"], page=q["page_no"],
                                                 quote=re.sub(r"\s+", " ", line).strip()))
                            break
            contrast = [c for i, c in enumerate(contrast) if c not in contrast[:i]]
            state = m.group(1)
            where = f"{p['doc']} p. {p['page_no']}"
            use_txt = "; ".join(
                f"{u['doc']} p{u['page']}"
                + (f" ({u['table_caption'] or 'table'}: {u['table_rows']} rows of {rate}%)" if u["table_rows"]
                   else f" “{u['quote']}”")
                + (f" → MSA {u['msa_after']}" if u["msa_after"] else "") for u in uses)
            out.append(Observation(
                check_id="T-10", family="technical", status=FINDING,
                title=(f"Traffic growth rate derived from another state's data: {state}"
                       + (f" → {rate}% growth" if rate else "") + f" — {where}"
                       + (f"; the same {rate}% appears on {len(uses)} pages" if uses else "")),
                summary=(f"“{sent}”" + (f" “{rate_sentence}”" if rate_sentence and rate_sentence != sent else "")
                         + f" The project is in the State of Gujarat (GJ/MH border section), not {state}."
                         + (f" The same {rate}% figure appears at: {use_txt}." if uses else "")
                         + (" Elsewhere in the package the growth rate is derived from the project's own state: "
                            + "; ".join(f"{c['doc']} p{c['page']} “{c['quote']}”" for c in contrast[:3]) + "."
                            if contrast else "")
                         # the number may be right for another reason; the stated derivation still is not
                         + (f" The {rate}% coincides with the IRC minimum applied independently in the "
                            f"{floor['doc']} (p{floor['page']}), so the numerical impact may be nil - but the "
                            f"{p['doc']}'s stated derivation is from another state."
                            if (floor := next((u for u in uses if u["doc_id"] != p["doc_id"]
                                               and re.search(r"(?i)\bminimum\b", u["quote"])), None)) else "")),
                impact=P.QUANTITY, base_priority=P.MAJOR, method="pattern", key=f"{p['doc_id']}:{p['page_no']}:{state}",
                detail=dict(state=state, sentence=sent, rate_pct=rate, rate_sentence=rate_sentence, uses=uses,
                            project_state_derivations=contrast),
                evidence=[dict(doc_id=p["doc_id"], doc=p["doc"], page_no=p["page_no"], value=state,
                               note="growth rate derived from this state's vehicles", confidence=1.0)]
                         + [dict(doc_id=u["doc_id"], doc=u["doc"], page_no=u["page"], value=f"{rate}%",
                                 note="growth rate used", confidence=1.0) for u in uses[:8]]))
    if not out and not n_derivations:
        out.append(Observation(check_id="T-10", family="technical", status=UNEVALUABLE,
                               title="Traffic growth-rate derivation not checked: no sentence deriving a growth rate "
                                     "from a state's data was found",
                               summary="T-10 needs the growth-rate derivation in the traffic report or the DPR.",
                               method="pattern", key="pass"))
    elif not out:
        out.append(Observation(check_id="T-10", family="technical", status=PASS,
                               title=f"No traffic growth rate derived from another state's data "
                                     f"({n_derivations} derivation{'s' if n_derivations > 1 else ''} read)",
                               summary="Every growth-rate derivation found names the project's own state or none.",
                               method="pattern", key="pass"))
    return out
