"""Import power datasets without inventing a building, timezone or kWh values."""
from __future__ import annotations

import csv
import io
import hashlib
import json
import math
import time
import zlib
from datetime import datetime
from pathlib import PurePath

from fastapi import HTTPException
from sqlalchemy import exists, select, update
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.orm import Session

from ..models import ImportedPowerReading, ImportedPowerSchema, IngestionRun

# User-selected demonstration assignment; source files do not identify a building.
SITE = "CS Block"
LEGACY_SITE = "Imported Building (unassigned)"


def assign_legacy_power_to_cs_block(db: Session) -> int:
    """Assign old unassigned entries without overwriting a conflicting CS Block record."""
    table = ImportedPowerReading.__table__
    target = table.alias("existing_cs_block")
    conflict = exists(select(1).select_from(target).where(
        target.c.site == SITE,
        target.c.metric == table.c.metric,
        target.c.observed_at == table.c.observed_at,
    ))
    result = db.execute(update(table).where(table.c.site == LEGACY_SITE, ~conflict).values(site=SITE))
    return result.rowcount or 0


def import_power_csv(db: Session, raw: bytes, filename: str, t0: float):
    assign_legacy_power_to_cs_block(db)
    try:
        reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline=""))
        fields = reader.fieldnames or []
    except UnicodeDecodeError:
        raise HTTPException(400, "CSV must use UTF-8 encoding.")
    if len(fields) != len(set(fields)):
        raise HTTPException(422, "Duplicate CSV column names are not supported.")
    targets = [x for x in ("Electricity_kW", "Cooling_kW") if x in fields]
    if "Date" not in fields or len(targets) != 1:
        raise HTTPException(422, "Power CSV must include Date and exactly one target column: Electricity_kW or Cooling_kW.")
    metric = "electricity" if targets[0] == "Electricity_kW" else "cooling"
    signature = hashlib.sha256(json.dumps(fields, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
    schema = db.query(ImportedPowerSchema).filter_by(signature=signature).first()
    if schema is None:
        schema = ImportedPowerSchema(signature=signature, columns=fields)
        db.add(schema)
        db.flush()
    schema_id = schema.id
    # Basename only: avoid exposing local paths supplied by clients.
    filename = PurePath(filename.replace("\\", "/")).name[:160] or "upload.csv"
    inserted = updated = rejected = received = 0
    errors = []
    pending = []
    seen = set()
    dialect = db.bind.dialect.name
    if dialect not in ("sqlite", "postgresql"):
        raise HTTPException(500, "Unsupported database for power import.")

    def flush():
        nonlocal inserted, updated, pending
        if not pending:
            return
        stamps = [x["observed_at"] for x in pending]
        known = set(db.execute(select(ImportedPowerReading.observed_at).where(
            ImportedPowerReading.site == SITE, ImportedPowerReading.metric == metric,
            ImportedPowerReading.observed_at.in_(stamps))).scalars())
        updated += sum(x["observed_at"] in known for x in pending)
        inserted += sum(x["observed_at"] not in known for x in pending)
        stmt = (sqlite_insert if dialect == "sqlite" else postgres_insert)(ImportedPowerReading).values(pending)
        stmt = stmt.on_conflict_do_update(index_elements=["site", "metric", "observed_at"], set_={
            "value_kw": stmt.excluded.value_kw,
            "source_filename": stmt.excluded.source_filename,
            "original_row_zlib": stmt.excluded.original_row_zlib,
            "schema_id": stmt.excluded.schema_id,
        })
        db.execute(stmt)
        pending = []

    try:
        for row_number, row in enumerate(reader, 2):
            received += 1
            try:
                if None in row:
                    raise ValueError("Too many fields in row")
                original_date = (row.get("Date") or "").strip()
                ts = None
                for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%d-%m-%Y %H:%M:%S", "%d-%m-%Y %H:%M", "%Y-%m-%dT%H:%M:%S"):
                    try:
                        ts = datetime.strptime(original_date, fmt)
                        break
                    except ValueError:
                        continue
                if ts is None:
                    raise ValueError("Unsupported Date; use YYYY-MM-DD HH:MM:SS or DD-MM-YYYY HH:MM")
                value = float(row.get(targets[0]) or "")
                if not math.isfinite(value) or value < 0:
                    raise ValueError("Power value must be finite and non-negative")
                if ts in seen:
                    raise ValueError("Duplicate timestamp within file")
                seen.add(ts)
                packed = zlib.compress(json.dumps([row.get(k) for k in fields], ensure_ascii=False, separators=(",", ":")).encode("utf-8"), level=3)
                pending.append(dict(site=SITE, metric=metric, observed_at=ts, value_kw=value,
                                    source_filename=filename, schema_id=schema_id, original_row_zlib=packed))
                if len(pending) >= 400:
                    flush()
            except (ValueError, TypeError, OverflowError) as exc:
                rejected += 1
                if len(errors) < 10:
                    errors.append({"row": row_number, "error": str(exc)})
        flush()
        status = "failed" if inserted + updated == 0 else ("partial" if rejected else "success")
        duration = round((time.perf_counter() - t0) * 1000, 2)
        run = IngestionRun(filename=filename, status=status, rows_received=received, rows_inserted=inserted,
                           rows_updated=updated, rows_rejected=rejected, error_samples=errors, duration_ms=duration)
        db.add(run)
        db.commit()
        db.refresh(run)
    except Exception:
        db.rollback()
        raise
    return {"ingestion_run_id": run.id, "filename": filename, "status": status, "rows_received": received,
            "rows_inserted": inserted, "rows_updated": updated, "rows_rejected": rejected,
            "error_samples": errors, "duration_ms": duration, "dataset_type": f"{metric}_kw",
            "site": SITE, "timezone": "unspecified", "unit": "kW"}
