"""BPMN-Round-Trip + n8n-Export."""

from __future__ import annotations

from prozessos import from_bpmn, load_template, template_ids, to_bpmn, to_n8n, validate


def test_bpmn_roundtrip_verlustfrei() -> None:
    for tid in template_ids():
        original = load_template(tid)
        restored = from_bpmn(to_bpmn(original))
        assert validate(restored) == [], tid
        assert restored.start == original.start
        orig_steps = {s.id: s for s in original.steps}
        rest_steps = {s.id: s for s in restored.steps}
        assert set(orig_steps) == set(rest_steps)
        for sid, o in orig_steps.items():
            r = rest_steps[sid]
            assert (r.kind, r.autonomy, r.next, r.role) == (o.kind, o.autonomy, o.next, o.role), sid
            assert r.branch_labels == o.branch_labels, sid


def test_bpmn_enthaelt_di_und_flows() -> None:
    xml = to_bpmn(load_template("finance-invoice-mini"))
    assert "BPMNDiagram" in xml and "sequenceFlow" in xml and "exclusiveGateway" in xml


def test_n8n_export_struktur() -> None:
    model = load_template("finance-invoice-mini")
    wf = to_n8n(model)
    # Start-Trigger + alle Schritte + Sticky-Note
    assert len(wf["nodes"]) == len(model.steps) + 2
    assert any(n["type"] == "n8n-nodes-base.manualTrigger" for n in wf["nodes"])
    assert any(n["type"] == "n8n-nodes-base.if" for n in wf["nodes"])
    assert any(n["type"] == "n8n-nodes-base.wait" for n in wf["nodes"])
    assert "Start" in wf["connections"]
    # DECISION hat zwei Ausgänge (true/false)
    decision_name = next(s.name for s in model.steps if s.kind.value == "decision")
    assert len(wf["connections"][decision_name]["main"]) == 2
