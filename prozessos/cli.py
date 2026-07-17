"""CLI: ``prozessos info | templates | serve | export``."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .bpmn import to_bpmn
from .config import get_settings
from .n8n import to_n8n
from .templates import load_template, template_ids


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="prozessos", description="ProzessOS CLI")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("info", help="Version + Konfiguration anzeigen")
    sub.add_parser("templates", help="Verfügbare Prozess-Vorlagen auflisten")
    p_serve = sub.add_parser("serve", help="Web-UI + HTTP-API starten (Extra .[api])")
    p_serve.add_argument("--host", default=None)
    p_serve.add_argument("--port", type=int, default=None)
    p_export = sub.add_parser("export", help="Vorlage als BPMN/n8n exportieren")
    p_export.add_argument("template_id")
    p_export.add_argument("--format", choices=["bpmn", "n8n"], default="bpmn")
    p_export.add_argument("--out", type=Path, default=None)
    args = parser.parse_args(argv)

    if args.command == "info":
        cfg = get_settings()
        print(f"ProzessOS {__version__} — DB: {cfg.db_path} — {len(template_ids())} Vorlagen")
        return 0
    if args.command == "templates":
        for tid in template_ids():
            m = load_template(tid)
            industry = f" [{m.industry}]" if m.industry else ""
            print(f"{tid:<28} {m.name}{industry} ({len(m.steps)} Schritte)")
        return 0
    if args.command == "export":
        try:
            model = load_template(args.template_id)
        except KeyError as exc:
            print(exc, file=sys.stderr)
            return 2
        content = (
            to_bpmn(model)
            if args.format == "bpmn"
            else json.dumps(to_n8n(model), ensure_ascii=False, indent=2)
        )
        if args.out:
            args.out.write_text(content, encoding="utf-8")
            print(f"✓ {args.out}")
        else:
            print(content)
        return 0
    if args.command == "serve":
        cfg = get_settings()
        if args.host:
            cfg.host = args.host
        if args.port:
            cfg.port = args.port
        from .api import serve  # lazy: braucht Extra .[api]

        serve(cfg)
        return 0
    parser.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
