"""BPMN 2.0 rein/raus: ProcessModel → XML (Signavio/Camunda-kompatibel) und zurück.

Export-Mapping: END → endEvent, DECISION → exclusiveGateway, APPROVAL → userTask,
TASK → serviceTask (AUTONOMOUS) bzw. userTask (sonst). Ein synthetisches
startEvent zeigt auf `model.start`. ProzessOS-Metadaten (kind/autonomy/role/…)
werden als Attribute im eigenen Namespace mitgeführt, damit der Re-Import
verlustfrei ist; fremde BPMN-Dateien werden über die Standard-Tags gemappt.
"""

from __future__ import annotations

from xml.etree import ElementTree as ET

from .layout import layout
from .models import AutonomyLevel, ProcessModel, ProcessStep, StepKind

_NS = {
    "bpmn": "http://www.omg.org/spec/BPMN/20100524/MODEL",
    "bpmndi": "http://www.omg.org/spec/BPMN/20100524/DI",
    "dc": "http://www.omg.org/spec/DD/20100524/DC",
    "di": "http://www.omg.org/spec/DD/20100524/DI",
    "pos": "https://prozessos.dev/bpmn",
}

_START_ID = "__start"

_SIZE_EVENT = (36, 36)
_SIZE_GATEWAY = (50, 50)
_SIZE_TASK = (100, 80)

# Fremde BPMN-Tags → (Kind, Autonomie), wenn keine pos:*-Attribute vorhanden sind.
_TAG_FALLBACK: dict[str, tuple[StepKind, AutonomyLevel]] = {
    "endEvent": (StepKind.END, AutonomyLevel.ADVISOR),
    "exclusiveGateway": (StepKind.DECISION, AutonomyLevel.AUTONOMOUS),
    "serviceTask": (StepKind.TASK, AutonomyLevel.AUTONOMOUS),
    "userTask": (StepKind.TASK, AutonomyLevel.ADVISOR),
    "task": (StepKind.TASK, AutonomyLevel.ADVISOR),
    "manualTask": (StepKind.TASK, AutonomyLevel.OBSERVER),
}


def _tag_for(step: ProcessStep) -> str:
    if step.kind == StepKind.END:
        return "endEvent"
    if step.kind == StepKind.DECISION:
        return "exclusiveGateway"
    if step.kind == StepKind.APPROVAL:
        return "userTask"
    return "serviceTask" if step.autonomy == AutonomyLevel.AUTONOMOUS else "userTask"


def _shape_size(step: ProcessStep | None) -> tuple[int, int]:
    if step is None or step.kind == StepKind.END:
        return _SIZE_EVENT
    if step.kind == StepKind.DECISION:
        return _SIZE_GATEWAY
    return _SIZE_TASK


def to_bpmn(model: ProcessModel) -> str:
    """Erzeugt BPMN-2.0-XML als String (UTF-8, mit XML-Deklaration und Diagram-Interchange)."""
    for prefix, uri in _NS.items():
        ET.register_namespace(prefix, uri)

    definitions = ET.Element(
        f"{{{_NS['bpmn']}}}definitions",
        {"id": f"defs-{model.id}", "targetNamespace": "https://prozessos.dev/bpmn"},
    )
    process = ET.SubElement(
        definitions,
        f"{{{_NS['bpmn']}}}process",
        {"id": f"proc-{model.id}", "name": model.name, "isExecutable": "false"},
    )
    if model.description or model.industry:
        doc = ET.SubElement(process, f"{{{_NS['bpmn']}}}documentation")
        doc.text = f"[{model.industry}] {model.description}".strip()

    ET.SubElement(process, f"{{{_NS['bpmn']}}}startEvent", {"id": _START_ID, "name": "Start"})
    for step in model.steps:
        attrs = {
            "id": step.id,
            "name": step.name,
            f"{{{_NS['pos']}}}kind": step.kind.value,
            f"{{{_NS['pos']}}}autonomy": str(int(step.autonomy)),
        }
        if step.role:
            attrs[f"{{{_NS['pos']}}}role"] = step.role
        if step.system:
            attrs[f"{{{_NS['pos']}}}system"] = step.system
        if step.sla_hours is not None:
            attrs[f"{{{_NS['pos']}}}slaHours"] = f"{step.sla_hours:g}"
        if step.requires:
            attrs[f"{{{_NS['pos']}}}requires"] = ",".join(step.requires)
        ET.SubElement(process, f"{{{_NS['bpmn']}}}{_tag_for(step)}", attrs)

    flows: list[tuple[str, str, str]] = [(_START_ID, model.start, "")]
    for step in model.steps:
        for nxt in step.next:
            flows.append((step.id, nxt, step.branch_labels.get(nxt, "")))
    for i, (source, target, condition) in enumerate(flows):
        attrs = {"id": f"flow-{i}", "sourceRef": source, "targetRef": target}
        if condition:
            attrs["name"] = condition
        ET.SubElement(process, f"{{{_NS['bpmn']}}}sequenceFlow", attrs)

    # ── Diagram Interchange ─────────────────────────────────────────────
    diagram = ET.SubElement(
        definitions, f"{{{_NS['bpmndi']}}}BPMNDiagram", {"id": f"dia-{model.id}"}
    )
    plane = ET.SubElement(
        diagram,
        f"{{{_NS['bpmndi']}}}BPMNPlane",
        {"id": f"plane-{model.id}", "bpmnElement": f"proc-{model.id}"},
    )
    positions = layout(model, extra_start=_START_ID)
    steps_by_id = model.step_map()
    centers: dict[str, tuple[float, float]] = {}
    for node_id, (x, y) in positions.items():
        w, h = _shape_size(steps_by_id.get(node_id))
        centers[node_id] = (x + w / 2, y + h / 2)
        shape = ET.SubElement(
            plane,
            f"{{{_NS['bpmndi']}}}BPMNShape",
            {"id": f"shape-{node_id}", "bpmnElement": node_id},
        )
        ET.SubElement(
            shape,
            f"{{{_NS['dc']}}}Bounds",
            {"x": str(x), "y": str(y), "width": str(w), "height": str(h)},
        )
    for i, (source, target, _) in enumerate(flows):
        edge = ET.SubElement(
            plane,
            f"{{{_NS['bpmndi']}}}BPMNEdge",
            {"id": f"edge-flow-{i}", "bpmnElement": f"flow-{i}"},
        )
        for cx, cy in (centers[source], centers[target]):
            ET.SubElement(edge, f"{{{_NS['di']}}}waypoint", {"x": str(cx), "y": str(cy)})

    body = ET.tostring(definitions, encoding="unicode")
    return f'<?xml version="1.0" encoding="UTF-8"?>\n{body}\n'


def from_bpmn(xml: str) -> ProcessModel:
    """Liest BPMN 2.0 zurück. ProzessOS-Exporte verlustfrei; fremde Dateien via Tag-Mapping."""
    root = ET.fromstring(xml)
    process = root.find(f"{{{_NS['bpmn']}}}process")
    if process is None:
        raise ValueError("Kein <bpmn:process> im Dokument")

    flows: list[tuple[str, str, str]] = []
    start_events: list[str] = []
    steps: list[ProcessStep] = []
    for el in process:
        tag = el.tag.rsplit("}", 1)[-1]
        if tag == "sequenceFlow":
            flows.append((el.attrib["sourceRef"], el.attrib["targetRef"], el.get("name", "")))
            continue
        if tag == "startEvent":
            start_events.append(el.attrib["id"])
            continue
        if tag not in _TAG_FALLBACK:
            continue  # documentation, laneSet, …
        kind_attr = el.get(f"{{{_NS['pos']}}}kind")
        autonomy_attr = el.get(f"{{{_NS['pos']}}}autonomy")
        if kind_attr and autonomy_attr:
            kind, autonomy = StepKind(kind_attr), AutonomyLevel(int(autonomy_attr))
        else:
            kind, autonomy = _TAG_FALLBACK[tag]
        sla = el.get(f"{{{_NS['pos']}}}slaHours")
        requires = el.get(f"{{{_NS['pos']}}}requires", "")
        steps.append(
            ProcessStep(
                id=el.attrib["id"],
                name=el.get("name", el.attrib["id"]),
                kind=kind,
                autonomy=autonomy,
                role=el.get(f"{{{_NS['pos']}}}role"),
                system=el.get(f"{{{_NS['pos']}}}system"),
                sla_hours=float(sla) if sla else None,
                requires=[r for r in requires.split(",") if r],
            )
        )

    if len(start_events) != 1:
        raise ValueError(f"Erwarte genau ein startEvent, gefunden: {len(start_events)}")
    start_out = [t for s, t, _ in flows if s == start_events[0]]
    if len(start_out) != 1:
        raise ValueError("startEvent muss genau einen Ausgang haben")

    by_id = {s.id: s for s in steps}
    for source, target, condition in flows:
        if source not in by_id:
            continue
        by_id[source].next.append(target)
        if condition:
            by_id[source].branch_labels[target] = condition

    proc_id = process.attrib.get("id", "bpmn-import")
    doc_el = process.find(f"{{{_NS['bpmn']}}}documentation")
    return ProcessModel(
        id=proc_id.removeprefix("proc-"),
        name=process.get("name", proc_id),
        description=(doc_el.text or "") if doc_el is not None else "",
        start=start_out[0],
        steps=steps,
    )
