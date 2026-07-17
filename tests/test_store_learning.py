"""SQLite-Persistenz + Autonomie-Kalibrierung."""

from __future__ import annotations

from pathlib import Path

import pytest

from prozessos import Engine, RunStatus, SqliteStore, calibrate, load_template, verify_chain


def _waiting_run(engine: Engine):  # type: ignore[no-untyped-def]
    run = engine.start(
        load_template("finance-invoice-mini"), {"betrag": 100.0, "lieferant": "ACME"}
    )
    engine.register("pruefen", lambda s, c: {"_next": "freigeben"})
    return engine.advance(run)


def test_save_load_resume_roundtrip(tmp_path: Path) -> None:
    store = SqliteStore(tmp_path / "test.db")
    engine = Engine()
    run = _waiting_run(engine)
    model = load_template("finance-invoice-mini")
    store.save(run, model)

    loaded, loaded_model = store.load(run.id)
    assert loaded.status == RunStatus.WAITING_APPROVAL
    assert loaded.pending is not None and loaded.pending.step_id == "freigeben"
    assert len(loaded.events) == len(run.events)
    assert verify_chain(loaded.events)

    # Frische Engine kann den geladenen Lauf fortsetzen
    engine2 = Engine()
    engine2.resume(loaded, loaded_model)
    engine2.approve(loaded, approved=True)
    assert loaded.status == RunStatus.COMPLETED
    store.save(loaded, loaded_model)
    again, _ = store.load(run.id)
    assert again.status == RunStatus.COMPLETED and verify_chain(again.events)


def test_events_werden_nur_angehaengt(tmp_path: Path) -> None:
    store = SqliteStore(tmp_path / "test.db")
    engine = Engine()
    run = _waiting_run(engine)
    model = load_template("finance-invoice-mini")
    store.save(run, model)
    store.save(run, model)  # doppeltes Speichern darf nichts duplizieren
    loaded, _ = store.load(run.id)
    assert len(loaded.events) == len(run.events)


def test_load_unbekannt_wirft(tmp_path: Path) -> None:
    store = SqliteStore(tmp_path / "test.db")
    with pytest.raises(KeyError):
        store.load("gibtsnicht")


def test_kalibrierung_schlaegt_hoehere_stufe_vor() -> None:
    model = load_template("finance-invoice-mini")
    runs = []
    for _ in range(6):  # 6 × Freigabe am ADVISOR-Schritt 'klaeren'
        engine = Engine()
        engine.register(
            "pruefen", lambda s, c: {"_next": "klaeren" if not c.get("geklaert") else "freigeben"}
        )
        run = engine.start(model, {"betrag": 1.0, "lieferant": "ACME"})
        engine.advance(run)
        assert run.pending is not None and run.pending.step_id == "klaeren"
        run.context["geklaert"] = True
        engine.approve(run, approved=True)  # klaeren freigegeben → weiter bis 'freigeben'
        runs.append((run, model))

    suggestions = calibrate(runs)
    klaeren = [s for s in suggestions if s.step_id == "klaeren"]
    assert klaeren and int(klaeren[0].suggested_autonomy) == int(klaeren[0].current_autonomy) + 1
    # APPROVAL-Schritt 'freigeben' darf NIE zur Automatisierung vorgeschlagen werden
    assert not any(s.step_id == "freigeben" for s in suggestions)


def test_kalibrierung_braucht_stichprobe() -> None:
    model = load_template("finance-invoice-mini")
    engine = Engine()
    engine.register("pruefen", lambda s, c: {"_next": "freigeben"})
    run = engine.start(model, {"betrag": 1.0, "lieferant": "ACME"})
    engine.advance(run)
    engine.approve(run, approved=True)
    assert calibrate([(run, model)]) == []  # n=1 < MIN_SAMPLES
