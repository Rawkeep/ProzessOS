"""Audit-Chain: Integrität und Manipulationserkennung."""

from __future__ import annotations

from typing import Any

from prozessos import Engine, ProcessStep, verify_chain
from prozessos.templates import invoice_approval


def _completed_run() -> Any:
    engine = Engine()

    def pruefen(step: ProcessStep, ctx: dict[str, Any]) -> dict[str, Any]:
        return {"_next": "freigeben"}

    engine.register("pruefen", pruefen)
    run = engine.start(invoice_approval(), {"betrag": 5.0, "lieferant": "ACME"})
    engine.advance(run)
    engine.approve(run, approved=True)
    return run


def test_kette_ist_integer() -> None:
    run = _completed_run()
    assert len(run.events) > 5
    assert verify_chain(run.events)


def test_manipulation_wird_erkannt() -> None:
    run = _completed_run()
    run.events[2].payload["betrag"] = 999999  # nachträgliche Änderung …
    assert not verify_chain(run.events)  # … bricht die Hash-Kette


def test_geloeschtes_event_wird_erkannt() -> None:
    run = _completed_run()
    del run.events[3]
    assert not verify_chain(run.events)
