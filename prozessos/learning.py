"""Advisor-Lernschleife: Freigabe-Historie → Autonomie- und Konfidenz-Kalibrierung.

Deterministische Auswertung der Audit-Events. Liefert NUR Vorschläge
(`CalibrationSuggestion`) — angewendet wird von Menschen, nie automatisch,
und pro Vorschlag höchstens eine Stufe rauf oder runter.

Zweiter Teil: `calibrate_confidence` misst je Advisor, wie oft ein Vorschlag mit
einer bestimmten selbstberichteten Konfidenz tatsächlich freigegeben wurde, und
baut daraus eine `ConfidenceCurve`. Die ist die empirische Antwort auf "was ist
die 0,9 dieses Modells wirklich wert" — siehe `advisor.CalibratedAdvisor`.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from .models import AutonomyLevel, ProcessModel, ProcessRun, StepKind

MIN_SAMPLES = 5  # unterhalb keine Aussage
PROMOTE_RATE = 0.95  # ≥ 95 % Freigaben ⇒ eine Stufe mehr Autonomie vorschlagen
DEMOTE_RATE = 0.60  # ≤ 60 % Freigaben ⇒ eine Stufe weniger vorschlagen

BIN_EDGES = (0.0, 0.5, 0.7, 0.8, 0.9, 1.01)  # obere Grenze > 1, damit 1.0 im letzten Bin landet
MIN_BIN_SAMPLES = 5  # unter dieser Zahl liefert ein Bin keine kalibrierte Zahl


class ConfidenceBin(BaseModel):
    """Ein Konfidenz-Intervall und was darin empirisch passiert ist."""

    lower: float
    upper: float
    samples: int
    approval_rate: float  # gemessener Anteil freigegebener Vorschläge in diesem Bin

    def contains(self, value: float) -> bool:
        return self.lower <= value < self.upper


class ConfidenceCurve(BaseModel):
    """Empirische Konfidenz-Kurve eines Advisors, aus der Audit-Chain gerechnet."""

    advisor: str
    samples: int
    bins: list[ConfidenceBin] = Field(default_factory=list)

    def apply(self, raw: float) -> float | None:
        """Rohkonfidenz → gemessene Freigabequote. ``None``, wenn keine Aussage möglich."""
        for b in self.bins:
            if b.contains(raw) and b.samples >= MIN_BIN_SAMPLES:
                return b.approval_rate
        return None

    def reliable_threshold(self, target: float) -> float | None:
        """Kleinste Rohkonfidenz, ab der die gemessene Quote ``target`` erreicht.

        Praktischer Nutzen: damit lässt sich `engine.CONFIDENCE_THRESHOLD` für
        genau dieses Modell begründen, statt 0,80 zu raten.
        """
        for b in self.bins:
            if b.samples >= MIN_BIN_SAMPLES and b.approval_rate >= target:
                return b.lower
        return None


def calibrate_confidence(
    runs: list[tuple[ProcessRun, ProcessModel]],
) -> list[ConfidenceCurve]:
    """Paart PROPOSAL-Events mit der zugehörigen APPROVAL_DECISION je Lauf und Schritt.

    Gezählt wird nur, wo ein Mensch tatsächlich entschieden hat — automatisch
    durchgelaufene Schritte tragen keine Information über die Güte der Konfidenz.
    """
    # (advisor) → Liste aus (rohe Konfidenz, freigegeben?)
    observed: dict[str, list[tuple[float, bool]]] = {}
    for run, _model in runs:
        # Letzter Vorschlag je Schritt vor der Entscheidung — ein Schritt kann in
        # einem Lauf mehrfach vorkommen (Schleifen), die Entscheidung bezieht sich
        # immer auf den unmittelbar vorausgegangenen Vorschlag.
        last_proposal: dict[str, tuple[str, float]] = {}
        for e in run.events:
            if e.type == "PROPOSAL":
                advisor = e.payload.get("advisor")
                raw = e.payload.get("raw_confidence")
                conf = raw if raw is not None else e.payload.get("confidence")
                if isinstance(advisor, str) and isinstance(conf, int | float):
                    last_proposal[e.step_id] = (advisor, float(conf))
            elif e.type == "APPROVAL_DECISION":
                entry = last_proposal.pop(e.step_id, None)
                if entry is None:
                    continue
                advisor, conf = entry
                observed.setdefault(advisor, []).append((conf, bool(e.payload.get("approved"))))

    curves: list[ConfidenceCurve] = []
    for advisor, points in sorted(observed.items()):
        bins: list[ConfidenceBin] = []
        for lower, upper in zip(BIN_EDGES, BIN_EDGES[1:], strict=False):
            inside = [ok for conf, ok in points if lower <= conf < upper]
            if not inside:
                continue
            bins.append(
                ConfidenceBin(
                    lower=lower,
                    upper=upper,
                    samples=len(inside),
                    approval_rate=round(sum(inside) / len(inside), 4),
                )
            )
        curves.append(ConfidenceCurve(advisor=advisor, samples=len(points), bins=bins))
    return curves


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
