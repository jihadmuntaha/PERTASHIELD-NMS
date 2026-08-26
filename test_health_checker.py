import asyncio
import sys
from datetime import datetime, timezone
from database import init_db, SessionLocal
from models.monitoring import MonitoredService, IncidentLog
from services.health_checker import run_monitoring_cycle, check_single_service_health


async def run_unit_tests():
    # Set console output encoding to UTF-8 for Windows compatibility
    if hasattr(sys.stdout, 'reconfigure'):
        try:
            sys.stdout.reconfigure(encoding='utf-8')
        except Exception:
            pass

    print("=" * 68)
    print(" 🚀 PERTAMINA SHIELD NMS - HEALTH CHECKER & STATE ENGINE TEST")
    print("=" * 68)

    # 1. Initialize Database Tables
    print("[1] Inisialisasi Database...")
    init_db()
    db = SessionLocal()

    try:
        # Clear existing test data for clean test run
        db.query(IncidentLog).delete()
        db.query(MonitoredService).delete()
        db.commit()

        # Insert test services
        print("\n[2] Menyiapkan target layanan pengujian:")
        service_up = MonitoredService(
            name="Layanan Online (HTTPBin 200)",
            target_url="https://httpbin.org/status/200",
            check_type="HTTP",
            interval_seconds=10,
            expected_status_code=200,
            timeout_seconds=5.0,
            is_active=True,
            current_status="UNKNOWN"
        )
        service_down = MonitoredService(
            name="Layanan Bermasalah (Unreachable IP)",
            target_url="http://10.255.255.1:9999/health",
            check_type="HTTP",
            interval_seconds=10,
            expected_status_code=200,
            timeout_seconds=3.0,
            is_active=True,
            current_status="UNKNOWN"
        )
        db.add_all([service_up, service_down])
        db.commit()
        db.refresh(service_up)
        db.refresh(service_down)

        print(f" 🔹 Service #1 ID {service_up.id}: {service_up.name} ({service_up.target_url})")
        print(f" 🔹 Service #2 ID {service_down.id}: {service_down.name} ({service_down.target_url})")

        # -------------------------------------------------------------
        # TEST CYCLE 1: Inisialisasi & Deteksi Insiden (PROBLEM Alert)
        # -------------------------------------------------------------
        print("\n" + "-" * 68)
        print("🔄 [SIKLUS 1] Mengakses seluruh target aktif & deteksi insiden...")
        print("-" * 68)
        await run_monitoring_cycle()

        db.refresh(service_up)
        db.refresh(service_down)
        print(f" Status Service #1 setelah Siklus 1: {service_up.current_status}")
        print(f" Status Service #2 setelah Siklus 1: {service_down.current_status}")

        incidents_c1 = db.query(IncidentLog).all()
        print(f" 📑 Jumlah Incident Logs tercatat: {len(incidents_c1)}")
        for inc in incidents_c1:
            print(f"    └── 🚨 Incident Log #{inc.id} [Status: {inc.status}]: {inc.error_message}")

        assert service_up.current_status == "UP", "Service 1 harusnya status UP"
        assert service_down.current_status == "DOWN", "Service 2 harusnya status DOWN"

        # -------------------------------------------------------------
        # TEST CYCLE 2: Anti-Spam Check (Status tetap, TIDAK buat log baru)
        # -------------------------------------------------------------
        print("\n" + "-" * 68)
        print("🔄 [SIKLUS 2] Pengujian Anti-Spam (Status tidak berubah)...")
        print("-" * 68)
        await run_monitoring_cycle()

        incidents_c2 = db.query(IncidentLog).all()
        print(f" 📑 Jumlah Incident Logs setelah Siklus 2: {len(incidents_c2)}")
        assert len(incidents_c2) == len(incidents_c1), "Anti-spam gagal: Incident Log bertambah padahal status tidak berubah!"
        print(" ✅ Anti-Spam terverifikasi! Tidak ada duplicate alert/log yang dibuat.")

        # -------------------------------------------------------------
        # TEST CYCLE 3: Recovery Check (DOWN -> UP -> RECOVERY Alert)
        # -------------------------------------------------------------
        print("\n" + "-" * 68)
        print("🔄 [SIKLUS 3] Pengujian Pemulihan/Recovery (Perubahan status Service #2 ke UP)...")
        print("-" * 68)
        
        # Ubah URL service #2 ke endpoint yang online
        service_down.target_url = "https://httpbin.org/status/200"
        db.commit()

        await run_monitoring_cycle()

        db.refresh(service_down)
        print(f" Status Service #2 setelah Siklus 3: {service_down.current_status}")

        incidents_c3 = db.query(IncidentLog).filter(IncidentLog.service_id == service_down.id).all()
        print(f" 📑 Incident Logs Service #2: {len(incidents_c3)}")
        for inc in incidents_c3:
            print(f"    └── 🟢 Incident Log #{inc.id} [Status: {inc.status}]: Latency {inc.response_time_ms:.1f}ms")

        assert service_down.current_status == "UP", "Service 2 harusnya pulih ke status UP"
        assert len(incidents_c3) == 2, "Harus ada 2 log insiden untuk Service #2 (PROBLEM + RECOVERY)"

        print("\n" + "=" * 68)
        print("🎉 SELAMAT! Seluruh pengujian State Change & Anti-Spam BERHASIL 100%!")
        print("=" * 68)

    except Exception as e:
        db.rollback()
        print(f"\n❌ TEST ERROR: {e}")
        import traceback
        traceback.print_exc()
    finally:
        db.close()


if __name__ == "__main__":
    asyncio.run(run_unit_tests())
