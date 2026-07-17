"""Regeneriert prozessos/templates_data/*.json aus sap-agent/process_modeling.

Aufruf (Repo-Nachbarschaft vorausgesetzt):
    python scripts/import_sap_templates.py [pfad-zu-sap-agent]

Die JSONs sind die camelCase-`ProcessDefinition`-Dumps (Quellformat bleibt
erhalten); geladen werden sie über `prozessos.interop.from_sap_agent`.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

DEFAULT_SAP_AGENT = Path(__file__).resolve().parents[2] / "sap-agent"
OUT_DIR = Path(__file__).resolve().parents[1] / "prozessos" / "templates_data"


def main() -> None:
    sap_agent = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_SAP_AGENT
    sys.path.insert(0, str(sap_agent))
    from process_modeling.templates import TEMPLATES  # noqa: PLC0415

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for template_id, definition in sorted(TEMPLATES.items()):
        data = definition.model_dump(by_alias=True, mode="json")
        path = OUT_DIR / f"{template_id}.json"
        path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        print(f"✓ {path.name}")


if __name__ == "__main__":
    main()
