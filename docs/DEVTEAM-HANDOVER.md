# ProzessOS — Übergabe an das devteam

> **Auftrag:** ProzessOS von v0.2.0 zum Weltklasse-Produkt ausbauen.
> Dieses Dokument ist die Übergabe an das autonome Dev-Team
> ([`Rawkeep/devteam`](https://github.com/Rawkeep/devteam)): Kontext,
> Leitplanken und priorisierte Arbeitspakete — jedes Paket ist als
> `devteam task`-Auftrag formuliert und einzeln abnehmbar.

---

## 1 · Kontext (was devteam wissen muss)

ProzessOS ist ein **KI-gesteuertes Betriebssystem für Unternehmensprozesse**:
Prozesse modellieren (Pydantic / BPMN / n8n), deterministisch ausführen, mit
*verdienter* Autonomie (4 Stufen je Schritt), Human-in-the-Loop-Freigaben,
hash-verketteter Audit-Chain und Lernschleife. Lokal-first (SQLite, optional
Ollama), kein Cloud-Egress, DSGVO-bewusst.

- **Stand:** v0.2.0 — Engine, Store, BPMN/n8n-Export, FastAPI + Web-UI,
  12 Vorlagen, 31 Tests grün.
- **Einstieg:** `README.md` (Architektur + Invarianten), `prozessos/models.py`
  (der Vertrag), `prozessos/engine.py` (Kern).
- **Gates (immer grün halten):**
  `ruff format . && ruff check . && python -m mypy && python -m pytest -q`

### Invarianten — für devteam NICHT verhandelbar

Die 9 Invarianten aus dem README gelten für jedes Arbeitspaket, insbesondere:

1. **LLM schlägt vor, Code entscheidet** — Advisors liefern nur `Proposal`s.
2. **APPROVAL wartet immer auf einen Menschen** — keine Ausnahme, egal welche Stufe.
3. **Autonomie wird verdient** — Eskalation unter `CONFIDENCE_THRESHOLD`,
   Kalibrierung nur als Vorschlag (±1 Stufe), Anwendung durch Menschen.
4. **Audit-Chain ist append-only** — Events nie umschreiben.
5. **Kern bleibt dep-arm** (nur pydantic; fastapi/httpx lazy als Extras),
   Web-UI CDN-frei (vanilla JS).
6. **API-Key-Schutz nicht aufweichen** (`POS_API_KEY`, compare_digest,
   kein Bind außerhalb localhost ohne Key).

Jeder Task unten erbt zusätzlich: Tests für neues Verhalten sind Teil der
Abnahme; Doku (README/Docstrings) wird mitgezogen; Sprache: Doku/Kommentare/
Commits Deutsch, Code-Identifier Englisch.

---

## 2 · Zielbild „Weltklasse"

Ein Unternehmen kann ProzessOS **ohne uns** installieren, seine Prozesse
modellieren, ausführen und auditieren:

- **Sicher im Team nutzbar** — Rollen, Login, wer darf welche Lane freigeben.
- **Selbst modellierbar** — Prozess-Editor in der UI, nicht nur JSON/Vorlagen.
- **Angebunden** — Zeit-/Event-Trigger, Webhooks, E-Mail/CSV rein, REST raus.
- **Messbar** — Durchlaufzeiten, Automatisierungsgrad, Engpässe als Report.
- **Betreibbar** — Docker-Image, Backup, Update-Pfad, Betriebs-Doku.
- **Vertrauenswürdig** — Ollama-Advisor ehrlich kalibriert, E2E-getestet.

---

## 3 · Arbeitspakete (Reihenfolge = Priorität)

### Phase A — Team-tauglich (Fundament für alles Weitere)

#### WP-1 · RBAC an der Freigabe
```bash
devteam task "ProzessOS WP-1: RBAC an der Freigabe. Rollenmodell (Admin, Approver je Lane, Operator, Viewer) als Pydantic-Modelle in models.py; approve()/reject() in engine.py und api.py prüfen die Rolle gegen die Lane des Schritts; Store persistiert Nutzer+Rollen in SQLite; API: einfacher Token-Login (POS_API_KEY bleibt als Service-Key). UI: Freigabe-Inbox zeigt nur Einträge der eigenen Lanes. Invarianten aus README beachten, Tests + Doku mitliefern." --pr
```
**Akzeptanz:** Ein Approver der Lane „Finance" kann Finance-Schritte freigeben,
andere nicht (403); jede Freigabe landet mit Nutzer-ID in der Audit-Chain;
bestehende 31 Tests + neue Tests grün; README-Abschnitt „Rollen".

#### WP-2 · Auth & Mehrbenutzer in der Web-UI
```bash
devteam task "ProzessOS WP-2: Login für die Web-UI. Session-Login (HttpOnly-Cookie, argon2/bcrypt-Hash in SQLite) auf Basis der WP-1-Nutzer; CLI-Kommando 'prozessos user add/list/passwd'; Rate-Limit auf /login; UI zeigt angemeldeten Nutzer + Logout. Kern bleibt dep-arm: Auth-Deps ins Extra [api]. Tests + Doku." --pr
```
**Akzeptanz:** Ohne Login keine UI-Daten (401); Passwörter nur als Hash;
`prozessos user add` funktioniert; Audit-Events tragen den Nutzer.

### Phase B — Selbst modellierbar & angebunden

#### WP-3 · Prozess-Editor in der UI
```bash
devteam task "ProzessOS WP-3: Prozess-Editor in der Web-UI (vanilla JS, CDN-frei). Schritte anlegen/umbenennen/löschen, Reihenfolge und Zweige (DECISION) bearbeiten, Autonomie-Stufe je Schritt setzen, Lane zuweisen; Validierung über bestehendes validate() mit verständlichen Fehlermeldungen; Speichern als neue Modell-Version im Store (bestehende Läufe unberührt). Tests für die API-Endpunkte, UI-Smoke-Test." --pr
```
**Akzeptanz:** Vorlage laden → Schritt einfügen → validieren → speichern →
Lauf starten funktioniert komplett in der UI; ungültige Modelle werden mit
konkreter Fehlermeldung abgelehnt; Modell-Versionierung sichtbar.

#### WP-4 · Trigger & Scheduler
```bash
devteam task "ProzessOS WP-4: Trigger. Zeit-Trigger (Cron-Ausdruck je Prozess, Scheduler-Loop im Serve-Prozess) und Webhook-Trigger (POST /api/hooks/<token> startet definierten Prozess mit Payload als Kontext); Trigger-Verwaltung in Store+API+UI; jede Auslösung als Event in der Audit-Chain. Keine neuen Pflicht-Deps im Kern. Tests + Doku." --pr
```
**Akzeptanz:** Cron-Trigger startet Lauf zur richtigen Zeit (im Test mit
verkürztem Takt); Webhook mit falschem Token ⇒ 403; Payload landet im
Lauf-Kontext; Trigger lassen sich deaktivieren.

#### WP-5 · Konnektoren (rein/raus)
```bash
devteam task "ProzessOS WP-5: Konnektoren. Eingang: CSV-Import (Datei → Lauf je Zeile, Mapping-Definition) und IMAP-Postfach-Poller (E-Mail → Prozessstart, lazy import, Extra [mail]); Ausgang: HTTP-Call-Handler als registrierbarer Schritt-Handler (Retry, Timeout, Ergebnis ins Event). Alles deterministisch, Secrets nur via Env. Tests mit Stubs, Doku mit Beispielen." --pr
```
**Akzeptanz:** CSV mit 3 Zeilen erzeugt 3 Läufe mit gemapptem Kontext;
HTTP-Handler schreibt Statuscode ins Event und retryt bei 5xx; IMAP-Pfad
läuft ohne Extra nicht mit, bricht aber nichts.

### Phase C — Messbar & vertrauenswürdig

#### WP-6 · Metriken & Reporting
```bash
devteam task "ProzessOS WP-6: Metriken. Aus den RunEvents je Prozess berechnen: Durchlaufzeit (median/p90), Automatisierungsgrad, Eskalationsquote, Engpass-Schritte (längste Wartezeiten); API /api/metrics + UI-Dashboard (vanilla JS, einfache Balken ohne Chart-Lib); Export als CSV. Berechnung deterministisch im Code, Tests mit synthetischer Event-Historie." --pr
```
**Akzeptanz:** Dashboard zeigt je Prozess die vier Kennzahlen; CSV-Export
stimmt mit API überein; Berechnungen durch Tests fixiert.

#### WP-7 · Ollama-Advisor kalibrieren
```bash
devteam task "ProzessOS WP-7: Ollama-Advisor produktiv kalibrieren. Eval-Suite (eigenes Modul, wie sap-agent/eval): feste Szenarien je Schritt-Art mit erwarteter Proposal-Qualität; Konfidenz-Mapping je Modell (llama3.2, qwen2.5) als Konfigurationstabelle statt Magic Numbers; Messung Vorschlag-vs-Mensch-Übereinstimmung aus der Freigabe-Historie; README-Abschnitt 'Welchem Modell wie weit trauen'. Ohne laufendes Ollama müssen Tests via Stub grün sein." --pr
```
**Akzeptanz:** `python -m prozessos.eval.run` liefert Exit≠0 bei Regression;
Konfidenz-Mapping zentral konfigurierbar; Doku ehrlich über Grenzen.

#### WP-8 · E2E-Härtung
```bash
devteam task "ProzessOS WP-8: Härtung. E2E-Test über die HTTP-API (Prozess anlegen → Lauf → Freigabe → Audit-Verify → Metriken); Property-Tests für die Audit-Chain (Manipulation wird immer erkannt); Lasttest-Skript (100 parallele Läufe auf SQLite/WAL, dokumentierte Grenzen); Input-Validierung aller API-Endpunkte gegen kaputte Payloads. Findings fixen, Grenzen dokumentieren." --pr
```
**Akzeptanz:** E2E-Test Teil der Suite; kein 500 durch beliebige JSON-Payloads;
dokumentierte, gemessene Grenzwerte statt Behauptungen.

### Phase D — Betreibbar & sichtbar

#### WP-9 · Packaging & Deploy
```bash
devteam task "ProzessOS WP-9: Betrieb. Dockerfile (multi-stage, non-root, gepinnt) + docker-compose (Volume für SQLite, optional Ollama-Service); Backup-/Restore-Skript (SQLite online backup); Health-Endpoint erweitert (DB, Scheduler); Betriebs-Doku docs/BETRIEB.md (Installation, Update, Backup, Coolify-Deploy). Keine Secrets im Image." --pr
```
**Akzeptanz:** `docker compose up` liefert lauffähiges System mit persistenten
Daten; Backup/Restore verifiziert im Test; BETRIEB.md vollständig.

#### WP-10 · Demo & Doku-Politur
```bash
devteam task "ProzessOS WP-10: Sichtbarkeit. Geführte Demo (prozessos demo --guided: startet Serve, spielt einen Beispielprozess mit Freigabe durch, erklärt jeden Schritt im Terminal); Screenshots/GIF der UI für das README; README-Restrukturierung: Nutzenversprechen zuerst, Quickstart in 3 Zeilen, dann Tiefe. Ton: nüchtern, konkret, deutsch." --pr
```
**Akzeptanz:** Ein Neuling versteht in 2 Minuten, was ProzessOS ist, und hat
in 5 Minuten die Demo durchgespielt.

---

## 4 · Arbeitsweise

- **Ein WP = ein `devteam task`-Lauf = ein PR.** Reihenfolge einhalten —
  WP-2 baut auf WP-1, WP-6/7 auf realer Event-Historie.
- Empfohlen: `--produkt` (Analyst + Abnehmer) für WP-3, WP-7, WP-10;
  `--security` für WP-1, WP-2, WP-4, WP-9.
- Gates pro Lauf: `DEVTEAM_GATES="python -m pytest -q;ruff check ."`
- Bei Konflikt zwischen Task-Text und Invarianten gewinnen **immer** die
  Invarianten; im Zweifel Rückfrage statt Aufweichen.

## 5 · Definition of Done (Gesamtauftrag)

- Alle 10 WPs gemergt, Gates grün, Testanzahl deutlich gewachsen.
- Ein fremdes Unternehmen kann ProzessOS per Docker installieren, Nutzer
  anlegen, einen eigenen Prozess im Editor bauen, per Trigger starten,
  im Team freigeben und die Audit-Chain verifizieren.
- README + BETRIEB.md tragen das ohne mündliche Erklärung.
