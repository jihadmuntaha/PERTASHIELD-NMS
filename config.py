import os
import json
from datetime import datetime
from dotenv import load_dotenv
from werkzeug.security import generate_password_hash

# Base Directory Project
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# Load file .env jika ada
env_path = os.path.join(BASE_DIR, '.env')
if os.path.exists(env_path):
    load_dotenv(env_path)

# Secret Key & Auth Security
SECRET_KEY = os.getenv("SECRET_KEY", "pertamina-secure-mon-key-2026-9f8a3d7b")
ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "admin")
DEFAULT_ADMIN_HASH = generate_password_hash("admin456")
SECURITY_RECOVERY_CODE = os.getenv("SECURITY_RECOVERY_CODE", "PERTAMINA-NOC-2026")

# Security Settings
LOGIN_MAX_ATTEMPTS = 5
LOGIN_LOCKOUT_MINUTES = 15

# Prometheus Configuration
PROMETHEUS_URL = os.getenv("PROMETHEUS_URL", "http://127.0.0.1:9090/api/v1/query")
PROMETHEUS_RELOAD_URL = os.getenv("PROMETHEUS_RELOAD_URL", "http://127.0.0.1:9090/-/reload")
PROMETHEUS_CONFIG_PATH = os.getenv("PROMETHEUS_CONFIG_PATH", os.path.join(BASE_DIR, "prometheus.yml"))

# Fonnte WhatsApp Gateway Integration
FONNTE_TOKEN = os.getenv("FONNTE_TOKEN", "")
WHATSAPP_TARGET_NUMBER = os.getenv("WHATSAPP_TARGET_NUMBER", "")

# Database Configuration
DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{os.path.join(BASE_DIR, 'pertamina_shield.db')}")

# Directories & Log Paths
UPLOAD_FOLDER = os.path.join(BASE_DIR, "uploads")
LOG_FOLDER = os.path.join(BASE_DIR, "logs")
INCIDENT_LOG_PATH = os.path.join(LOG_FOLDER, "incidents.json")
CREDENTIALS_FILE_PATH = os.path.join(LOG_FOLDER, ".user_credentials.json")

# Application Settings
PORT = int(os.getenv("PORT", 5000))
HOST = os.getenv("HOST", "0.0.0.0")

# Auto-create required production directories
for folder in [UPLOAD_FOLDER, LOG_FOLDER]:
    os.makedirs(folder, exist_ok=True)


def get_stored_admin_hash() -> str:
    """Membaca password hash admin yang tersimpan permanen di file json, atau fallback ke default."""
    if os.path.exists(CREDENTIALS_FILE_PATH):
        try:
            with open(CREDENTIALS_FILE_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
                if data.get("admin_password_hash"):
                    return data["admin_password_hash"]
        except Exception:
            pass
    return os.getenv("ADMIN_PASSWORD_HASH", DEFAULT_ADMIN_HASH)


def update_admin_password(new_password: str) -> bool:
    """Mengubah password admin dan menyimpannya secara permanen ke file JSON."""
    try:
        new_hash = generate_password_hash(new_password)
        data = {
            "admin_username": ADMIN_USERNAME,
            "admin_password_hash": new_hash,
            "updated_at": datetime.now().isoformat()
        }
        with open(CREDENTIALS_FILE_PATH, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        return True
    except Exception:
        return False


