"""RBAC an der Freigabe: die Lane-Rolle entscheidet, wer freigeben darf."""

from __future__ import annotations

import pytest

from prozessos.engine import Engine
from prozessos.models import AutonomyLevel, ProcessModel, ProcessStep, StepKind
from prozessos.rbac import (
    ApprovalDenied,
    Principal,
    RbacMode,
    RbacPolicy,
    parse_role_bindings,
    principal_from_request,
)


def _model() -> ProcessModel:
    return ProcessModel(
        id="p1",
        name="Freigabe-Prozess",
        start="pruefen",
        steps=[
            ProcessStep(
                id="pruefen",
                name="Rechnung prüfen",
                kind=StepKind.APPROVAL,
                role="finanzen",
                next=["fertig"],
            ),
            ProcessStep(id="fertig", name="Ende", kind=StepKind.END),
        ],
    )


def _waiting(mode: RbacMode) -> tuple[Engine, object]:
    engine = Engine(rbac=RbacPolicy(mode=mode))
    run = engine.start(_model())
    engine.advance(run)
    return engine, run


def test_ohne_rolle_wird_abgelehnt() -> None:
    engine, run = _waiting(RbacMode.ENFORCE)
    with pytest.raises(ApprovalDenied):
        engine.approve(run, approved=True, principal=Principal(id="bob", roles=["einkauf"]))


def test_passende_rolle_gibt_frei() -> None:
    engine, run = _waiting(RbacMode.ENFORCE)
    engine.approve(run, approved=True, principal=Principal(id="ana", roles=["finanzen"]))
    assert run.status.value == "completed"


def test_admin_darf_jede_lane() -> None:
    engine, run = _waiting(RbacMode.ENFORCE)
    engine.approve(run, approved=True, principal=Principal(id="root", roles=["admin"]))
    assert run.status.value == "completed"


def test_modus_off_prueft_nicht() -> None:
    """Rückwärtskompatibilität: ohne Policy verhält sich approve() wie bisher."""
    engine, run = _waiting(RbacMode.OFF)
    engine.approve(run, approved=True)  # ganz ohne Principal
    assert run.status.value == "completed"


def test_verweigerung_landet_in_der_audit_chain() -> None:
    engine, run = _waiting(RbacMode.ENFORCE)
    before = len(run.events)
    with pytest.raises(ApprovalDenied):
        engine.approve(run, approved=True, principal=Principal(id="bob", roles=[]))
    denied = [e for e in run.events if e.type == "APPROVAL_DENIED"]
    assert len(denied) == 1
    assert denied[0].payload["required_role"] == "finanzen"
    assert len(run.events) == before + 1
    # Der Lauf bleibt unverändert wartend — eine verweigerte Freigabe ist keine Ablehnung.
    assert run.status.value == "waiting_approval"
    assert run.pending is not None


def test_verweigerung_bricht_die_hash_kette_nicht() -> None:
    from prozessos.audit import verify_chain

    engine, run = _waiting(RbacMode.ENFORCE)
    with pytest.raises(ApprovalDenied):
        engine.approve(run, approved=True, principal=Principal(id="bob", roles=[]))
    engine.approve(run, approved=True, principal=Principal(id="ana", roles=["finanzen"]))
    assert verify_chain(run.events)


def test_schritt_ohne_rolle_ist_frei_freigebbar() -> None:
    model = ProcessModel(
        id="p2",
        name="ohne Lane",
        start="a",
        steps=[
            ProcessStep(id="a", name="A", autonomy=AutonomyLevel.OBSERVER, next=["e"]),
            ProcessStep(id="e", name="Ende", kind=StepKind.END),
        ],
    )
    engine = Engine(rbac=RbacPolicy(mode=RbacMode.ENFORCE))
    run = engine.start(model)
    engine.advance(run)
    engine.approve(run, approved=True, principal=Principal(id="wer-auch-immer", roles=[]))
    assert run.status.value == "completed"


class TestRoleBindings:
    def test_parst_mehrere_bindungen(self) -> None:
        assert parse_role_bindings("k1:einkauf,leitung;k2:finanzen") == {
            "k1": ["einkauf", "leitung"],
            "k2": ["finanzen"],
        }

    def test_verwirft_unvollstaendige_segmente(self) -> None:
        # "k3:" ohne Rollen darf keine rollenlose Bindung anlegen — das sähe aus
        # wie "authentifiziert, aber ohne Rechte" statt wie ein Konfigurationsfehler.
        assert parse_role_bindings("k3:;;k4:ok;kaputt") == {"k4": ["ok"]}

    def test_leer(self) -> None:
        assert parse_role_bindings(None) == {}

    def test_bindung_schlaegt_header(self) -> None:
        p = principal_from_request("k1", "admin", {"k1": ["einkauf"]})
        assert p.roles == ["einkauf"] and p.authenticated

    def test_unbekannter_key_bekommt_keine_rollen(self) -> None:
        p = principal_from_request("fremd", "admin", {"k1": ["einkauf"]})
        assert p.roles == [] and not p.authenticated

    def test_ohne_bindungen_faellt_auf_header_zurueck(self) -> None:
        p = principal_from_request(None, "finanzen, leitung", {})
        assert p.roles == ["finanzen", "leitung"]
        assert not p.authenticated  # Header ist Zuordnung, keine Authentifizierung
