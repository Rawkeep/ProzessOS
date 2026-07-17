"""Interop: sap-agent/process_modeling-Prozessdefinitionen (camelCase-JSON) → ProzessOS.

Mapping der Schritt-Typen auf Kind + Autonomie-Stufe:

  START    → entfällt (sein Ausgang wird `ProcessModel.start`)
  END      → END
  TASK     → TASK, ADVISOR        (manueller Schritt: Mensch führt aus)
  SERVICE  → TASK, AUTONOMOUS     (System-Call: KI/System führt aus)
  APPROVAL → APPROVAL, SEMI_AUTO  (wartet immer auf Freigabe)
  DECISION → DECISION, AUTONOMOUS (Handler entscheidet; ohne Handler der Mensch)

Transitions werden zu `next`-Listen; Bedingungen landen in `branch_labels`.
"""

from __future__ import annotations

from typing import Any

from .models import AutonomyLevel, ProcessModel, ProcessStep, StepKind

_KIND_MAP: dict[str, tuple[StepKind, AutonomyLevel]] = {
    "END": (StepKind.END, AutonomyLevel.ADVISOR),
    "TASK": (StepKind.TASK, AutonomyLevel.ADVISOR),
    "SERVICE": (StepKind.TASK, AutonomyLevel.AUTONOMOUS),
    "APPROVAL": (StepKind.APPROVAL, AutonomyLevel.SEMI_AUTO),
    "DECISION": (StepKind.DECISION, AutonomyLevel.AUTONOMOUS),
}


def from_sap_agent(data: dict[str, Any]) -> ProcessModel:
    """Konvertiert eine sap-agent `ProcessDefinition` (als Dict, camelCase oder snake_case)."""
    raw_steps: list[dict[str, Any]] = data["steps"]
    transitions: list[dict[str, Any]] = data["transitions"]

    outgoing: dict[str, list[tuple[str, str]]] = {}
    for t in transitions:
        outgoing.setdefault(t["source"], []).append((t["target"], t.get("condition") or ""))

    start_ids = [s["id"] for s in raw_steps if s["type"] == "START"]
    if len(start_ids) != 1:
        raise ValueError(f"Erwarte genau einen START-Schritt, gefunden: {len(start_ids)}")
    start_out = outgoing.get(start_ids[0], [])
    if len(start_out) != 1:
        raise ValueError("START muss genau einen Ausgang haben")

    steps: list[ProcessStep] = []
    for s in raw_steps:
        if s["type"] == "START":
            continue
        kind, autonomy = _KIND_MAP[s["type"]]
        out = outgoing.get(s["id"], [])
        steps.append(
            ProcessStep(
                id=s["id"],
                name=s["name"],
                kind=kind,
                autonomy=autonomy,
                next=[target for target, _ in out],
                role=s.get("lane"),
                system=s.get("system"),
                sla_hours=s.get("slaHours", s.get("sla_hours")),
                branch_labels={target: cond for target, cond in out if cond},
            )
        )

    return ProcessModel(
        id=data["id"],
        name=data["name"],
        industry=data.get("industry", ""),
        description=data.get("description") or "",
        start=start_out[0][0],
        steps=steps,
    )
