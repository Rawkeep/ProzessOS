"""Deterministische Prozess-Engine — das Kern-IP.

Invarianten (nicht brechen):
1. Der Advisor (LLM oder Regel) schlägt nur vor — Übergänge und Freigaben entscheidet Code.
2. APPROVAL-Schritte warten IMMER auf einen Menschen, unabhängig von der Autonomie-Stufe.
3. AUTONOMOUS eskaliert unterhalb von CONFIDENCE_THRESHOLD hart an einen Menschen.
4. Jede Aktion landet in der hash-verketteten Audit-Chain (audit.py).
5. Tuning zentral in den Konstanten unten — keine Magic Numbers in der Logik.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any

from .advisor import Advisor, RuleAdvisor
from .audit import GENESIS_HASH, event_hash
from .models import (
    ApprovalItem,
    AutonomyLevel,
    ProcessModel,
    ProcessRun,
    ProcessStep,
    Proposal,
    RunEvent,
    RunStatus,
    StepKind,
)
from .rbac import ApprovalDenied, Principal, RbacPolicy

CONFIDENCE_THRESHOLD = 0.80  # darunter eskaliert AUTONOMOUS an einen Menschen
MAX_STEPS_PER_ADVANCE = 100  # Schutz gegen Endlosschleifen in Prozessmodellen

Handler = Callable[[ProcessStep, dict[str, Any]], dict[str, Any]]


class ProcessValidationError(ValueError):
    pass


def validate(model: ProcessModel) -> list[str]:
    """Statische Modellprüfung. Leere Liste = gültig."""
    issues: list[str] = []
    ids = [s.id for s in model.steps]
    if len(ids) != len(set(ids)):
        issues.append("Schritt-IDs sind nicht eindeutig")
    steps = model.step_map()
    if model.start not in steps:
        issues.append(f"Start-Schritt '{model.start}' existiert nicht")
    if not any(s.kind == StepKind.END for s in model.steps):
        issues.append("Kein END-Schritt definiert")
    for s in model.steps:
        for nxt in s.next:
            if nxt not in steps:
                issues.append(f"'{s.id}' verweist auf unbekannten Schritt '{nxt}'")
        if s.kind == StepKind.END and s.next:
            issues.append(f"END-Schritt '{s.id}' darf keine Folge-Schritte haben")
        if s.kind != StepKind.END and not s.next:
            issues.append(f"Schritt '{s.id}' hat keinen Folge-Schritt")
        if s.kind == StepKind.DECISION and len(s.next) < 2:
            issues.append(f"DECISION '{s.id}' braucht mindestens 2 Folge-Schritte")
    # Erreichbarkeit vom Start aus
    if model.start in steps:
        seen: set[str] = set()
        queue = [model.start]
        while queue:
            cur = queue.pop()
            if cur in seen or cur not in steps:
                continue
            seen.add(cur)
            queue.extend(steps[cur].next)
        for s in model.steps:
            if s.id not in seen:
                issues.append(f"Schritt '{s.id}' ist vom Start aus nicht erreichbar")
    return issues


class Engine:
    """Führt Prozessläufe aus. Handler werden pro Schritt-ID registriert (Code, kein LLM)."""

    def __init__(self, advisor: Advisor | None = None, rbac: RbacPolicy | None = None):
        self.advisor: Advisor = advisor or RuleAdvisor()
        self.rbac: RbacPolicy = rbac or RbacPolicy()  # Default: OFF, rückwärtskompatibel
        self.handlers: dict[str, Handler] = {}
        self._models: dict[str, ProcessModel] = {}

    def register(self, step_id: str, handler: Handler) -> None:
        self.handlers[step_id] = handler

    def resume(self, run: ProcessRun, model: ProcessModel) -> None:
        """Persistierten Lauf wieder anbinden (die Engine hält Modelle nur im Speicher)."""
        if run.process_id != model.id:
            raise ValueError(f"Lauf gehört zu '{run.process_id}', nicht zu '{model.id}'")
        self._models[run.id] = model

    def start(self, model: ProcessModel, context: dict[str, Any] | None = None) -> ProcessRun:
        issues = validate(model)
        if issues:
            raise ProcessValidationError("; ".join(issues))
        run = ProcessRun(
            id=str(uuid.uuid4()),
            process_id=model.id,
            current_step=model.start,
            context=dict(context or {}),
        )
        self._models[run.id] = model
        self._log(run, model.start, "PROCESS_STARTED", {"process": model.name})
        return run

    def advance(self, run: ProcessRun) -> ProcessRun:
        """Läuft, bis der Prozess endet oder auf einen Menschen wartet."""
        steps = self._models[run.id].step_map()
        for _ in range(MAX_STEPS_PER_ADVANCE):
            if run.status != RunStatus.RUNNING:
                break
            step = steps[run.current_step]
            if step.kind == StepKind.END:
                run.status = RunStatus.COMPLETED
                self._log(run, step.id, "PROCESS_COMPLETED", {})
                break
            proposal = self.advisor.propose(step, run.context)
            self._log(run, step.id, "PROPOSAL", proposal.model_dump())

            needs_human = (
                step.kind == StepKind.APPROVAL
                or step.autonomy <= AutonomyLevel.ADVISOR
                # DECISION ohne registrierten Handler: der Mensch wählt den Zweig
                or (step.kind == StepKind.DECISION and step.id not in self.handlers)
            )
            if needs_human:
                self._request_approval(run, step, proposal, prepared=False)
                break
            if step.autonomy == AutonomyLevel.SEMI_AUTO:
                self._execute(run, step)  # KI bereitet vor …
                self._request_approval(run, step, proposal, prepared=True)  # … Mensch gibt frei
                break
            # AUTONOMOUS — aber nur bei ausreichender Konfidenz, sonst harte Eskalation
            if proposal.confidence < CONFIDENCE_THRESHOLD:
                self._log(
                    run,
                    step.id,
                    "ESCALATED",
                    {"confidence": proposal.confidence, "threshold": CONFIDENCE_THRESHOLD},
                )
                self._request_approval(run, step, proposal, prepared=False)
                break
            result = self._execute(run, step)
            self._transition(run, step, result)
        return run

    def approve(
        self,
        run: ProcessRun,
        approved: bool,
        comment: str = "",
        next_step: str | None = None,
        principal: Principal | None = None,
    ) -> ProcessRun:
        """Menschliche Entscheidung: freigeben/ablehnen; `next_step` wählt den Zweig.

        Ist die RBAC-Policy aktiv, muss `principal` die Rolle der Lane tragen.
        Ein abgelehnter Versuch verändert den Lauf nicht, wird aber in die
        Audit-Chain geschrieben — verweigerte Freigaben sind so belegbar.
        """
        if run.pending is None or run.status != RunStatus.WAITING_APPROVAL:
            raise ValueError("Kein offener Freigabe-Vorgang")
        pending = run.pending
        steps = self._models[run.id].step_map()
        step = steps[pending.step_id]
        try:
            self.rbac.check(principal, pending.role)
        except ApprovalDenied as denied:
            self._log(
                run,
                step.id,
                "APPROVAL_DENIED",
                {
                    "principal": denied.principal.id,
                    "roles": denied.principal.roles,
                    "required_role": denied.required,
                    "authenticated": denied.principal.authenticated,
                },
            )
            raise
        self._log(
            run,
            step.id,
            "APPROVAL_DECISION",
            {
                "approved": approved,
                "comment": comment,
                "next_step": next_step,
                "principal": principal.id if principal else None,
            },
        )
        run.pending = None
        if not approved:
            run.status = RunStatus.ABORTED
            self._log(run, step.id, "PROCESS_ABORTED", {"reason": comment or "abgelehnt"})
            return run
        run.status = RunStatus.RUNNING
        if pending.prepared:  # SEMI_AUTO: Handler lief schon vor der Freigabe, nur noch committen
            result = dict(run.context.pop("_prepared_result", {}))
        elif step.kind == StepKind.DECISION and step.id not in self.handlers:
            result = {"_next": next_step or pending.proposal.next_step}
        else:
            result = self._execute(run, step)
        if next_step is not None:  # der Mensch darf den Übergang übersteuern (validiert unten)
            result["_next"] = next_step
        self._transition(run, step, result)
        return self.advance(run)

    # --- intern ---------------------------------------------------------------

    def _request_approval(
        self, run: ProcessRun, step: ProcessStep, proposal: Proposal, prepared: bool
    ) -> None:
        run.pending = ApprovalItem(
            step_id=step.id, proposal=proposal, role=step.role, prepared=prepared
        )
        run.status = RunStatus.WAITING_APPROVAL
        self._log(run, step.id, "APPROVAL_REQUESTED", {"role": step.role or "beliebig"})

    def _execute(self, run: ProcessRun, step: ProcessStep) -> dict[str, Any]:
        handler = self.handlers.get(step.id)
        result: dict[str, Any] = handler(step, dict(run.context)) if handler else {}
        run.context.update({k: v for k, v in result.items() if not k.startswith("_")})
        if step.autonomy == AutonomyLevel.SEMI_AUTO:
            run.context["_prepared_result"] = {k: v for k, v in result.items()}
        self._log(run, step.id, "STEP_EXECUTED", {"result": result})
        return result

    def _transition(self, run: ProcessRun, step: ProcessStep, result: dict[str, Any]) -> None:
        if step.kind == StepKind.DECISION:
            nxt = result.get("_next")
            if nxt not in step.next:
                raise ProcessValidationError(
                    f"DECISION '{step.id}': Handler muss '_next' aus {step.next} liefern"
                )
        else:
            nxt = result.get("_next") or step.next[0]
            if nxt not in step.next:
                raise ProcessValidationError(f"Ungültiger Übergang '{step.id}' → '{nxt}'")
        run.context.pop("_prepared_result", None)
        run.current_step = str(nxt)
        self._log(run, step.id, "TRANSITION", {"to": nxt})

    def _log(self, run: ProcessRun, step_id: str, type_: str, payload: dict[str, Any]) -> None:
        seq = len(run.events)
        ts = datetime.now(timezone.utc).isoformat()
        prev = run.events[-1].hash if run.events else GENESIS_HASH
        run.events.append(
            RunEvent(
                seq=seq,
                ts=ts,
                step_id=step_id,
                type=type_,
                payload=payload,
                prev_hash=prev,
                hash=event_hash(prev, seq, ts, step_id, type_, payload),
            )
        )
