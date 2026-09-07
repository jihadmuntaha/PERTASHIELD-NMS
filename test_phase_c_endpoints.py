import unittest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from database import Base, get_db
from main import app
from models.monitoring import MonitoredService, IncidentLog

SQLALCHEMY_DATABASE_URL = "sqlite:///:memory:"
engine = create_engine(
    SQLALCHEMY_DATABASE_URL,
    connect_args={"check_same_thread": False},
    poolclass=StaticPool
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def override_get_db():
    try:
        db = TestingSessionLocal()
        yield db
    finally:
        db.close()


class TestPhaseCEndpoints(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        Base.metadata.create_all(bind=engine)
        app.dependency_overrides[get_db] = override_get_db
        cls.client = TestClient(app)

    @classmethod
    def tearDownClass(cls):
        app.dependency_overrides.clear()

    def setUp(self):
        Base.metadata.drop_all(bind=engine)
        Base.metadata.create_all(bind=engine)

    def test_multi_filter_services(self):
        """Uji endpoint GET /api/v1/services dengan multi-filter region, area, status, & is_active."""
        db = TestingSessionLocal()
        s1 = MonitoredService(
            name="SPBU Semarang 1",
            target_url="http://10.0.0.1/health",
            region="MOR IV (Jateng & DIY)",
            area="Semarang",
            group_name="SPBU Services",
            current_status="UP",
            is_active=True
        )
        s2 = MonitoredService(
            name="Fuel Terminal Solo",
            target_url="http://10.0.0.2/health",
            region="MOR IV (Jateng & DIY)",
            area="Solo",
            group_name="Fuel Terminal",
            current_status="DOWN",
            is_active=True
        )
        db.add_all([s1, s2])
        db.commit()
        db.close()

        # Test filter area Semarang
        res = self.client.get("/api/v1/services", params={"area": "Semarang"})
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(len(data), 1)
        self.assertEqual(data[0]["name"], "SPBU Semarang 1")

        # Test filter status DOWN
        res = self.client.get("/api/v1/services", params={"status": "DOWN"})
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(len(data), 1)
        self.assertEqual(data[0]["name"], "Fuel Terminal Solo")

    def test_region_summary(self):
        """Uji endpoint GET /api/v1/regions/summary untuk ringkasan agregasi MOR IV."""
        db = TestingSessionLocal()
        s1 = MonitoredService(
            name="SPBU Semarang 1",
            target_url="http://10.0.0.1/health",
            region="MOR IV (Jateng & DIY)",
            area="Semarang",
            current_status="UP"
        )
        s2 = MonitoredService(
            name="SPBU Semarang 2",
            target_url="http://10.0.0.2/health",
            region="MOR IV (Jateng & DIY)",
            area="Semarang",
            current_status="DOWN"
        )
        db.add_all([s1, s2])
        db.commit()
        db.close()

        res = self.client.get("/api/v1/regions/summary", params={"region": "MOR IV (Jateng & DIY)"})
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["region"], "MOR IV (Jateng & DIY)")
        
        semarang_summary = next((a for a in data["areas"] if a["area"] == "Semarang"), None)
        self.assertIsNotNone(semarang_summary)
        self.assertEqual(semarang_summary["total_services"], 2)
        self.assertEqual(semarang_summary["services_up"], 1)
        self.assertEqual(semarang_summary["services_down"], 1)
        self.assertEqual(semarang_summary["health_percentage"], 50.0)

    def test_maintenance_mode(self):
        """Uji endpoint POST /api/v1/services/{id}/maintenance."""
        db = TestingSessionLocal()
        s1 = MonitoredService(name="Core Server", target_url="http://10.0.0.1/health")
        db.add(s1)
        db.commit()
        s_id = s1.id
        db.close()

        # Toggle ON dengan durasi 60 menit
        res = self.client.post(
            f"/api/v1/services/{s_id}/maintenance",
            json={"is_maintenance": True, "duration_minutes": 60}
        )
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertTrue(data["is_maintenance"])
        self.assertIsNotNone(data["maintenance_until"])

        # Toggle OFF
        res = self.client.post(
            f"/api/v1/services/{s_id}/maintenance",
            json={"is_maintenance": False}
        )
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertFalse(data["is_maintenance"])
        self.assertIsNone(data["maintenance_until"])

    def test_incident_acknowledgment(self):
        """Uji endpoint POST /api/v1/incidents/{id}/ack."""
        db = TestingSessionLocal()
        s1 = MonitoredService(name="Server DB", target_url="http://10.0.0.1/health")
        db.add(s1)
        db.commit()
        
        inc = IncidentLog(
            service_id=s1.id,
            status="PROBLEM",
            error_message="Connection Timed Out",
            severity="HIGH"
        )
        db.add(inc)
        db.commit()
        inc_id = inc.id
        db.close()

        # ACK insiden
        res = self.client.post(
            f"/api/v1/incidents/{inc_id}/ack",
            json={
                "acknowledged_by": "Engineer Budi",
                "ack_message": "Investigasi link FO di site Rewulu"
            }
        )
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertTrue(data["is_acknowledged"])
        self.assertEqual(data["acknowledged_by"], "Engineer Budi")
        self.assertEqual(data["ack_message"], "Investigasi link FO di site Rewulu")
        self.assertIsNotNone(data["acknowledged_at"])

    def test_export_incidents_csv(self):
        """Uji endpoint GET /api/v1/incidents/export untuk ekspor laporan insiden ke CSV/Excel."""
        db = TestingSessionLocal()
        s1 = MonitoredService(
            name="Rewulu Fuel Terminal API",
            target_url="http://10.20.1.1/health",
            region="MOR IV (Jateng & DIY)",
            area="Yogyakarta",
            group_name="Fuel Terminal"
        )
        db.add(s1)
        db.commit()

        inc1 = IncidentLog(
            service_id=s1.id,
            status="PROBLEM",
            error_message="HTTP 500 Internal Server Error",
            severity="DISASTER",
            response_time_ms=543.2,
            is_acknowledged=True,
            acknowledged_by="PIC Rewulu",
            ack_message="Restarting service container"
        )
        inc2 = IncidentLog(
            service_id=s1.id,
            status="PROBLEM",
            error_message="Connection Refused",
            severity="HIGH",
            is_acknowledged=False
        )
        db.add_all([inc1, inc2])
        db.commit()
        db.close()

        # 1. Test ekspor tanpa filter
        res = self.client.get("/api/v1/incidents/export")
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.headers["content-type"].startswith("text/csv"))
        self.assertIn('attachment; filename="Pertamina_Shield_Incidents_MOR_IV_', res.headers["content-disposition"])

        content = res.text
        # Pastikan UTF-8 BOM ada
        self.assertTrue(content.startswith('\ufeff'))
        # Pastikan header CSV lengkap
        self.assertIn("Waktu Kejadian,Target / Layanan,Area MOR IV,Group,Severity Level,Status Code / Detail Error,Response Time (ms),Status ACK,Ditangani Oleh (PIC),Catatan Penanganan,Waktu ACK", content)
        self.assertIn("Rewulu Fuel Terminal API", content)
        self.assertIn("Yogyakarta", content)
        self.assertIn("DISASTER", content)
        self.assertIn("Restarting service container", content)
        self.assertIn("PIC Rewulu", content)

        # 2. Test ekspor dengan filter unacknowledged_only=true
        res_unack = self.client.get("/api/v1/incidents/export", params={"unacknowledged_only": "true"})
        self.assertEqual(res_unack.status_code, 200)
        content_unack = res_unack.text
        self.assertIn("Connection Refused", content_unack)
        self.assertNotIn("Restarting service container", content_unack)

        # 3. Test ekspor dengan filter area Yogyakarta
        res_area = self.client.get("/api/v1/incidents/export", params={"area": "Yogyakarta"})
        self.assertEqual(res_area.status_code, 200)
        self.assertIn("Yogyakarta", res_area.text)


if __name__ == "__main__":
    unittest.main()

