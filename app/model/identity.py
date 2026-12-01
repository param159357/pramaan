"""Composite identity: project/alignment/section/type/interval-or-local_id."""
from __future__ import annotations

from app.model.normalise import slug


def entity_key(project: str, alignment: str, section: str | None, entity_type: str,
               ch_from: int | None = None, ch_to: int | None = None,
               local_id: str | None = None) -> str:
    sec = section or "ALL"
    if ch_from is not None and ch_to is not None and ch_to != ch_from:
        tail = f"CH-{ch_from:06d}-{ch_to:06d}"
    elif ch_from is not None:
        tail = f"CH-{ch_from:06d}"
    elif local_id is not None:
        tail = f"ID-{slug(local_id)}"
    else:
        raise ValueError("an entity needs a chainage or a local_id")
    return f"{project}/{alignment}/{sec}/{entity_type}/{tail}"
