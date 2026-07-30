"""HTTP-API + Web-UI (Extra ``.[api]`` — FastAPI/uvicorn werden lazy importiert).

Sicherheits-Invarianten (nicht aufweichen):
- Ist ``POS_API_KEY`` gesetzt, verlangen alle ``/api/*``-Endpunkte außer
  ``/api/health`` den Header ``X-API-Key`` (compare_digest).
- ``serve()`` bindet außerhalb von localhost nur mit gesetztem Key.
- Läufe über die API haben keine Code-Handler ⇒ jede DECISION geht als
  Zweig-Auswahl an den Menschen; die Engine-Invarianten gelten unverändert.

Hinweis: KEIN ``from __future__ import annotations`` in dieser Datei — FastAPI
muss die lazy definierten Annotationen zur Laufzeit auflösen können.
"""

import hmac
from pathlib import Path
from typing import Any

from .audit import verify_chain
from .bpmn import to_bpmn
from .config import Settings, get_settings
from .engine import Engine, validate
from .learning import calibrate, calibrate_confidence
from .models import ProcessModel, RunStatus
from .n8n import to_n8n
from .rbac import ApprovalDenied, RbacPolicy, principal_from_request
from .store import SqliteStore
from .templates import load_template, template_ids

_STATIC_DIR = Path(__file__).parent / "static"


def create_app(settings: Settings | None = None) -> Any:
    from fastapi import Body, FastAPI, Header, HTTPException, Response
    from fastapi.responses import FileResponse, JSONResponse

    cfg = settings or get_settings()
    app = FastAPI(title="ProzessOS", version="0.3.0")
    engine = Engine(rbac=RbacPolicy(mode=cfg.rbac_mode))
    store = SqliteStore(cfg.db_path)
    app.state.engine, app.state.store = engine, store

    def check_key(x_api_key: str | None) -> None:
        if cfg.api_key and not hmac.compare_digest(x_api_key or "", cfg.api_key):
            raise HTTPException(status_code=401, detail="X-API-Key fehlt oder ist falsch")

    def parse_model(raw: Any) -> ProcessModel:
        """Modell aus dem Request-Body — Validierungsfehler werden zu 422, nicht 500."""
        try:
            return ProcessModel.model_validate(raw)
        except Exception as exc:
            raise HTTPException(status_code=422, detail=f"Ungültiges Prozessmodell: {exc}") from exc

    def run_summary(run: Any) -> dict[str, Any]:
        return {
            "id": run.id,
            "process_id": run.process_id,
            "status": run.status.value,
            "current_step": run.current_step,
            "context": run.context,
            "pending": run.pending.model_dump() if run.pending else None,
            "event_count": len(run.events),
        }

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {"status": "ok", "service": "prozessos"}

    @app.get("/api/templates")
    def templates(x_api_key: str | None = Header(default=None)) -> list[dict[str, Any]]:
        check_key(x_api_key)
        result = []
        for tid in template_ids():
            m = load_template(tid)
            result.append(
                {
                    "id": tid,
                    "name": m.name,
                    "industry": m.industry,
                    "description": m.description,
                    "step_count": len(m.steps),
                    "steps": [s.model_dump() for s in m.steps],
                    "start": m.start,
                }
            )
        return result

    @app.post("/api/runs")
    def start_run(
        body: dict[str, Any] = Body(...), x_api_key: str | None = Header(default=None)
    ) -> dict[str, Any]:
        check_key(x_api_key)
        # Entweder eine Vorlage referenzieren oder ein eigenes Modell mitschicken
        # (letzteres speist den Prozess-Editor).
        if body.get("model") is not None:
            model = parse_model(body["model"])
        else:
            template_id = body.get("template_id")
            if not template_id:
                raise HTTPException(status_code=422, detail="template_id oder model fehlt")
            try:
                model = load_template(template_id)
            except KeyError as exc:
                raise HTTPException(status_code=404, detail=str(exc)) from exc
        try:
            run = engine.start(model, body.get("context") or {})
        except ValueError as exc:  # ProcessValidationError — ungültiges Modell ist Nutzerfehler
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        engine.advance(run)
        store.save(run, model)
        return run_summary(run)

    @app.post("/api/validate")
    def validate_model(
        body: dict[str, Any] = Body(...), x_api_key: str | None = Header(default=None)
    ) -> dict[str, Any]:
        """Statische Modellprüfung für den Editor — ohne Lauf, ohne Seiteneffekt."""
        check_key(x_api_key)
        model = parse_model(body.get("model", body))
        issues = validate(model)
        return {"ok": not issues, "issues": issues, "step_count": len(model.steps)}

    @app.get("/api/runs")
    def list_runs(x_api_key: str | None = Header(default=None)) -> list[dict[str, Any]]:
        check_key(x_api_key)
        return store.list_runs()

    @app.get("/api/runs/{run_id}")
    def get_run(run_id: str, x_api_key: str | None = Header(default=None)) -> dict[str, Any]:
        check_key(x_api_key)
        try:
            run, model = store.load(run_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        data = run_summary(run)
        data["model"] = model.model_dump()
        data["events"] = [e.model_dump() for e in run.events]
        data["audit_ok"] = verify_chain(run.events)
        return data

    @app.post("/api/runs/{run_id}/decision")
    def decide(
        run_id: str,
        body: dict[str, Any] = Body(...),
        x_api_key: str | None = Header(default=None),
        x_roles: str | None = Header(default=None),
    ) -> dict[str, Any]:
        check_key(x_api_key)
        try:
            run, model = store.load(run_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        if run.status != RunStatus.WAITING_APPROVAL:
            raise HTTPException(status_code=409, detail="Lauf wartet nicht auf eine Freigabe")
        engine.resume(run, model)
        principal = principal_from_request(x_api_key, x_roles, cfg.role_bindings)
        try:
            engine.approve(
                run,
                approved=bool(body.get("approved")),
                comment=str(body.get("comment") or ""),
                next_step=body.get("next_step"),
                principal=principal,
            )
        except ApprovalDenied as exc:
            # Der verweigerte Versuch steht schon in der Audit-Chain — mitspeichern,
            # sonst geht der Nachweis beim nächsten Laden verloren.
            store.save(run, model)
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        store.save(run, model)
        return run_summary(run)

    @app.get("/api/runs/{run_id}/bpmn")
    def run_bpmn(run_id: str, x_api_key: str | None = Header(default=None)) -> Response:
        check_key(x_api_key)
        try:
            _, model = store.load(run_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return Response(content=to_bpmn(model), media_type="application/xml")

    @app.get("/api/templates/{template_id}/bpmn")
    def template_bpmn(template_id: str, x_api_key: str | None = Header(default=None)) -> Response:
        check_key(x_api_key)
        try:
            model = load_template(template_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return Response(content=to_bpmn(model), media_type="application/xml")

    @app.get("/api/templates/{template_id}/n8n")
    def template_n8n(
        template_id: str, x_api_key: str | None = Header(default=None)
    ) -> JSONResponse:
        check_key(x_api_key)
        try:
            model = load_template(template_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return JSONResponse(to_n8n(model))

    @app.get("/api/calibration")
    def calibration(x_api_key: str | None = Header(default=None)) -> list[dict[str, Any]]:
        check_key(x_api_key)
        return [s.model_dump() for s in calibrate(store.load_all())]

    @app.get("/api/calibration/confidence")
    def confidence_calibration(
        x_api_key: str | None = Header(default=None),
    ) -> list[dict[str, Any]]:
        """Empirische Konfidenz-Kurven je Advisor — Grundlage fürs Schwellwert-Tuning."""
        check_key(x_api_key)
        return [c.model_dump() for c in calibrate_confidence(store.load_all())]

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(_STATIC_DIR / "index.html")

    return app


def serve(settings: Settings | None = None) -> None:
    import uvicorn

    cfg = settings or get_settings()
    if cfg.host not in ("127.0.0.1", "localhost") and not cfg.api_key:
        raise SystemExit(
            "Bind außerhalb von localhost nur mit gesetztem POS_API_KEY — nicht aufweichen."
        )
    uvicorn.run(create_app(cfg), host=cfg.host, port=cfg.port)
