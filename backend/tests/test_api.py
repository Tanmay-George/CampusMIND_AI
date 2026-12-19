"""Integration tests for CampusMind AI FastAPI backend."""

from __future__ import annotations

import os
from pathlib import Path

# Configure isolated SQLite test database BEFORE importing app
os.environ["DATABASE_URL"] = "sqlite:///./data/test_campusmind.db"
os.environ["SEED_ON_STARTUP"] = "true"
os.environ["SEED_DAYS"] = "10"
os.environ["LLM_DISABLED"] = "true"
os.environ["PUBLIC_DEMO_WRITE_ENABLED"] = "true"

import pytest
from fastapi.testclient import TestClient

from backend.app.main import app


@pytest.fixture(scope="module")
def client():
    test_db = Path("./data/test_campusmind.db")
    if test_db.exists():
        test_db.unlink()
    with TestClient(app) as c:
        yield c
    if test_db.exists():
        test_db.unlink()


def test_health_and_ops(client: TestClient):
    r = client.get("/healthz")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"

    rh = client.get("/api/health")
    assert rh.status_code == 200
    body = rh.json()
    assert body["checks"]["database"]["ok"] is True
    assert body["checks"]["ml_model"]["ok"] is True
    assert body["checks"]["llm_provider"]["active_mode"] == "deterministic_fallback"

    ro = client.get("/api/ops")
    assert ro.status_code == 200
    assert ro.json()["counts"]["buildings"] == 5

    rb = client.post("/api/ops/benchmark")
    assert rb.status_code == 200
    assert rb.json()["total_readings_scanned"] > 0
    assert rb.json()["indexed_query_ms"] >= 0


def test_buildings_and_overview(client: TestClient):
    rb = client.get("/api/buildings")
    assert rb.status_code == 200
    items = rb.json()["items"]
    assert len(items) == 5
    names = {b["name"] for b in items}
    assert "CS Block" in names and "Academic Block" in names

    detail = client.get("/api/buildings/2")
    assert detail.status_code == 200
    assert detail.json()["building"]["name"] == "CS Block"

    ov = client.get("/api/campus/overview")
    assert ov.status_code == 200
    assert ov.json()["air_quality"]["is_simulated"] is True
    assert ov.json()["water_flow"]["is_simulated"] is True

    sus = client.get("/api/campus/sustainability")
    assert sus.status_code == 200
    assert sus.json()["co2_avoided_kg"] >= 0


def test_csv_upload_validation_and_retry(client: TestClient):
    # 1. Missing columns -> 422 rejected
    bad_cols = b"foo,bar\n1,2\n"
    r_bad = client.post("/api/energy/upload", files={"file": ("bad_cols.csv", bad_cols, "text/csv")})
    assert r_bad.status_code == 422

    # 2. Malformed rows -> recorded cleanly as failed/partial without crashing
    malformed = (
        "building_id,timestamp,consumption_kwh,temperature_c\n"
        "2,2026-12-16T21:30:00Z,-45.2,22.8\n"
        "99,not-a-date,180.0,23.1\n"
    ).encode("utf-8")
    r_mal = client.post("/api/energy/upload", files={"file": ("malformed.csv", malformed, "text/csv")})
    assert r_mal.status_code == 200
    assert r_mal.json()["status"] == "failed"
    assert r_mal.json()["rows_rejected"] == 2

    # 3. Clean retry -> inserted cleanly!
    clean = (
        "building_id,timestamp,consumption_kwh,temperature_c,source\n"
        "2,2026-12-16T21:30:00Z,240.0,22.8,synthetic_demo_csv\n"
        "1,2026-12-16T21:00:00Z,74.2,22.8,synthetic_demo_csv\n"
    ).encode("utf-8")
    r_ok = client.post("/api/energy/upload", files={"file": ("clean_retry.csv", clean, "text/csv")})
    assert r_ok.status_code == 200
    assert r_ok.json()["status"] == "success"
    assert r_ok.json()["rows_inserted"] + r_ok.json()["rows_updated"] == 2


def test_full_operational_loop_anomaly_to_verified_ticket(client: TestClient):
    # 1. Simulate CS Block 240 kWh @ 21:30
    rs = client.post("/api/anomalies/simulate", json={"scenario": "cs_block_after_hours"})
    assert rs.status_code == 200
    anom = rs.json()
    assert anom["actual_kwh"] == 240.0
    assert anom["expected_kwh"] == 100.0
    assert anom["deviation_percentage"] == 140.0
    anom_id = anom["id"]

    # 2. Investigate with AI Agent (safe deterministic fallback)
    ri = client.post("/api/agents/investigate", json={"anomaly_id": anom_id, "force_fallback": True})
    assert ri.status_code == 200
    inv = ri.json()
    assert inv["engine_mode"] == "deterministic_fallback"
    assert len(inv["observed_facts"]) >= 4
    assert len(inv["possible_causes"]) >= 2
    assert len(inv["recommended_checks"]) >= 3
    assert "hypotheses" in inv["disclaimer"].lower()

    # 3. Create maintenance ticket
    rt = client.post(
        "/api/tickets",
        json={
            "building_id": 2,
            "anomaly_id": anom_id,
            "title": "Inspect CS Block after-hours HVAC & lab plug loads",
            "priority": "critical",
            "assigned_team": "Electrical & HVAC Ops",
        },
    )
    assert rt.status_code == 201
    ticket = rt.json()
    tid = ticket["id"]

    # 4. Duplicate ticket protection -> 409 Conflict
    r_dup = client.post(
        "/api/tickets",
        json={
            "building_id": 2,
            "anomaly_id": anom_id,
            "title": "Duplicate ticket attempt",
            "priority": "high",
        },
    )
    assert r_dup.status_code == 409

    # 5. Transition to resolved + verified
    rp = client.patch(
        f"/api/tickets/{tid}",
        json={"status": "verified", "resolution_notes": "Reset AHU setback schedule; verified return to baseline."},
    )
    assert rp.status_code == 200
    assert rp.json()["status"] == "verified"

    # 6. Fetch baseline verification chart payload
    rv = client.get(f"/api/tickets/{tid}/verification")
    assert rv.status_code == 200
    assert rv.json()["ticket_code"] == ticket["ticket_code"]


def test_predictions_and_metrics(client: TestClient):
    rp = client.post("/api/predictions/run", json={"building_id": 2, "horizon_hours": 24})
    assert rp.status_code == 200
    assert rp.json()["predictions_generated"] == 24

    rm = client.get("/api/predictions/metrics")
    assert rm.status_code == 200
    assert rm.json()["overall"]["r2"] > 0.9
    assert len(rm.json()["per_building"]) == 5


def test_public_read_private_writes_and_security_headers(client, monkeypatch):
    from backend.app.main import settings
    monkeypatch.setattr(settings, "public_demo_write_enabled", False)
    monkeypatch.setattr(settings, "app_admin_token", "A" * 40)
    public = client.get('/api/buildings')
    assert public.status_code == 200
    assert public.headers['cache-control'] == 'no-store'
    assert public.headers['x-content-type-options'] == 'nosniff'
    payload = {"scenario": "cs_block_after_hours"}
    assert client.post('/api/anomalies/simulate', json=payload).status_code == 401
    assert client.post('/api/anomalies/simulate', json=payload, headers={'Authorization': 'Bearer wrong'}).status_code == 401
    assert client.post('/api/anomalies/simulate', json=payload, headers={'Authorization': 'Bearer ' + 'A' * 40}).status_code == 200
    monkeypatch.setattr(settings, 'app_admin_token', '')
    assert client.post('/api/anomalies/simulate', json=payload).status_code == 503


def test_historical_power_import_and_idempotency(client):
    import json
    import zlib
    from backend.app.database import SessionLocal
    from backend.app.models import ImportedPowerReading, ImportedPowerSchema
    data = b'Date,feature,Cooling_kW\n2019-08-15 13:00:00,42,1448.525\n2019-08-15 14:00:00,43,1894.225\n'
    r = client.post('/api/energy/upload', files={'file': ('cooling.csv', data, 'text/csv')})
    assert r.status_code == 200, r.text
    assert r.json()['rows_inserted'] == 2 and r.json()['unit'] == 'kW'
    assert r.json()['site'] == 'CS Block'
    r2 = client.post('/api/energy/upload', files={'file': ('cooling.csv', data, 'text/csv')})
    assert r2.json()['rows_updated'] == 2 and r2.json()['rows_inserted'] == 0
    datasets = client.get('/api/energy/power-datasets').json()['items']
    assert next(x for x in datasets if x['metric'] == 'cooling')['count'] == 2
    readings = client.get('/api/energy/power-datasets/readings?metric=cooling').json()['items']
    assert len(readings) == 2 and readings[0]['timezone'] == 'unspecified'
    with SessionLocal() as db:
        row = db.query(ImportedPowerReading).order_by(ImportedPowerReading.observed_at).first()
        columns = db.get(ImportedPowerSchema, row.schema_id).columns
        assert dict(zip(columns, json.loads(zlib.decompress(row.original_row_zlib))))['feature'] == '42'
    original = client.get('/api/energy/power-datasets/readings?metric=cooling&include_original=true').json()['items']
    assert original[0]['original_columns']['feature'] == '43'
    bad = b'Date,Electricity_kW\n15-08-2019 13:00,nan\n15-08-2019 14:00,-2\n'
    invalid = client.post('/api/energy/upload', files={'file': ('bad.csv', bad, 'text/csv')})
    assert invalid.json()['rows_rejected'] == 2 and invalid.json()['status'] == 'failed'


def test_legacy_imports_are_assigned_to_cs_without_overwriting(client):
    from datetime import datetime
    from backend.app.database import SessionLocal
    from backend.app.models import ImportedPowerReading, ImportedPowerSchema
    from backend.app.services.power_import import assign_legacy_power_to_cs_block
    with SessionLocal() as db:
        schema = db.query(ImportedPowerSchema).first()
        # A non-conflicting legacy row migrates; a conflicting row is retained, not overwritten.
        for site, value, hour in [('Imported Building (unassigned)', 5, 0),
                                  ('Imported Building (unassigned)', 6, 1), ('CS Block', 9, 1)]:
            db.add(ImportedPowerReading(site=site, metric='electricity', observed_at=datetime(2001,1,1,hour),
                    value_kw=value, source_filename='assignment-test.csv', schema_id=schema.id, original_row_zlib=b'x'))
        db.commit()
        assert assign_legacy_power_to_cs_block(db) == 1
        db.commit()
        rows = db.query(ImportedPowerReading).filter_by(source_filename='assignment-test.csv').all()
        assert len(rows) == 3
        assert {(r.site, r.value_kw) for r in rows} == {('CS Block', 5), ('CS Block', 9), ('Imported Building (unassigned)', 6)}
