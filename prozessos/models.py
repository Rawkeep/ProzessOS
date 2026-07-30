"""Pydantic-Modelle — der Vertrag von ProzessOS.

Änderungen hier zuerst, dann Engine/Advisor/Tests nachziehen.
"""

from __future__ import annotations

from enum import Enum, IntEnum
from typing import Any

from pydantic import BaseModel, Field


class AutonomyLevel(IntEnum):
    """Reifegradmodell aus der WorkflowEngine — Autonomie wird verdient, nicht behauptet."""

    OBSERVER = 1  # nur protokollieren, Mensch handelt
    ADVISOR = 2  # KI schlägt vor, Mensch führt aus
    SEMI_AUTO = 3  # KI bereitet vor, Mensch gibt frei
    AUTONOMOUS = 4  # KI führt aus, Mensch behandelt Ausnahmen


class StepKind(str, Enum):
    TASK = "task"
    DECISION = "decision"
    APPROVAL = "approval"  # wartet IMMER auf einen Menschen, egal welche Autonomie-Stufe
    END = "end"


class ProcessStep(BaseModel):
    id: str
    name: str
    kind: StepKind = StepKind.TASK
    autonomy: AutonomyLevel = AutonomyLevel.ADVISOR
    next: list[str] = Field(default_factory=list)  # DECISION: mehrere Kandidaten
    requires: list[str] = Field(default_factory=list)  # Kontext-Schlüssel, die vorliegen müssen
    role: str | None = None  # zuständige Rolle für HITL-Freigaben (Swimlane)
    system: str | None = None  # ausführendes System, z. B. "SAP S/4HANA", "n8n"
    sla_hours: float | None = None  # Ziel-Bearbeitungszeit
    branch_labels: dict[str, str] = Field(
        default_factory=dict
    )  # Folge-ID → Bedingung ("ja"/"nein")


class ProcessModel(BaseModel):
    id: str
    name: str
    version: str = "1.0"
    description: str = ""
    industry: str = ""  # Branche, z. B. "Finance", "Fleet Management"
    start: str
    steps: list[ProcessStep]

    def step_map(self) -> dict[str, ProcessStep]:
        return {s.id: s for s in self.steps}


class Proposal(BaseModel):
    """Vorschlag eines Advisors (Regel oder LLM) — informiert, entscheidet aber nie selbst."""

    step_id: str
    action: str
    reason: str
    confidence: float = Field(ge=0.0, le=1.0)
    next_step: str | None = None
    # Herkunft, z. B. "rule" oder "ollama:llama3.2:3b". Nötig, damit die
    # Konfidenz-Kalibrierung je Modell rechnen kann (learning.calibrate_confidence).
    advisor: str | None = None
    # Rohwert vor der Kalibrierung; gesetzt von CalibratedAdvisor, damit die
    # Audit-Chain beide Zahlen trägt und die Kurve nachrechenbar bleibt.
    raw_confidence: float | None = Field(default=None, ge=0.0, le=1.0)


class RunStatus(str, Enum):
    RUNNING = "running"
    WAITING_APPROVAL = "waiting_approval"
    COMPLETED = "completed"
    ABORTED = "aborted"


class RunEvent(BaseModel):
    """Ein Eintrag der Audit-Chain: hash-verkettet, damit nachträglich nichts umgeschrieben wird."""

    seq: int
    ts: str  # ISO-8601 UTC — als String, damit der Hash stabil bleibt
    step_id: str
    type: str
    payload: dict[str, Any] = Field(default_factory=dict)
    prev_hash: str
    hash: str


class ApprovalItem(BaseModel):
    step_id: str
    proposal: Proposal
    role: str | None = None
    prepared: bool = False  # SEMI_AUTO: Handler lief schon, Freigabe committet nur den Übergang


class ProcessRun(BaseModel):
    id: str
    process_id: str
    status: RunStatus = RunStatus.RUNNING
    current_step: str
    context: dict[str, Any] = Field(default_factory=dict)
    events: list[RunEvent] = Field(default_factory=list)
    pending: ApprovalItem | None = None
