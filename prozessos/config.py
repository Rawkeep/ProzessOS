"""Zentrale Konfiguration via Umgebungsvariablen (Präfix ``POS_``), keine Magic Numbers."""

from __future__ import annotations

import os
from pathlib import Path

from pydantic import BaseModel


class Settings(BaseModel):
    db_path: Path = Path("prozessos.db")
    api_key: str | None = None  # gesetzt ⇒ alle API-Endpunkte verlangen X-API-Key
    host: str = "127.0.0.1"
    port: int = 8330


def get_settings() -> Settings:
    return Settings(
        db_path=Path(os.environ.get("POS_DB", "prozessos.db")),
        api_key=os.environ.get("POS_API_KEY") or None,
        host=os.environ.get("POS_HOST", "127.0.0.1"),
        port=int(os.environ.get("POS_PORT", "8330")),
    )
