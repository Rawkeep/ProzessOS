"""HTTP-API End-to-End (übersprungen, wenn fastapi/httpx nicht installiert sind)."""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402

from prozessos.api import create_app  # noqa: E402
from prozessos.config import Settings  # noqa: E402


@pytest.fixture()
def client(tmp_path: Path) -> TestClient:
    return TestClient(create_app(Settings(db_path=tmp_path / "api.db")))


def test_health_und_templates(client: TestClient) -> None:
    assert client.get("/api/health").json()["status"] == "ok"
    templates = client.get("/api/templates").json()
    assert len(templates) == 12


def test_run_mit_menschlicher_decision(client: TestClient) -> None:
    # Ohne Code-Handler geht die DECISION 'pruefen' als Zweig-Auswahl an den Menschen
    run = client.post(
        "/api/runs",
        json={
            "template_id": "finance-invoice-mini",
            "context": {"betrag": 9.0, "lieferant": "ACME"},
        },
    ).json()
    assert run["status"] == "waiting_approval"
    assert run["pending"]["step_id"] == "pruefen"

    run = client.post(
        f"/api/runs/{run['id']}/decision", json={"approved": True, "next_step": "freigeben"}
    ).json()
    assert run["pending"]["step_id"] == "freigeben"  # APPROVAL wartet zwingend

    run = client.post(f"/api/runs/{run['id']}/decision", json={"approved": True}).json()
    assert run["status"] == "completed"

    detail = client.get(f"/api/runs/{run['id']}").json()
    assert detail["audit_ok"] is True
    assert client.get(f"/api/runs/{run['id']}/bpmn").status_code == 200


def test_ablehnung_bricht_ab(client: TestClient) -> None:
    run = client.post(
        "/api/runs", json={"template_id": "export-doc-check-mini", "context": {"dokument": "x"}}
    ).json()
    run = client.post(
        f"/api/runs/{run['id']}/decision", json={"approved": False, "comment": "Sanktionstreffer"}
    ).json()
    assert run["status"] == "aborted"


def test_api_key_wird_erzwungen(tmp_path: Path) -> None:
    app = create_app(Settings(db_path=tmp_path / "k.db", api_key="geheim"))
    c = TestClient(app)
    assert c.get("/api/health").status_code == 200  # health bleibt offen
    assert c.get("/api/runs").status_code == 401
    assert c.get("/api/runs", headers={"X-API-Key": "falsch"}).status_code == 401
    assert c.get("/api/runs", headers={"X-API-Key": "geheim"}).status_code == 200


def test_unbekannte_vorlage_404(client: TestClient) -> None:
    assert client.post("/api/runs", json={"template_id": "nope"}).status_code == 404
