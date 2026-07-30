"""Konfidenz-Kalibrierung: was ist die 0,9 eines Modells empirisch wert."""

from __future__ import annotations

from prozessos.advisor import CalibratedAdvisor
from prozessos.engine import Engine
from prozessos.learning import MIN_BIN_SAMPLES, calibrate_confidence
from prozessos.models import (
    AutonomyLevel,
    ProcessModel,
    ProcessRun,
    ProcessStep,
    Proposal,
    RunEvent,
    StepKind,
)


class FakeAdvisor:
    """Advisor mit fest vorgegebener Konfidenz — macht die Kurve prüfbar."""

    def __init__(self, confidence: float, name: str = "ollama:testmodell"):
        self.confidence = confidence
        self.name = name

    def propose(self, step: ProcessStep, context: dict[str, object]) -> Proposal:
        return Proposal(
            step_id=step.id,
            action="tun",
            reason="test",
            confidence=self.confidence,
            next_step=step.next[0] if step.next else None,
            advisor=self.name,
        )


def _run_with(pairs: list[tuple[float, bool]], advisor: str = "ollama:m") -> ProcessRun:
    """Baut einen Lauf mit PROPOSAL/APPROVAL_DECISION-Paaren (Hashes hier egal)."""
    events: list[RunEvent] = []
    for i, (conf, approved) in enumerate(pairs):
        events.append(
            RunEvent(
                seq=len(events),
                ts=f"2026-01-01T00:00:{i:02d}+00:00",
                step_id="s1",
                type="PROPOSAL",
                payload={"confidence": conf, "advisor": advisor},
                prev_hash="x",
                hash="y",
            )
        )
        events.append(
            RunEvent(
                seq=len(events),
                ts=f"2026-01-01T00:00:{i:02d}+00:00",
                step_id="s1",
                type="APPROVAL_DECISION",
                payload={"approved": approved},
                prev_hash="y",
                hash="z",
            )
        )
    return ProcessRun(id="r1", process_id="p1", current_step="s1", events=events)


def _model() -> ProcessModel:
    return ProcessModel(
        id="p1",
        name="P",
        start="s1",
        steps=[
            ProcessStep(id="s1", name="S1", next=["e"]),
            ProcessStep(id="e", name="Ende", kind=StepKind.END),
        ],
    )


def test_kurve_misst_die_tatsaechliche_freigabequote() -> None:
    # Zehn Vorschläge mit Rohkonfidenz 0,9 — aber nur die Hälfte wurde freigegeben.
    pairs = [(0.9, i % 2 == 0) for i in range(10)]
    curves = calibrate_confidence([(_run_with(pairs), _model())])
    assert len(curves) == 1
    curve = curves[0]
    assert curve.advisor == "ollama:m"
    assert curve.samples == 10
    top = [b for b in curve.bins if b.lower == 0.9][0]
    assert top.samples == 10
    assert top.approval_rate == 0.5  # 0,9 behauptet — 0,5 gemessen


def test_apply_ersetzt_rohwert_durch_messwert() -> None:
    pairs = [(0.9, i % 2 == 0) for i in range(10)]
    curve = calibrate_confidence([(_run_with(pairs), _model())])[0]
    assert curve.apply(0.95) == 0.5


def test_apply_schweigt_bei_zu_wenig_daten() -> None:
    pairs = [(0.9, True)] * (MIN_BIN_SAMPLES - 1)
    curve = calibrate_confidence([(_run_with(pairs), _model())])[0]
    assert curve.apply(0.9) is None  # keine Aussage ist besser als eine erfundene


def test_reliable_threshold_findet_die_belastbare_grenze() -> None:
    # Unten unzuverlässig (0/6), oben zuverlässig (6/6).
    pairs = [(0.75, False)] * 6 + [(0.95, True)] * 6
    curve = calibrate_confidence([(_run_with(pairs), _model())])[0]
    assert curve.reliable_threshold(0.9) == 0.9
    assert curve.reliable_threshold(1.1) is None  # unerreichbares Ziel ⇒ keine Grenze


def test_advisors_werden_getrennt_gerechnet() -> None:
    runs = [
        (_run_with([(0.9, True)] * 6, advisor="ollama:gut"), _model()),
        (_run_with([(0.9, False)] * 6, advisor="ollama:schlecht"), _model()),
    ]
    curves = {c.advisor: c for c in calibrate_confidence(runs)}
    assert curves["ollama:gut"].apply(0.9) == 1.0
    assert curves["ollama:schlecht"].apply(0.9) == 0.0


def test_calibrated_advisor_setzt_rohwert_und_kalibrierten_wert() -> None:
    curve = calibrate_confidence(
        [(_run_with([(0.9, i % 2 == 0) for i in range(10)], advisor="ollama:testmodell"), _model())]
    )[0]
    advisor = CalibratedAdvisor(FakeAdvisor(0.9), curve)
    p = advisor.propose(_model().steps[0], {})
    assert p.raw_confidence == 0.9
    assert p.confidence == 0.5


def test_calibrated_advisor_ohne_kurve_laesst_alles_stehen() -> None:
    advisor = CalibratedAdvisor(FakeAdvisor(0.9), None)
    p = advisor.propose(_model().steps[0], {})
    assert p.confidence == 0.9
    assert p.raw_confidence is None


def test_kalibrierung_wirkt_auf_die_eskalationsschwelle() -> None:
    """Der eigentliche Zweck: ein überoptimistisches Modell eskaliert wieder an den Menschen."""
    model = ProcessModel(
        id="p2",
        name="Auto",
        start="s1",
        steps=[
            ProcessStep(
                id="s1", name="S1", autonomy=AutonomyLevel.AUTONOMOUS, next=["e"], role=None
            ),
            ProcessStep(id="e", name="Ende", kind=StepKind.END),
        ],
    )
    # Unkalibriert: 0,9 > Schwelle 0,8 ⇒ läuft autonom durch.
    engine_raw = Engine(advisor=FakeAdvisor(0.9))
    run = engine_raw.start(model)
    engine_raw.advance(run)
    assert run.status.value == "completed"

    # Kalibriert auf gemessene 0,5 ⇒ unter der Schwelle ⇒ Eskalation an den Menschen.
    curve = calibrate_confidence(
        [(_run_with([(0.9, i % 2 == 0) for i in range(10)], advisor="ollama:testmodell"), _model())]
    )[0]
    engine_cal = Engine(advisor=CalibratedAdvisor(FakeAdvisor(0.9), curve))
    run2 = engine_cal.start(model)
    engine_cal.advance(run2)
    assert run2.status.value == "waiting_approval"
    assert any(e.type == "ESCALATED" for e in run2.events)


def test_raw_confidence_wird_fuer_die_kurve_bevorzugt() -> None:
    """Sonst würde die Kurve auf ihren eigenen Ausgabewerten weiterrechnen."""
    run = _run_with([], advisor="ollama:m")
    run.events.append(
        RunEvent(
            seq=0,
            ts="2026-01-01T00:00:00+00:00",
            step_id="s1",
            type="PROPOSAL",
            payload={"confidence": 0.5, "raw_confidence": 0.95, "advisor": "ollama:m"},
            prev_hash="x",
            hash="y",
        )
    )
    run.events.append(
        RunEvent(
            seq=1,
            ts="2026-01-01T00:00:01+00:00",
            step_id="s1",
            type="APPROVAL_DECISION",
            payload={"approved": True},
            prev_hash="y",
            hash="z",
        )
    )
    curve = calibrate_confidence([(run, _model())])[0]
    # Der Messpunkt muss im 0,9er-Bin liegen (Rohwert), nicht im 0,5er.
    assert [b.lower for b in curve.bins] == [0.9]
