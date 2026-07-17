"""Audit-Chain: manipulationssichere Ereigniskette per SHA-256-Hash-Verkettung.

Jedes Event referenziert den Hash seines Vorgängers (wie in der OrgMind-Audit-Chain).
Wird ein Event nachträglich verändert, bricht die Kette und `verify_chain` schlägt an.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from .models import RunEvent

GENESIS_HASH = "0" * 64


def event_hash(
    prev_hash: str, seq: int, ts: str, step_id: str, type_: str, payload: dict[str, Any]
) -> str:
    raw = json.dumps(
        {"seq": seq, "ts": ts, "step_id": step_id, "type": type_, "payload": payload},
        sort_keys=True,
        ensure_ascii=False,
        default=str,
    )
    return hashlib.sha256((prev_hash + raw).encode("utf-8")).hexdigest()


def verify_chain(events: list[RunEvent]) -> bool:
    """True, wenn die komplette Kette konsistent ist — sonst wurde manipuliert."""
    prev = GENESIS_HASH
    for e in events:
        if e.prev_hash != prev:
            return False
        if event_hash(prev, e.seq, e.ts, e.step_id, e.type, e.payload) != e.hash:
            return False
        prev = e.hash
    return True
