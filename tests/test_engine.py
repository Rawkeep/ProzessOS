"""Regressionsschutz für das Kern-IP: deterministische Engine + Autonomie-Gating."""

from __future__ import annotations

from typing import Any

import pytest

from prozessos import (
    AutonomyLevel,
    Engine,
    ProcessModel,
    ProcessStep,
    ProcessValidationError,
    RunStatus,
    StepKind,
    validate,
)
from prozessos.templates import export_doc_check, invoice_approval


def _engine_with_handlers() -> Engine:
    engine = Engine()

    def pruefen(step: ProcessStep, ctx: dict[str, Any]) -> dict[str, Any]:
        return {"_next": "klaeren" if ctx.get("abweichung") else "freigeben"}

    engine.register("pruefen", pruefen)
    engine.register("buchen", lambda s, c: {"gebucht": True})
    return engine


def test_validate_erkennt_defekte_modelle() -> None:
    model = ProcessModel(
        id="x",
        name="X",
        start="a",
        steps=[
            ProcessStep(id="a", name="A", next=["fehlt"]),
            ProcessStep(id="b", name="B", next=["ende"]),  # unerreichbar
            ProcessStep(id="ende", name="Ende", kind=StepKind.END),
        ],
    )
    issues = validate(model)
    assert any("unbekannten Schritt" in i for i in issues)
    assert any("nicht erreichbar" in i for i in issues)


def test_templates_sind_gueltig() -> None:
    assert validate(invoice_approval()) == []
    assert validate(export_doc_check()) == []


def test_happy_path_wartet_nur_an_der_freigabe() -> None:
    engine = _engine_with_handlers()
    run = engine.start(invoice_approval(), {"betrag": 100.0, "lieferant": "ACME"})
    engine.advance(run)
    # AUTONOMOUS-Schritte liefen durch, APPROVAL wartet zwingend auf den Menschen
    assert run.status == RunStatus.WAITING_APPROVAL
    assert run.pending is not None and run.pending.step_id == "freigeben"
    assert run.pending.role == "Buchhaltung"

    engine.approve(run, approved=True)
    assert run.status == RunStatus.COMPLETED
    assert run.context["gebucht"] is True


def test_ablehnung_bricht_den_lauf_ab() -> None:
    engine = _engine_with_handlers()
    run = engine.start(invoice_approval(), {"betrag": 100.0, "lieferant": "ACME"})
    engine.advance(run)
    engine.approve(run, approved=False, comment="Betrag falsch")
    assert run.status == RunStatus.ABORTED
    assert run.events[-1].type == "PROCESS_ABORTED"


def test_autonomous_eskaliert_bei_niedriger_konfidenz() -> None:
    engine = _engine_with_handlers()
    # 'lieferant' fehlt → RuleAdvisor-Konfidenz 0.40 < Threshold → harte Eskalation
    run = engine.start(invoice_approval(), {"betrag": 100.0})
    engine.advance(run)
    assert run.status == RunStatus.WAITING_APPROVAL
    assert run.pending is not None and run.pending.step_id == "erfassen"
    assert any(e.type == "ESCALATED" for e in run.events)


def test_advisor_stufe_wartet_auf_menschen() -> None:
    engine = _engine_with_handlers()
    run = engine.start(invoice_approval(), {"betrag": 1.0, "lieferant": "ACME", "abweichung": True})
    engine.advance(run)
    # DECISION routet nach 'klaeren' (ADVISOR) → Mensch muss übernehmen
    assert run.status == RunStatus.WAITING_APPROVAL
    assert run.pending is not None and run.pending.step_id == "klaeren"


def test_decision_handler_muss_gueltigen_zweig_liefern() -> None:
    engine = Engine()
    engine.register("pruefen", lambda s, c: {"_next": "gibtsnicht"})
    run = engine.start(invoice_approval(), {"betrag": 1.0, "lieferant": "ACME"})
    with pytest.raises(ProcessValidationError):
        engine.advance(run)


def test_start_verweigert_defektes_modell() -> None:
    model = ProcessModel(
        id="x",
        name="X",
        start="fehlt",
        steps=[
            ProcessStep(id="ende", name="Ende", kind=StepKind.END),
        ],
    )
    with pytest.raises(ProcessValidationError):
        Engine().start(model)


def test_autonomy_level_ordnung() -> None:
    assert AutonomyLevel.OBSERVER < AutonomyLevel.ADVISOR < AutonomyLevel.SEMI_AUTO
    assert AutonomyLevel.SEMI_AUTO < AutonomyLevel.AUTONOMOUS


def test_decision_ohne_handler_geht_an_den_menschen() -> None:
    engine = Engine()  # kein Handler für 'pruefen' registriert
    run = engine.start(invoice_approval(), {"betrag": 1.0, "lieferant": "ACME"})
    engine.advance(run)
    assert run.status == RunStatus.WAITING_APPROVAL
    assert run.pending is not None and run.pending.step_id == "pruefen"
    # Mensch wählt den Zweig explizit
    engine.approve(run, approved=True, next_step="freigeben")
    assert run.pending is not None and run.pending.step_id == "freigeben"
