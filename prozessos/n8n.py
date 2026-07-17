"""n8n-Export: ProcessModel → importierbares n8n-Workflow-JSON.

Mapping (deterministisch, keine Zufalls-IDs — Re-Export ist diff-stabil):

  (synthetischer Start)   → ``manualTrigger``
  TASK (AUTONOMOUS)       → ``httpRequest``  (System-Call; URL-Platzhalter)
  TASK (sonst)            → ``noOp``         (manueller Schritt, Platzhalter)
  APPROVAL                → ``wait``         (Resume per Webhook = HITL)
  DECISION                → ``if``           (Ausgang 0 = erster Zweig, Ausgang 1 = Rest)
  END                     → ``noOp``

Portierung von sap-agent/process_modeling/n8n_export.py auf ProzessOS-Modelle.
"""

from __future__ import annotations

from typing import Any

from .layout import layout
from .models import AutonomyLevel, ProcessModel, ProcessStep, StepKind

_START_ID = "__start"


def _node_name(name: str, used: dict[str, int]) -> str:
    count = used.get(name, 0)
    used[name] = count + 1
    return name if count == 0 else f"{name} ({count + 1})"


def _node(
    step: ProcessStep, name: str, model: ProcessModel, pos: tuple[int, int]
) -> dict[str, Any]:
    node: dict[str, Any] = {
        "id": f"pos-{model.id}-{step.id}",
        "name": name,
        "position": [pos[0], pos[1]],
        "parameters": {},
        "typeVersion": 1,
    }
    if step.kind == StepKind.TASK and step.autonomy == AutonomyLevel.AUTONOMOUS:
        node["type"] = "n8n-nodes-base.httpRequest"
        node["typeVersion"] = 4.2
        system = step.system or "backend"
        slug = system.lower().replace(" ", "-").replace("/", "-")
        node["parameters"] = {"url": f"https://example.internal/{slug}/{step.id}", "options": {}}
    elif step.kind == StepKind.APPROVAL:
        node["type"] = "n8n-nodes-base.wait"
        node["typeVersion"] = 1.1
        node["parameters"] = {"resume": "webhook", "options": {}}
    elif step.kind == StepKind.DECISION:
        node["type"] = "n8n-nodes-base.if"
        node["typeVersion"] = 2
        first = step.next[0] if step.next else ""
        expected = step.branch_labels.get(first) or "ja"
        node["parameters"] = {
            "conditions": {
                "options": {"caseSensitive": True, "leftValue": "", "typeValidation": "loose"},
                "conditions": [
                    {
                        "id": f"pos-{model.id}-{step.id}-c0",
                        "leftValue": f'={{{{ $json["{step.id}"] }}}}',
                        "rightValue": expected,
                        "operator": {"type": "string", "operation": "equals"},
                    }
                ],
                "combinator": "and",
            },
            "options": {},
        }
    else:  # TASK (manuell), END
        node["type"] = "n8n-nodes-base.noOp"
    notes = []
    if step.role:
        notes.append(f"Rolle: {step.role}")
    if step.sla_hours is not None:
        notes.append(f"SLA: {step.sla_hours:g} h")
    notes.append(f"Autonomie: Stufe {int(step.autonomy)}")
    node["notes"] = " | ".join(notes)
    return node


def to_n8n(model: ProcessModel) -> dict[str, Any]:
    """Erzeugt das n8n-Workflow-JSON (Datei direkt in n8n importierbar)."""
    positions = layout(model, extra_start=_START_ID)
    used_names: dict[str, int] = {}
    name_by_id: dict[str, str] = {_START_ID: "Start"}
    nodes: list[dict[str, Any]] = [
        {
            "id": f"pos-{model.id}-{_START_ID}",
            "name": "Start",
            "type": "n8n-nodes-base.manualTrigger",
            "typeVersion": 1,
            "position": list(positions[_START_ID]),
            "parameters": {},
        }
    ]
    used_names["Start"] = 1
    for step in model.steps:
        name = _node_name(step.name, used_names)
        name_by_id[step.id] = name
        nodes.append(_node(step, name, model, positions[step.id]))

    sticky = f"## {model.name}"
    if model.industry:
        sticky += f"\n**Branche:** {model.industry}"
    if model.description:
        sticky += f"\n\n{model.description}"
    nodes.append(
        {
            "id": f"pos-{model.id}-sticky",
            "name": "Prozess-Info",
            "type": "n8n-nodes-base.stickyNote",
            "typeVersion": 1,
            "position": [40, 40],
            "parameters": {"content": sticky, "width": 460, "height": 200},
        }
    )

    connections: dict[str, Any] = {
        "Start": {"main": [[{"node": name_by_id[model.start], "type": "main", "index": 0}]]}
    }
    for step in model.steps:
        if not step.next:
            continue
        source = name_by_id[step.id]
        if step.kind == StepKind.DECISION:
            true_targets = [{"node": name_by_id[step.next[0]], "type": "main", "index": 0}]
            false_targets = [
                {"node": name_by_id[t], "type": "main", "index": 0} for t in step.next[1:]
            ]
            connections[source] = {"main": [true_targets, false_targets]}
        else:
            targets = [{"node": name_by_id[t], "type": "main", "index": 0} for t in step.next]
            connections[source] = {"main": [targets]}

    return {
        "name": f"{model.name} ({model.industry})" if model.industry else model.name,
        "nodes": nodes,
        "connections": connections,
        "active": False,
        "settings": {"executionOrder": "v1"},
        "pinData": {},
        "meta": {"generatedBy": "prozessos", "processId": model.id},
        "tags": [],
    }
