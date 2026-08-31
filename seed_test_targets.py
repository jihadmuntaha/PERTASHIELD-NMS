import sys
import asyncio
from datetime import datetime, timezone
from database import SessionLocal, init_db
from models.monitoring import MonitoredService, IncidentLog
from migrate_db import run_migration
from services.health_checker import run_monitoring_cycle


def seed_data():
    if hasattr(sys.stdout, 'reconfigure'):
        try:
            sys.stdout.reconfigure(encoding='utf-8')
        except Exception:
            pass

    print("=" * 65)
    print(" 🚀 INSIALISASI TARGET UJI COBA (ONLINE & OFFLINE TARGETS)")
    print("=" * 65)

    # Make sure DB schema is up to date
    init_db()
    run_migration()

    db = SessionLocal()
    try:
        # Bersihkan target lama jika ada atau update
        db.query(MonitoredService).delete()
        db.query(IncidentLog).delete()
        db.commit()

        test_targets = [
            MonitoredService(
                name="Pertamina Core API Gateway (ONLINE)",
                target_url="https://httpbin.org/status/200",
                check_type="HTTP",
                group_name="Core API",
                interval_seconds=15,
                expected_status_code=200,
                timeout_seconds=5.0,
                is_active=True,
                current_status="UNKNOWN",
                max_retries=3,
                consecutive_failures=0
            ),
            MonitoredService(
                name="Pertamina Regional JBT Web (ONLINE)",
                target_url="https://1.1.1.1",
                check_type="HTTP",
                group_name="Web Services",
                interval_seconds=15,
                expected_status_code=200,
                timeout_seconds=5.0,
                is_active=True,
                current_status="UNKNOWN",
                max_retries=3,
                consecutive_failures=0
            ),
            MonitoredService(
                name="Pertamina SPBU Balongan Gateway (OFFLINE)",
                target_url="http://10.255.255.1:9999/health",
                check_type="HTTP",
                group_name="SPBU Services",
                interval_seconds=15,
                expected_status_code=200,
                timeout_seconds=3.0,
                is_active=True,
                current_status="UNKNOWN",
                max_retries=3,
                consecutive_failures=0
            ),
            MonitoredService(
                name="Pertamina Kilang Dumai Server #3 (OFFLINE)",
                target_url="http://192.168.254.254:8888/metrics",
                check_type="HTTP",
                group_name="Refinery Systems",
                interval_seconds=15,
                expected_status_code=200,
                timeout_seconds=3.0,
                is_active=True,
                current_status="UNKNOWN",
                max_retries=3,
                consecutive_failures=0
            )
        ]

        db.add_all(test_targets)
        db.commit()

        print(f"✅ Berhasil mendaftarkan {len(test_targets)} target layanan uji coba (2 Online & 2 Offline).")

    except Exception as e:
        db.rollback()
        print(f"❌ Error seeding targets: {e}")
    finally:
        db.close()

    print("\n⚡ Memulai 1 siklus pengecekan health check secara langsung...")
    asyncio.run(run_monitoring_cycle())

    db = SessionLocal()
    try:
        services = db.query(MonitoredService).all()
        print("\n📊 HASIL STATUS PEMANTAUAN TERKINI:")
        for s in services:
            status_icon = "🟢" if s.current_status == "UP" else ("🔴" if s.current_status == "DOWN" else "⚪")
            print(f" {status_icon} ID: {s.id} | [{s.group_name}] {s.name}")
            print(f"    Target: {s.target_url} | Status: {s.current_status} | Retries: {s.consecutive_failures}/{s.max_retries}")

        incidents = db.query(IncidentLog).all()
        print(f"\n🚨 TOTAL LOG INSIDEN DITERBITKAN: {len(incidents)}")
        for inc in incidents:
            print(f" ⚠️ Log #{inc.id} | Service #{inc.service_id} [{inc.status}] Severity: {inc.severity} | Error: {inc.error_message}")

    finally:
        db.close()

    print("\n" + "=" * 65)
    print(" 🎉 SEEDING & PENGECEKAN KESEHATAN TARGET UJI COBA SELESAI!")
    print("=" * 65)


if __name__ == "__main__":
    seed_data()
