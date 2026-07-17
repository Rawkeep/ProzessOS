"""Deterministisches Auto-Layout: BFS-Ebenen vom Start → x/y-Koordinaten.

Für BPMN-DI und n8n-Canvas; gleicher Input ⇒ gleiche Positionen (diff-stabil).
"""

from __future__ import annotations

from .models import ProcessModel

X_ORIGIN = 60
Y_ORIGIN = 80
X_SPACING = 220
Y_SPACING = 140


def layout(model: ProcessModel, extra_start: str | None = None) -> dict[str, tuple[int, int]]:
    """Position je Schritt-ID. `extra_start` reserviert Ebene 0 für das Start-Event."""
    steps = model.step_map()
    level: dict[str, int] = {model.start: 1 if extra_start else 0}
    queue = [model.start]
    while queue:
        cur = queue.pop(0)
        for nxt in steps[cur].next:
            if nxt not in level:
                level[nxt] = level[cur] + 1
                queue.append(nxt)
    per_level: dict[int, int] = {}
    positions: dict[str, tuple[int, int]] = {}
    if extra_start:
        positions[extra_start] = (X_ORIGIN, Y_ORIGIN)
    for step in model.steps:
        lvl = level.get(step.id, max(level.values(), default=0) + 1)
        row = per_level.get(lvl, 0)
        per_level[lvl] = row + 1
        positions[step.id] = (X_ORIGIN + lvl * X_SPACING, Y_ORIGIN + row * Y_SPACING)
    return positions
