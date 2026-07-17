"""Interop: alle 10 sap-agent-Vorlagen laden, konvertieren, validieren."""

from __future__ import annotations

from prozessos import AutonomyLevel, StepKind, load_template, template_ids, validate


def test_zwoelf_vorlagen_verfuegbar() -> None:
    ids = template_ids()
    assert len(ids) == 12
    assert "finance-invoice" in ids and "finance-invoice-mini" in ids


def test_alle_vorlagen_valide() -> None:
    for tid in template_ids():
        assert validate(load_template(tid)) == [], tid


def test_mapping_service_und_approval() -> None:
    m = load_template("finance-invoice")
    kinds = {s.id: (s.kind, s.autonomy) for s in m.steps}
    # SERVICE → TASK/AUTONOMOUS, APPROVAL → APPROVAL/SEMI_AUTO, TASK → TASK/ADVISOR
    assert any(k == StepKind.TASK and a == AutonomyLevel.AUTONOMOUS for k, a in kinds.values())
    assert any(k == StepKind.APPROVAL and a == AutonomyLevel.SEMI_AUTO for k, a in kinds.values())
    assert any(s.kind == StepKind.END for s in m.steps)


def test_decision_hat_branch_labels() -> None:
    m = load_template("finance-invoice")
    decisions = [s for s in m.steps if s.kind == StepKind.DECISION]
    assert decisions, "Vorlage sollte mindestens eine DECISION haben"
    assert any(s.branch_labels for s in decisions)


def test_start_ist_kein_schritt_mehr() -> None:
    m = load_template("hr-onboarding")
    assert all(s.kind != StepKind.END or not s.next for s in m.steps)
    assert m.start in m.step_map()
