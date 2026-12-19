"""Import one or more private historical power CSVs into the configured database.

Example: python scripts/import_power_data.py path/to/electricity.csv path/to/cooling.csv
No source CSV or database is committed to Git. Configure DATABASE_URL for cloud imports.
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.app.config import get_settings
from backend.app.database import SessionLocal, init_db
from backend.app.services.power_import import import_power_csv

if len(sys.argv) < 2:
    raise SystemExit('Usage: python scripts/import_power_data.py path/to/file.csv [other.csv ...]')
init_db()
for arg in sys.argv[1:]:
    path = Path(arg)
    if path.stat().st_size > get_settings().max_csv_upload_mb * 1024 * 1024:
        raise SystemExit(f'{path.name}: exceeds MAX_CSV_UPLOAD_MB')
    with SessionLocal() as db:
        result = import_power_csv(db, path.read_bytes(), path.name, time.perf_counter())
        print(result)
        if result['status'] != 'success':
            raise SystemExit(f'{path.name}: import was {result["status"]}; inspect errors above')
