"""Advisor-Lernschleife: Freigabe-Historie → Autonomie-Kalibrierung.

Deterministische Auswertung der Audit-Events. Liefert NUR Vorschläge
(`CalibrationSuggestion`) — angewendet wird von Menschen, nie automatisch,
und pro Vorschlag höchstens eine Stufe rauf oder runter.
"""

from __future__ import annotations

from pydantic import BaseModel

from .models import AutonomyLevel, ProcessModel, ProcessRun, StepKind

MIN_SAMPLES = 5  # unterhalb keine Aussage
PROMOTE_RATE = 0.95  # ≥ 95 % Freigaben ⇒ eine Stufe mehr Autonomie vorschlagen
DEMOTE_RATE = 0.60  # ≤ 60 % Freigaben ⇒ eine Stufe weniger vorschlagen


class CalibrationSuggestion(BaseModel):
    process_id: str
    step_id: str
    step_name: str
    samples: int
    approval_rate: float
    current_autonomy: AutonomyLevel
    suggested_autonomy: AutonomyLevel
    reason: str


def calibrate(
    runs: list[tuple[ProcessRun, ProcessModel]],
) -> list[CalibrationSuggestion]:
    """Wertet APPROVAL_DECISION-Events aus und schlägt Stufen-Anpassungen vor."""
    stats: dict[tuple[str, str], list[bool]] = {}
    models: dict[str, ProcessModel] = {}
    for run, model in runs:
        models[model.id] = model
        for e in run.events:
            if e.type == "APPROVAL_DECISION":
                key = (run.process_id, e.step_id)
                stats.setdefault(key, []).append(bool(e.payload.get("approved")))

    suggestions: list[CalibrationSuggestion] = []
    for (process_id, step_id), decisions in sorted(stats.items()):
        mdl = models.get(process_id)
        step = mdl.step_map().get(step_id) if mdl else None
        if step is None or step.kind == StepKind.APPROVAL:
            continue  # APPROVAL bleibt immer menschlich — nie zur Automatisierung vorschlagen
        samples = len(decisions)
        if samples < MIN_SAMPLES:
            continue
        rate = sum(decisions) / samples
        current = step.autonomy
        if rate >= PROMOTE_RATE and current < AutonomyLevel.AUTONOMOUS:
            suggested = AutonomyLevel(int(current) + 1)
            reason = f"{rate:.0%} von {samples} Entscheidungen freigegeben"
        elif rate <= DEMOTE_RATE and current > AutonomyLevel.OBSERVER:
            suggested = AutonomyLevel(int(current) - 1)
            reason = f"nur {rate:.0%} von {samples} Entscheidungen freigegeben"
        else:
            continue
        suggestions.append(
            CalibrationSuggestion(
                process_id=process_id,
                step_id=step_id,
                step_name=step.name,
                samples=samples,
                approval_rate=round(rate, 4),
                current_autonomy=current,
                suggested_autonomy=suggested,
                reason=reason,
            )
        )
    return suggestions
