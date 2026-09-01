import asyncio
import sys
from database import SessionLocal, init_db
from models.monitoring import MonitoredService, IncidentLog
from services.health_checker import run_monitoring_cycle


def run_simulation():
    if hasattr(sys.stdout, 'reconfigure'):
        try:
            sys.stdout.reconfigure(encoding='utf-8')
        except Exception:
            pass

    print("=" * 70)
    print(" 🚀 SIMULASI STATUS TARGET PROMETHEUS SERVER (http://localhost:9090)")
    print("=" * 70)

    init_db()
    db = SessionLocal()

    try:
        # Cari atau buat target Prometheus Server localhost:9090
        prometheus_svc = db.query(MonitoredService).filter(MonitoredService.name.like("%Prometheus%")).first()
        if not prometheus_svc:
            prometheus_svc = MonitoredService(
                name="Prometheus Server Engine MOR IV",
                target_url="http://localhost:9090/-/healthy",
                check_type="HTTP",
                interval_seconds=15,
                expected_status_code=200,
                timeout_seconds=3.0,
                is_active=True,
                current_status="UNKNOWN",
                region="MOR IV (Jateng & DIY)",
                area="Semarang",
                group_name="Prometheus Engine",
                max_retries=1,
                consecutive_failures=0
            )
            db.add(prometheus_svc)
        else:
            prometheus_svc.target_url = "http://localhost:9090/-/healthy"
            prometheus_svc.expected_status_code = 200
            prometheus_svc.is_active = True

        db.commit()
        db.refresh(prometheus_svc)

        svc_id = prometheus_svc.id
        print(f"\n[LANGKAH 1] Target Prometheus Server terkonfigurasi (ID: {svc_id})")
        print(f" 📍 Name       : {prometheus_svc.name}")
        print(f" 🌐 Target URL : {prometheus_svc.target_url}")
        print(f" 🏢 Area/Group : {prometheus_svc.area} / {prometheus_svc.group_name}")

    finally:
        db.close()

    # Eksekusi siklus pemantauan
    print("\n⚡ Memulai Pengecekan Health Check ke http://localhost:9090/-/healthy...")
    asyncio.run(run_monitoring_cycle())

    db = SessionLocal()
    try:
        svc = db.query(MonitoredService).filter(MonitoredService.id == svc_id).first()
        status_icon = "🟢" if svc.current_status == "UP" else "🔴"
        print(f"\n📊 HASIL STATUS TERKINI PROMETHEUS SERVER:")
        print(f" {status_icon} ID: {svc.id} | [{svc.group_name}] {svc.name}")
        print(f"    Target: {svc.target_url} | Status: {svc.current_status}")

        if svc.current_status == "DOWN":
            print(" ⚠️ Keterangan: Prometheus Server di localhost:9090 saat ini sedang MATI / OFFLINE (Port 9090 tidak merespons).")
        else:
            print(" 🟢 Keterangan: Prometheus Server di localhost:9090 saat ini AKTIF / ONLINE.")

    finally:
        db.close()

    print("\n" + "=" * 70)


if __name__ == "__main__":
    run_simulation()
