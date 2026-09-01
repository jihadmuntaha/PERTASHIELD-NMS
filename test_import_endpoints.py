import io
import sys
import unittest
import pandas as pd
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from database import Base, get_db
from models.monitoring import MonitoredService, IncidentLog
from main import app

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


class TestImportAPI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if hasattr(sys.stdout, 'reconfigure'):
            try:
                sys.stdout.reconfigure(encoding='utf-8')
            except Exception:
                pass
        Base.metadata.create_all(bind=engine)
        app.dependency_overrides[get_db] = override_get_db
        cls.client = TestClient(app)

    @classmethod
    def tearDownClass(cls):
        app.dependency_overrides.clear()

    def setUp(self):
        Base.metadata.drop_all(bind=engine)
        Base.metadata.create_all(bind=engine)

    def test_download_template(self):
        print("\n" + "=" * 65)
        print(" 🧪 TESTING BULK IMPORT API ENDPOINTS")
        print("=" * 65)
        print("\n[1] Testing GET /api/v1/services/template...")
        res = self.client.get("/api/v1/services/template")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.headers["content-type"], "text/csv; charset=utf-8")
        self.assertIn("name,target_url,check_type", res.text)
        print(" ✅ Template CSV successfully generated & downloaded.")

    def test_import_csv(self):
        print("\n[2] Testing POST /api/v1/services/import (CSV format)...")
        csv_data = (
            "name,target_url,check_type,interval_seconds,expected_status_code,timeout_seconds\n"
            "Tegal Storage API,10.10.20.5:8000/health,HTTP,30,200,3.0\n"
            "Boyolali Gateway,http://10.10.30.1:8080/status,HTTP,60,200,5.0\n"
        )
        file_obj = io.BytesIO(csv_data.encode("utf-8"))
        res = self.client.post(
            "/api/v1/services/import",
            files={"file": ("test_targets.csv", file_obj, "text/csv")}
        )
        self.assertEqual(res.status_code, 200)
        json_resp = res.json()
        print(f" ✅ CSV Import response: {json_resp}")
        self.assertEqual(json_resp["imported_count"], 2)
        self.assertEqual(json_resp["failed_count"], 0)

        db = TestingSessionLocal()
        count = db.query(MonitoredService).count()
        db.close()
        self.assertEqual(count, 2)

    def test_import_xlsx(self):
        print("\n[3] Testing POST /api/v1/services/import (Excel .xlsx format)...")
        data = {
            "Nama Layanan": ["Balongan Core API", "Cilacap Server"],
            "IP Address": ["10.20.1.1:9000", "http://10.20.2.1/metrics"],
            "Check Type": ["HTTP", "HTTP"],
            "Interval": [45, 60]
        }
        df = pd.DataFrame(data)
        excel_buffer = io.BytesIO()
        df.to_excel(excel_buffer, index=False)
        excel_buffer.seek(0)

        res = self.client.post(
            "/api/v1/services/import",
            files={"file": ("test_targets.xlsx", excel_buffer, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")}
        )
        print("XLSX import response:", res.json())
        self.assertEqual(res.status_code, 200)
        json_resp = res.json()
        print(f" ✅ Excel Import response: {json_resp}")
        self.assertEqual(json_resp["imported_count"], 2)

    def test_import_invalid_extension(self):
        print("\n[4] Testing POST /api/v1/services/import (Invalid file format)...")
        txt_data = "invalid content"
        file_obj = io.BytesIO(txt_data.encode("utf-8"))
        res = self.client.post(
            "/api/v1/services/import",
            files={"file": ("test.txt", file_obj, "text/plain")}
        )
        self.assertEqual(res.status_code, 400)
        print(f" ✅ Invalid file correctly rejected with 400 error: {res.json()['detail']}")


if __name__ == "__main__":
    unittest.main()
