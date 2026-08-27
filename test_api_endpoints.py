import sys
import unittest
from fastapi.testclient import TestClient

from database import init_db, SessionLocal
from models.monitoring import MonitoredService, IncidentLog
from main import app


class TestMonitoringAPI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Configure stdout encoding for Windows compatibility
        if hasattr(sys.stdout, 'reconfigure'):
            try:
                sys.stdout.reconfigure(encoding='utf-8')
            except Exception:
                pass
        init_db()
        cls.client = TestClient(app)

    def setUp(self):
        db = SessionLocal()
        db.query(IncidentLog).delete()
        db.query(MonitoredService).delete()
        db.commit()
        db.close()

    def test_full_crud_and_stats_flow(self):
        print("\n" + "=" * 65)
        print(" 🧪 TESTING REST API ENDPOINTS (routers/monitoring.py)")
        print("=" * 65)

        # 1. Test POST /api/v1/services (Create Service)
        print("\n[1] Testing POST /api/v1/services...")
        payload = {
            "name": "Pertamina Core API Gateway",
            "target_url": "https://httpbin.org/status/200",
            "check_type": "HTTP",
            "interval_seconds": 30,
            "expected_status_code": 200,
            "timeout_seconds": 3.0,
            "is_active": True
        }
        res = self.client.post("/api/v1/services", json=payload)
        self.assertEqual(res.status_code, 201)
        created_data = res.json()
        service_id = created_data["id"]
        print(f" ✅ Service created successfully with ID: {service_id}")
        self.assertEqual(created_data["name"], payload["name"])
        self.assertEqual(created_data["current_status"], "UNKNOWN")

        # 2. Test GET /api/v1/services (List Services)
        print("\n[2] Testing GET /api/v1/services...")
        res = self.client.get("/api/v1/services")
        self.assertEqual(res.status_code, 200)
        services = res.json()
        self.assertEqual(len(services), 1)
        print(f" ✅ Retrieved {len(services)} service(s) from database.")

        # 3. Test GET /api/v1/services/{id}
        print(f"\n[3] Testing GET /api/v1/services/{service_id}...")
        res = self.client.get(f"/api/v1/services/{service_id}")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["id"], service_id)
        print(f" ✅ Retrieved single service details for ID {service_id}.")

        # 4. Test PUT /api/v1/services/{id} (Update Service)
        print(f"\n[4] Testing PUT /api/v1/services/{service_id}...")
        update_payload = {
            "name": "Pertamina Core API Gateway (Updated)",
            "interval_seconds": 15
        }
        res = self.client.put(f"/api/v1/services/{service_id}", json=update_payload)
        self.assertEqual(res.status_code, 200)
        updated_data = res.json()
        self.assertEqual(updated_data["name"], "Pertamina Core API Gateway (Updated)")
        self.assertEqual(updated_data["interval_seconds"], 15)
        print(f" ✅ Service ID {service_id} updated successfully.")

        # 5. Test GET /api/v1/stats
        print("\n[5] Testing GET /api/v1/stats...")
        res = self.client.get("/api/v1/stats")
        self.assertEqual(res.status_code, 200)
        stats = res.json()
        print(f" ✅ Stats retrieved: {stats}")
        self.assertEqual(stats["total_services"], 1)

        # 6. Test GET /api/v1/incidents
        print("\n[6] Testing GET /api/v1/incidents...")
        res = self.client.get("/api/v1/incidents?limit=20")
        self.assertEqual(res.status_code, 200)
        incidents = res.json()
        print(f" ✅ Incidents log count: {len(incidents)}")

        # 7. Test DELETE /api/v1/services/{id}
        print(f"\n[7] Testing DELETE /api/v1/services/{service_id}...")
        res = self.client.delete(f"/api/v1/services/{service_id}")
        self.assertEqual(res.status_code, 200)
        print(f" ✅ Service ID {service_id} deleted successfully.")

        # Verify deletion
        res = self.client.get(f"/api/v1/services/{service_id}")
        self.assertEqual(res.status_code, 404)
        print(" ✅ Verified deleted service returns 404 Not Found.")

        print("\n" + "=" * 65)
        print(" 🎉 ALL REST API ENDPOINT TESTS PASSED 100%!")
        print("=" * 65)


if __name__ == "__main__":
    unittest.main()
