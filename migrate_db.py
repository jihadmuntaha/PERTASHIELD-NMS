import sys
import logging
from sqlalchemy import inspect, text
from database import engine, Base
import models.monitoring  # Register models

logging.basicConfig(level=logging.INFO, format="[%(asctime)s] [%(levelname)s] %(message)s")
logger = logging.getLogger("DB_Migration")


def run_migration():
    """
    Menambahkan kolom-kolom baru enterprise Zabbix dan MOR IV ke tabel database yang sudah ada tanpa merusak data lama.
    Sifatnya idempotent (aman dijalankan berulang kali).
    """
    # Reconfigure stdout for UTF-8 on Windows
    if hasattr(sys.stdout, 'reconfigure'):
        try:
            sys.stdout.reconfigure(encoding='utf-8')
        except Exception:
            pass

    print("=" * 65)
    print(" 🛠️ PERTAMINA SHIELD NMS - ENTERPRISE DB SCHEMA MIGRATION HIERARCHY")
    print("=" * 65)

    # Pastikan tabel dasar terbuat jika database masih baru
    Base.metadata.create_all(bind=engine)

    inspector = inspect(engine)
    is_sqlite = engine.dialect.name == "sqlite"

    # Definisi kolom baru untuk `monitored_services`
    services_new_columns = {
        "region": {
            "type_sql": "VARCHAR(255) DEFAULT 'MOR IV (Jateng & DIY)' NOT NULL",
            "sqlite_type": "VARCHAR(255) NOT NULL DEFAULT 'MOR IV (Jateng & DIY)'"
        },
        "area": {
            "type_sql": "VARCHAR(255) DEFAULT 'Semarang' NOT NULL",
            "sqlite_type": "VARCHAR(255) NOT NULL DEFAULT 'Semarang'"
        },
        "group_name": {
            "type_sql": "VARCHAR(255) DEFAULT 'General' NOT NULL",
            "sqlite_type": "VARCHAR(255) NOT NULL DEFAULT 'General'"
        },
        "is_maintenance": {
            "type_sql": "BOOLEAN DEFAULT FALSE NOT NULL",
            "sqlite_type": "BOOLEAN NOT NULL DEFAULT 0"
        },
        "maintenance_until": {
            "type_sql": "TIMESTAMP WITH TIME ZONE",
            "sqlite_type": "DATETIME"
        },
        "consecutive_failures": {
            "type_sql": "INTEGER DEFAULT 0 NOT NULL",
            "sqlite_type": "INTEGER NOT NULL DEFAULT 0"
        },
        "max_retries": {
            "type_sql": "INTEGER DEFAULT 3 NOT NULL",
            "sqlite_type": "INTEGER NOT NULL DEFAULT 3"
        },
        "created_at": {
            "type_sql": "TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP NOT NULL",
            "sqlite_type": "DATETIME"
        }
    }

    # Definisi kolom baru untuk `incident_logs`
    incidents_new_columns = {
        "status_code": {
            "type_sql": "INTEGER",
            "sqlite_type": "INTEGER"
        },
        "severity": {
            "type_sql": "VARCHAR(20) DEFAULT 'HIGH' NOT NULL",
            "sqlite_type": "VARCHAR(20) NOT NULL DEFAULT 'HIGH'"
        },
        "is_acknowledged": {
            "type_sql": "BOOLEAN DEFAULT FALSE NOT NULL",
            "sqlite_type": "BOOLEAN NOT NULL DEFAULT 0"
        },
        "acknowledged_by": {
            "type_sql": "VARCHAR(255)",
            "sqlite_type": "VARCHAR(255)"
        },
        "acknowledged_at": {
            "type_sql": "TIMESTAMP WITH TIME ZONE",
            "sqlite_type": "DATETIME"
        },
        "ack_message": {
            "type_sql": "TEXT",
            "sqlite_type": "TEXT"
        }
    }

    with engine.begin() as conn:
        # 1. Migrasi Tabel `monitored_services`
        print("\n🔍 Memeriksa skema tabel 'monitored_services'...")
        existing_services_cols = [c["name"] for c in inspector.get_columns("monitored_services")]

        added_services_count = 0
        for col_name, col_info in services_new_columns.items():
            if col_name not in existing_services_cols:
                col_def = col_info["sqlite_type"] if is_sqlite else col_info["type_sql"]
                alter_stmt = text(f"ALTER TABLE monitored_services ADD COLUMN {col_name} {col_def}")
                conn.execute(alter_stmt)
                print(f"  ➕ Kolom '{col_name}' berhasil ditambahkan ke 'monitored_services'.")
                added_services_count += 1
            else:
                print(f"  ✓ Kolom '{col_name}' sudah ada di 'monitored_services'.")

        if added_services_count == 0:
            print("  ✅ Tabel 'monitored_services' sudah mutakhir.")

        # 2. Migrasi Tabel `incident_logs`
        print("\n🔍 Memeriksa skema tabel 'incident_logs'...")
        existing_incidents_cols = [c["name"] for c in inspector.get_columns("incident_logs")]

        added_incidents_count = 0
        for col_name, col_info in incidents_new_columns.items():
            if col_name not in existing_incidents_cols:
                col_def = col_info["sqlite_type"] if is_sqlite else col_info["type_sql"]
                alter_stmt = text(f"ALTER TABLE incident_logs ADD COLUMN {col_name} {col_def}")
                conn.execute(alter_stmt)
                print(f"  ➕ Kolom '{col_name}' berhasil ditambahkan ke 'incident_logs'.")
                added_incidents_count += 1
            else:
                print(f"  ✓ Kolom '{col_name}' sudah ada di 'incident_logs'.")

        if added_incidents_count == 0:
            print("  ✅ Tabel 'incident_logs' sudah mutakhir.")

    print("\n" + "=" * 65)
    print(" 🎉 MIGRASI SKEMA DATABASE ENTERPRISE BERHASIL 100%!")
    print("=" * 65)


if __name__ == "__main__":
    run_migration()
