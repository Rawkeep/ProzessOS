"""API-Seite von Prozess-Editor und RBAC."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from prozessos.api import create_app
from prozessos.config import Settings
from prozessos.rbac import RbacMode

GUELTIG: dict[str, Any] = {
    "id": "entwurf",
    "name": "Entwurf",
    "start": "a",
    "steps": [
        {"id": "a", "name": "A", "kind": "approval", "role": "finanzen", "next": ["e"]},
        {"id": "e", "name": "Ende", "kind": "end"},
    ],
}


@pytest.fixture()
def client(tmp_path: Any) -> TestClient:
    return TestClient(create_app(Settings(db_path=tmp_path / "t.db")))


class TestValidate:
    def test_gueltiges_modell(self, client: TestClient) -> None:
        r = client.post("/api/validate", json={"model": GUELTIG})
        assert r.status_code == 200
        assert r.json() == {"ok": True, "issues": [], "step_count": 2}

    def test_findet_probleme(self, client: TestClient) -> None:
        kaputt = {**GUELTIG, "steps": [{"id": "a", "name": "A", "next": ["gibtsnicht"]}]}
        body = client.post("/api/validate", json={"model": kaputt}).json()
        assert body["ok"] is False
        assert any("gibtsnicht" in i for i in body["issues"])

    def test_schrott_gibt_422_statt_500(self, client: TestClient) -> None:
        assert client.post("/api/validate", json={"model": {"kein": "modell"}}).status_code == 422


class TestRunAusEigenemModell:
    def test_start_mit_inline_modell(self, client: TestClient) -> None:
        r = client.post("/api/runs", json={"model": GUELTIG, "context": {"betrag": 5}})
        assert r.status_code == 200
        assert r.json()["status"] == "waiting_approval"  # APPROVAL wartet immer

    def test_ungueltiges_modell_gibt_422(self, client: TestClient) -> None:
        ohne_ende = {**GUELTIG, "steps": [{"id": "a", "name": "A", "next": ["a"]}]}
        assert client.post("/api/runs", json={"model": ohne_ende}).status_code == 422

    def test_ohne_alles_gibt_422(self, client: TestClient) -> None:
        assert client.post("/api/runs", json={}).status_code == 422


class TestRbacUeberDieApi:
    def _app(self, tmp_path: Any, **kw: Any) -> TestClient:
        return TestClient(
            create_app(Settings(db_path=tmp_path / "r.db", rbac_mode=RbacMode.ENFORCE, **kw))
        )

    def test_falsche_rolle_gibt_403(self, tmp_path: Any) -> None:
        c = self._app(tmp_path)
        run_id = c.post("/api/runs", json={"model": GUELTIG}).json()["id"]
        r = c.post(
            f"/api/runs/{run_id}/decision", json={"approved": True}, headers={"X-Roles": "einkauf"}
        )
        assert r.status_code == 403

    def test_richtige_rolle_gibt_frei(self, tmp_path: Any) -> None:
        c = self._app(tmp_path)
        run_id = c.post("/api/runs", json={"model": GUELTIG}).json()["id"]
        r = c.post(
            f"/api/runs/{run_id}/decision", json={"approved": True}, headers={"X-Roles": "finanzen"}
        )
        assert r.status_code == 200
        assert r.json()["status"] == "completed"

    def test_verweigerung_ist_nach_dem_neuladen_noch_belegt(self, tmp_path: Any) -> None:
        """Der 403 darf den Audit-Eintrag nicht verschlucken — sonst ist er wertlos."""
        c = self._app(tmp_path)
        run_id = c.post("/api/runs", json={"model": GUELTIG}).json()["id"]
        c.post(f"/api/runs/{run_id}/decision", json={"approved": True}, headers={"X-Roles": "x"})
        detail = c.get(f"/api/runs/{run_id}").json()
        assert any(e["type"] == "APPROVAL_DENIED" for e in detail["events"])
        assert detail["audit_ok"] is True  # Hash-Kette bleibt intakt
        assert detail["status"] == "waiting_approval"  # weiterhin offen

    def test_schluesselbindung_schlaegt_header(self, tmp_path: Any) -> None:
        c = self._app(tmp_path, api_key="geheim", role_bindings={"geheim": ["einkauf"]})
        h = {"X-API-Key": "geheim"}
        run_id = c.post("/api/runs", json={"model": GUELTIG}, headers=h).json()["id"]
        # Header behauptet "finanzen" — die Bindung sagt "einkauf", also 403.
        r = c.post(
            f"/api/runs/{run_id}/decision",
            json={"approved": True},
            headers={**h, "X-Roles": "finanzen"},
        )
        assert r.status_code == 403


def test_konfidenz_endpunkt_antwortet_leer(client: TestClient) -> None:
    assert client.get("/api/calibration/confidence").json() == []
