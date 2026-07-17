"""Branchen-Vorlagen.

Zwei handgeschriebene Mini-Vorlagen (`*-mini`) plus die 10 sap-agent-Vorlagen
aus `templates_data/*.json` (camelCase-Quellformat, via `interop.from_sap_agent`
konvertiert). Regenerieren: `python scripts/import_sap_templates.py`.
"""

from __future__ import annotations

import json
from pathlib import Path

from .interop import from_sap_agent
from .models import AutonomyLevel, ProcessModel, ProcessStep, StepKind

_DATA_DIR = Path(__file__).parent / "templates_data"


def template_ids() -> list[str]:
    """Alle verfügbaren Vorlagen-IDs (eingebaut + importiert), sortiert."""
    imported = [p.stem for p in _DATA_DIR.glob("*.json")] if _DATA_DIR.is_dir() else []
    return sorted([*_BUILTIN, *imported])


def load_template(template_id: str) -> ProcessModel:
    if template_id in _BUILTIN:
        return _BUILTIN[template_id]()
    path = _DATA_DIR / f"{template_id}.json"
    if not path.is_file():
        raise KeyError(f"Unbekannte Vorlage '{template_id}' — verfügbar: {template_ids()}")
    return from_sap_agent(json.loads(path.read_text(encoding="utf-8")))


def all_templates() -> dict[str, ProcessModel]:
    return {tid: load_template(tid) for tid in template_ids()}


def invoice_approval() -> ProcessModel:
    """Rechnungsfreigabe (Finance): Erfassen → Prüfen → Freigeben → Buchen."""
    return ProcessModel(
        id="finance-invoice-mini",
        name="Rechnungsfreigabe",
        description="Eingangsrechnung erfassen, prüfen, freigeben, buchen",
        start="erfassen",
        steps=[
            ProcessStep(
                id="erfassen",
                name="Rechnung erfassen",
                autonomy=AutonomyLevel.AUTONOMOUS,
                requires=["betrag", "lieferant"],
                next=["pruefen"],
            ),
            ProcessStep(
                id="pruefen",
                name="Rechnung prüfen",
                kind=StepKind.DECISION,
                autonomy=AutonomyLevel.AUTONOMOUS,
                next=["freigeben", "klaeren"],
            ),
            ProcessStep(
                id="klaeren",
                name="Abweichung klären",
                autonomy=AutonomyLevel.ADVISOR,
                role="Einkauf",
                next=["pruefen"],
            ),
            ProcessStep(
                id="freigeben",
                name="Zahlung freigeben",
                kind=StepKind.APPROVAL,
                autonomy=AutonomyLevel.SEMI_AUTO,
                role="Buchhaltung",
                next=["buchen"],
            ),
            ProcessStep(
                id="buchen",
                name="Zahlung buchen",
                autonomy=AutonomyLevel.AUTONOMOUS,
                next=["ende"],
            ),
            ProcessStep(id="ende", name="Abgeschlossen", kind=StepKind.END),
        ],
    )


def export_doc_check() -> ProcessModel:
    """Export-Dokumentprüfung (Kurzform der sap-agent Skill-Kette 1→5)."""
    return ProcessModel(
        id="export-doc-check-mini",
        name="Export-Dokumentprüfung",
        description="Handelsdokument extrahieren, prüfen, Vorgang anlegen",
        start="extrahieren",
        steps=[
            ProcessStep(
                id="extrahieren",
                name="Dokument extrahieren",
                autonomy=AutonomyLevel.AUTONOMOUS,
                requires=["dokument"],
                next=["compliance"],
            ),
            ProcessStep(
                id="compliance",
                name="Compliance prüfen",
                kind=StepKind.DECISION,
                autonomy=AutonomyLevel.AUTONOMOUS,
                next=["vorgang", "review"],
            ),
            ProcessStep(
                id="review",
                name="Manuelle Prüfung",
                kind=StepKind.APPROVAL,
                role="Exportkontrolle",
                next=["vorgang"],
            ),
            ProcessStep(
                id="vorgang",
                name="Vorgang anlegen",
                autonomy=AutonomyLevel.AUTONOMOUS,
                next=["ende"],
            ),
            ProcessStep(id="ende", name="Abgeschlossen", kind=StepKind.END),
        ],
    )


_BUILTIN = {"finance-invoice-mini": invoice_approval, "export-doc-check-mini": export_doc_check}
