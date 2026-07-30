"""Rollenbasierte Freigabe: wer darf welche Lane freigeben.

Deterministisch wie alles Entscheidende in ProzessOS — kein LLM, keine Heuristik.
Ein Schritt trägt in ``ProcessStep.role`` die zuständige Rolle (Swimlane); genau
diese Rolle muss der Freigebende besitzen.

Zwei Betriebsarten, bewusst getrennt, weil sie unterschiedlich viel wert sind:

``off`` (Default)
    Keine Prüfung. Rückwärtskompatibel — bestehende Läufe und Skripte, die
    ``Engine.approve`` ohne Principal aufrufen, verhalten sich unverändert.

``enforce``
    ``ApprovalItem.role`` muss in den Rollen des Principals liegen (oder der
    Principal trägt die Admin-Rolle). Schritte ohne Rolle sind für jeden
    Authentifizierten freigebbar.

**Wie belastbar die Identität ist, hängt davon ab, woher die Rollen kommen:**
Sind in der Konfiguration Bindungen ``API-Key → Rollen`` hinterlegt, ist der
Principal *authentifiziert* — die Rollen folgen aus dem vorgelegten Schlüssel.
Ohne Bindungen fällt die API auf den Header ``X-Roles`` zurück; das ist dann nur
noch **Zuordnung für die Audit-Chain**, keine Authentifizierung, weil jeder
Aufrufer mit gültigem API-Key sich beliebige Rollen zuschreiben kann. Diese
Unterscheidung nicht verwischen — sie steht so auch in der README.
"""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, Field

ADMIN_ROLE = "admin"  # darf jede Lane freigeben


class RbacMode(str, Enum):
    OFF = "off"
    ENFORCE = "enforce"


class Principal(BaseModel):
    """Wer handelt. ``authenticated`` unterscheidet Schlüssel-Bindung von Header-Angabe."""

    id: str = "anonymous"
    roles: list[str] = Field(default_factory=list)
    authenticated: bool = False

    def has(self, role: str) -> bool:
        return role in self.roles or ADMIN_ROLE in self.roles


class ApprovalDenied(PermissionError):
    """Freigabe abgelehnt, weil die Rolle fehlt. Der Versuch wird trotzdem auditiert."""

    def __init__(self, principal: Principal, required: str):
        self.principal = principal
        self.required = required
        super().__init__(
            f"'{principal.id}' darf die Lane '{required}' nicht freigeben "
            f"(Rollen: {', '.join(principal.roles) or 'keine'})"
        )


class RbacPolicy(BaseModel):
    """Die Regel selbst — zentral, damit die Engine keine Magic Strings kennt."""

    mode: RbacMode = RbacMode.OFF

    def check(self, principal: Principal | None, required_role: str | None) -> None:
        """Wirft ``ApprovalDenied``, wenn die Freigabe unzulässig ist."""
        if self.mode is RbacMode.OFF or required_role is None:
            return
        who = principal or Principal()
        if not who.has(required_role):
            raise ApprovalDenied(who, required_role)


def parse_role_bindings(raw: str | None) -> dict[str, list[str]]:
    """``"key1:einkauf,leitung;key2:finanzen"`` → ``{"key1": [...], "key2": [...]}``.

    Leere oder unvollständige Segmente werden verworfen, statt still eine
    rollenlose Bindung anzulegen — eine kaputte Konfiguration darf nicht wie
    "authentifiziert, aber ohne Rechte" aussehen.
    """
    bindings: dict[str, list[str]] = {}
    for segment in (raw or "").split(";"):
        segment = segment.strip()
        if not segment or ":" not in segment:
            continue
        key, _, roles = segment.partition(":")
        key = key.strip()
        parsed = [r.strip() for r in roles.split(",") if r.strip()]
        if key and parsed:
            bindings[key] = parsed
    return bindings


def principal_from_request(
    api_key: str | None,
    header_roles: str | None,
    bindings: dict[str, list[str]],
) -> Principal:
    """Baut den Principal — Schlüssel-Bindung schlägt Header, immer."""
    if bindings:
        roles = bindings.get(api_key or "")
        if roles is None:
            return Principal(id="unbekannt", roles=[], authenticated=False)
        return Principal(id=f"key:{(api_key or '')[:6]}…", roles=list(roles), authenticated=True)
    parsed = [r.strip() for r in (header_roles or "").split(",") if r.strip()]
    return Principal(id="header", roles=parsed, authenticated=False)
