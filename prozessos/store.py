"""SQLite-Persistenz (WAL) für Läufe + Audit-Events.

Das Modell wird mit dem Lauf gespeichert, damit `load()` ohne weitere Quelle
einen wieder anbindbaren (`Engine.resume`) Zustand liefert. Events werden nur
angehängt, nie überschrieben — die Audit-Chain bleibt unangetastet.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any

from .models import ProcessModel, ProcessRun, RunEvent

_SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id TEXT PRIMARY KEY,
    process_id TEXT NOT NULL,
    status TEXT NOT NULL,
    current_step TEXT NOT NULL,
    context TEXT NOT NULL,
    pending TEXT,
    model TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE TABLE IF NOT EXISTS events (
    run_id TEXT NOT NULL,
    seq INTEGER NOT NULL,
    ts TEXT NOT NULL,
    step_id TEXT NOT NULL,
    type TEXT NOT NULL,
    payload TEXT NOT NULL,
    prev_hash TEXT NOT NULL,
    hash TEXT NOT NULL,
    PRIMARY KEY (run_id, seq)
);
"""


class SqliteStore:
    def __init__(self, path: str | Path):
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.executescript(_SCHEMA)

    def close(self) -> None:
        self._conn.close()

    def save(self, run: ProcessRun, model: ProcessModel) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                """INSERT INTO runs (id, process_id, status, current_step, context, pending, model)
                   VALUES (?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(id) DO UPDATE SET
                     status=excluded.status, current_step=excluded.current_step,
                     context=excluded.context, pending=excluded.pending,
                     updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')""",
                (
                    run.id,
                    run.process_id,
                    run.status.value,
                    run.current_step,
                    json.dumps(run.context, ensure_ascii=False, default=str),
                    run.pending.model_dump_json() if run.pending else None,
                    model.model_dump_json(),
                ),
            )
            row = self._conn.execute(
                "SELECT COALESCE(MAX(seq), -1) AS m FROM events WHERE run_id = ?", (run.id,)
            ).fetchone()
            for e in run.events[int(row["m"]) + 1 :]:  # nur anhängen — nie umschreiben
                self._conn.execute(
                    "INSERT INTO events VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        run.id,
                        e.seq,
                        e.ts,
                        e.step_id,
                        e.type,
                        json.dumps(e.payload, ensure_ascii=False, default=str),
                        e.prev_hash,
                        e.hash,
                    ),
                )

    def load(self, run_id: str) -> tuple[ProcessRun, ProcessModel]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
            if row is None:
                raise KeyError(f"Lauf '{run_id}' nicht gefunden")
            event_rows = self._conn.execute(
                "SELECT * FROM events WHERE run_id = ? ORDER BY seq", (run_id,)
            ).fetchall()
        events = [
            RunEvent(
                seq=r["seq"],
                ts=r["ts"],
                step_id=r["step_id"],
                type=r["type"],
                payload=json.loads(r["payload"]),
                prev_hash=r["prev_hash"],
                hash=r["hash"],
            )
            for r in event_rows
        ]
        run = ProcessRun.model_validate(
            {
                "id": row["id"],
                "process_id": row["process_id"],
                "status": row["status"],
                "current_step": row["current_step"],
                "context": json.loads(row["context"]),
                "pending": json.loads(row["pending"]) if row["pending"] else None,
                "events": [e.model_dump() for e in events],
            }
        )
        return run, ProcessModel.model_validate_json(row["model"])

    def list_runs(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """SELECT r.id, r.process_id, r.status, r.current_step, r.updated_at,
                          (SELECT COUNT(*) FROM events e WHERE e.run_id = r.id) AS event_count
                   FROM runs r ORDER BY r.updated_at DESC"""
            ).fetchall()
        return [dict(r) for r in rows]

    def load_all(self) -> list[tuple[ProcessRun, ProcessModel]]:
        return [self.load(r["id"]) for r in self.list_runs()]
