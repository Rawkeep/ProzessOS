"""End-to-End-Demo ohne LLM: Rechnungsfreigabe mit Autonomie-Stufen + Audit-Chain."""

from __future__ import annotations

from typing import Any

from prozessos import Engine, ProcessStep, RunStatus, verify_chain
from prozessos.templates import invoice_approval


def main() -> None:
    engine = Engine()  # RuleAdvisor: deterministisch, kein LLM nötig
    model = invoice_approval()

    def pruefen(step: ProcessStep, ctx: dict[str, Any]) -> dict[str, Any]:
        abweichung = ctx.get("betrag", 0) != ctx.get("bestellwert", ctx.get("betrag"))
        return {"_next": "klaeren" if abweichung else "freigeben", "abweichung": abweichung}

    engine.register("pruefen", pruefen)
    engine.register("buchen", lambda s, c: {"gebucht": True, "beleg": "RE-2026-0815"})

    print(f"=== {model.name} ===")
    run = engine.start(
        model, {"betrag": 11000.0, "bestellwert": 11000.0, "lieferant": "Tcha-Agro GmbH"}
    )
    engine.advance(run)

    while run.status == RunStatus.WAITING_APPROVAL and run.pending:
        p = run.pending.proposal
        print(f"⏸  Freigabe nötig ({run.pending.role}): {p.action} — {p.reason}")
        engine.approve(run, approved=True, comment="passt")

    print(f"Status: {run.status.value} | Kontext: beleg={run.context.get('beleg')}")
    print(f"Audit-Chain: {len(run.events)} Events, integer: {verify_chain(run.events)}")
    for e in run.events:
        print(f"  [{e.seq:02d}] {e.type:<19} @ {e.step_id}")


if __name__ == "__main__":
    main()
