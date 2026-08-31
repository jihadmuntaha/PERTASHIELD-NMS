import sys
from datetime import datetime, timezone
from database import init_db, SessionLocal
from models.monitoring import MonitoredService, IncidentLog
from schemas.monitoring import ServiceResponse, IncidentLogResponse
from migrate_db import run_migration


def main():
    # Reconfigure stdout for UTF-8 on Windows
    if hasattr(sys.stdout, 'reconfigure'):
        try:
            sys.stdout.reconfigure(encoding='utf-8')
        except Exception:
            pass

    print("=" * 65)
    print(" 🚀 PERTAMINA SHIELD NMS - DATABASE INITIALIZATION & VERIFICATION")
    print("=" * 65)

    print("[1] Membuat & memperbarui skema tabel-tabel database SQLAlchemy...")
    init_db()
    run_migration()
    print("✅ Tabel database 'monitored_services' & 'incident_logs' berhasil diinisialisasi & dimigrasi!")

    db = SessionLocal()
    try:
        # Pengecekan data awal
        existing_count = db.query(MonitoredService).count()
        print(f"📊 Jumlah target terdaftar saat ini: {existing_count}")

        if existing_count == 0:
            print("\n[2] Menambahkan sampel target layanan awal...")
            sample_services = [
                MonitoredService(
                    name="Pertamina Core Gateway API",
                    target_url="http://10.10.1.1:8000/health",
                    check_type="HTTP",
                    interval_seconds=30,
                    expected_status_code=200,
                    timeout_seconds=3.0,
                    is_active=True,
                    current_status="UP",
                    group_name="Core API",
                    is_maintenance=False,
                    max_retries=3,
                    consecutive_failures=0,
                    last_check_at=datetime.now(timezone.utc)
                ),
                MonitoredService(
                    name="Pertamina Kilang Balongan Server #1",
                    target_url="http://10.20.45.12:8080/metrics",
                    check_type="HTTP",
                    interval_seconds=60,
                    expected_status_code=200,
                    timeout_seconds=5.0,
                    is_active=True,
                    current_status="DOWN",
                    group_name="Refinery Systems",
                    is_maintenance=False,
                    max_retries=3,
                    consecutive_failures=3,
                    last_check_at=datetime.now(timezone.utc),
                    last_status_change_at=datetime.now(timezone.utc)
                )
            ]
            db.add_all(sample_services)
            db.commit()

            # Refresh for IDs
            for s in sample_services:
                db.refresh(s)

            # Insert sample incident log for the DOWN service
            sample_incident = IncidentLog(
                service_id=sample_services[1].id,
                status="PROBLEM",
                severity="HIGH",
                error_message="503 Service Unavailable (Connection Timeout)",
                response_time_ms=5002.5,
                notified_via_wa=True,
                is_acknowledged=False,
                created_at=datetime.now(timezone.utc)
            )
            db.add(sample_incident)
            db.commit()
            print("✅ Sampel data target & log insiden berhasil ditambahkan!")

        print("\n[3] Menguji validasi Pydantic schema dari data database...")
        services = db.query(MonitoredService).all()
        for svc in services:
            # Test schema serialization with compatibility for Pydantic v1 / v2
            try:
                pydantic_svc = ServiceResponse.model_validate(svc)
            except AttributeError:
                pydantic_svc = ServiceResponse.from_orm(svc)

            print(f" 🔹 Service ID: {pydantic_svc.id} | Nama: {pydantic_svc.name} | Group: {pydantic_svc.group_name} | Status: {pydantic_svc.current_status} | Retries: {pydantic_svc.consecutive_failures}/{pydantic_svc.max_retries}")

            incidents = db.query(IncidentLog).filter(IncidentLog.service_id == svc.id).all()
            for inc in incidents:
                try:
                    pydantic_inc = IncidentLogResponse.model_validate(inc)
                except AttributeError:
                    pydantic_inc = IncidentLogResponse.from_orm(inc)

                print(f"    └── 🚨 Incident Log #{pydantic_inc.id}: [{pydantic_inc.status}] Severity: {pydantic_inc.severity} | {pydantic_inc.error_message} (Ack: {pydantic_inc.is_acknowledged})")

        print("\n" + "=" * 65)
        print("🎉 INISIALISASI & PENGUJIAN DATABASE BERHASIL 100%!")
        print("=" * 65)

    except Exception as e:
        db.rollback()
        print(f"❌ TERJADI KESALAHAN: {e}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
