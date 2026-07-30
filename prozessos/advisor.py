"""Advisors: liefern Vorschläge (Proposal) — die Engine entscheidet, nie der Advisor.

- RuleAdvisor: deterministischer Default, läuft ohne jede Abhängigkeit.
- OllamaAdvisor: optionaler lokaler LLM-Advisor (Extra `.[llm]`, lazy importiert).
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any, Protocol

from .models import ProcessStep, Proposal

if TYPE_CHECKING:  # nur für Typprüfung — kein Zyklus zur Laufzeit
    from .learning import ConfidenceCurve


class Advisor(Protocol):
    def propose(self, step: ProcessStep, context: dict[str, Any]) -> Proposal: ...


class AdvisorError(RuntimeError):
    pass


class RuleAdvisor:
    """Deterministisch: Konfidenz hängt allein davon ab, ob der nötige Kontext vorliegt."""

    CONFIDENCE_COMPLETE = 0.95
    CONFIDENCE_INCOMPLETE = 0.40

    NAME = "rule"

    def propose(self, step: ProcessStep, context: dict[str, Any]) -> Proposal:
        missing = [k for k in step.requires if context.get(k) in (None, "")]
        if missing:
            return Proposal(
                step_id=step.id,
                action=f"Schritt '{step.name}' zurückstellen",
                reason=f"Fehlende Kontextdaten: {', '.join(missing)}",
                confidence=self.CONFIDENCE_INCOMPLETE,
                next_step=step.next[0] if step.next else None,
                advisor=self.NAME,
            )
        return Proposal(
            step_id=step.id,
            action=f"Schritt '{step.name}' ausführen",
            reason="Alle benötigten Kontextdaten liegen vor",
            confidence=self.CONFIDENCE_COMPLETE,
            next_step=step.next[0] if step.next else None,
            advisor=self.NAME,
        )


class OllamaAdvisor:
    """Lokaler LLM-Advisor via Ollama (kein Cloud-Egress). Antwort ist schema-erzwungenes JSON."""

    def __init__(self, model: str = "llama3.2:3b", base_url: str = "http://localhost:11434"):
        self.model = model
        self.base_url = base_url.rstrip("/")

    def propose(self, step: ProcessStep, context: dict[str, Any]) -> Proposal:
        try:
            import httpx
        except ImportError as exc:  # pragma: no cover - Extra nicht installiert
            raise AdvisorError("OllamaAdvisor benötigt das Extra `.[llm]` (httpx)") from exc

        prompt = (
            "Du bist Prozess-Advisor. Bewerte den nächsten Schritt und antworte NUR mit JSON.\n"
            f"Schritt: {step.model_dump_json()}\nKontext: {json.dumps(context, default=str)}"
        )
        try:
            resp = httpx.post(
                f"{self.base_url}/api/chat",
                json={
                    "model": self.model,
                    "messages": [{"role": "user", "content": prompt}],
                    "format": Proposal.model_json_schema(),
                    "stream": False,
                },
                timeout=60,
            )
            resp.raise_for_status()
            content = resp.json()["message"]["content"]
        except Exception as exc:  # pragma: no cover - nur mit laufendem Ollama testbar
            raise AdvisorError(f"Ollama nicht erreichbar: {exc}") from exc
        proposal = Proposal.model_validate_json(content)
        # Herkunft immer selbst setzen — das Modell darf sie nicht fälschen, sonst
        # landen fremde Messwerte in der Kalibrierungskurve.
        proposal.advisor = self.name
        # Der Vorschlag darf nur auf definierte Folge-Schritte zeigen — sonst wird er entwertet.
        if proposal.next_step is not None and proposal.next_step not in step.next:
            proposal.next_step = step.next[0] if step.next else None
            proposal.confidence = 0.0
        return proposal

    @property
    def name(self) -> str:
        return f"ollama:{self.model}"


class CalibratedAdvisor:
    """Legt eine empirische Konfidenz-Kurve über einen Advisor.

    Selbstberichtete LLM-Konfidenz ist kein Wahrscheinlichkeitsmaß und fällt je
    Modell anders aus — ein llama3.2:3b, das überall 0,9 sagt, würde in der
    Engine dieselbe AUTONOMOUS-Schwelle reißen wie ein kalibriertes Modell.
    Dieser Wrapper ersetzt den Rohwert durch die **gemessene** Freigabequote im
    passenden Konfidenz-Bin (``learning.calibrate_confidence``). Der Rohwert
    bleibt in ``raw_confidence`` erhalten.

    Ohne Kurve (kein Eintrag für diesen Advisor) bleibt der Vorschlag unverändert
    — lieber unkalibriert als mit erfundener Zahl.
    """

    def __init__(self, inner: Advisor, curve: ConfidenceCurve | None):
        self.inner = inner
        self.curve = curve

    def propose(self, step: ProcessStep, context: dict[str, Any]) -> Proposal:
        proposal = self.inner.propose(step, context)
        if self.curve is None:
            return proposal
        calibrated = self.curve.apply(proposal.confidence)
        if calibrated is None:
            return proposal
        proposal.raw_confidence = proposal.confidence
        proposal.confidence = calibrated
        return proposal
