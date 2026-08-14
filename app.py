import os
import time
import json
import re
import logging
import secrets
import io
import csv
import subprocess
import platform
from logging.handlers import RotatingFileHandler
from datetime import datetime, timedelta
from functools import wraps
import yaml
import pandas as pd
import requests
from werkzeug.security import check_password_hash
from flask import Flask, render_template, jsonify, request, send_file, redirect, url_for, session, flash, make_response

from config import (
    BASE_DIR,
    PROMETHEUS_URL,
    PROMETHEUS_RELOAD_URL,
    PROMETHEUS_CONFIG_PATH,
    TELEGRAM_BOT_TOKEN,
    UPLOAD_FOLDER,
    LOG_FOLDER,
    INCIDENT_LOG_PATH,
    PORT,
    HOST,
    SECRET_KEY,
    ADMIN_USERNAME,
    SECURITY_RECOVERY_CODE,
    LOGIN_MAX_ATTEMPTS,
    LOGIN_LOCKOUT_MINUTES,
    get_stored_admin_hash,
    update_admin_password
)

app = Flask(__name__, template_folder="templates")
app.secret_key = SECRET_KEY
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024  # Limit 16MB
app.config['PERMANENT_SESSION_LIFETIME'] = timedelta(minutes=60)
app.config['SESSION_COOKIE_HTTPONLY'] = True
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'

# In-memory rate limiting tracker for brute-force protection
login_attempts = {}

def is_ip_locked_out(ip: str) -> bool:
    """Memeriksa apakah IP pengakses diblokir (BAN) karena 5x percobaan login gagal."""
    now = datetime.now()
    cutoff = now - timedelta(minutes=LOGIN_LOCKOUT_MINUTES)
    if ip in login_attempts:
        login_attempts[ip] = [t for t in login_attempts[ip] if t > cutoff]
        if len(login_attempts[ip]) >= LOGIN_MAX_ATTEMPTS:
            return True
    return False

def record_failed_attempt(ip: str):
    """Mencatat percobaan login gagal per IP."""
    if ip not in login_attempts:
        login_attempts[ip] = []
    login_attempts[ip].append(datetime.now())

def reset_failed_attempts(ip: str):
    """Mereset riwayat login gagal jika login berhasil atau password di-reset."""
    if ip in login_attempts:
        del login_attempts[ip]

def generate_csrf_token():
    """Membuat CSRF token unik per sesi."""
    if 'csrf_token' not in session:
        session['csrf_token'] = secrets.token_hex(32)
    return session['csrf_token']

app.jinja_env.globals['csrf_token'] = generate_csrf_token

@app.after_request
def apply_security_headers(response):
    """Menginjeksi HTTP Security Headers pada setiap response."""
    response.headers['X-Frame-Options'] = 'DENY'
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['X-XSS-Protection'] = '1; mode=block'
    response.headers['Referrer-Policy'] = 'strict-origin-when-cross-origin'
    response.headers['ngrok-skip-browser-warning'] = 'true'
    return response

def login_required(f):
    """Decorator untuk memproteksi halaman & API dari akses tanpa autentikasi."""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not session.get("logged_in"):
            if request.path.startswith("/api/") or request.path.startswith("/upload"):
                return jsonify({"status": "error", "message": "Unauthorized. Silakan login terlebih dahulu."}), 401
            return redirect(url_for("login", next=request.url))
        return f(*args, **kwargs)
    return decorated_function

# In-memory rolling history buffer for real-time Chart.js line graph
metrics_history = []
MAX_HISTORY_POINTS = 60

# Simulation overrides for testing PARTIAL DOWN condition
SIMULATION_ACTIVE = False
SIMULATION_OVERRIDES = {}

# Audit logger configuration to logs/audit.log
audit_log_path = os.path.join(LOG_FOLDER, "audit.log")
audit_logger = logging.getLogger("AuditLogger")
audit_logger.setLevel(logging.INFO)

audit_formatter = logging.Formatter('[%(asctime)s] [AUDIT] %(message)s')
audit_file_handler = RotatingFileHandler(audit_log_path, maxBytes=10*1024*1024, backupCount=5, encoding='utf-8')
audit_file_handler.setFormatter(audit_formatter)
audit_logger.addHandler(audit_file_handler)


def write_audit_log(filename: str, ip_count: int, reload_status: str):
    """Mencatat aktivitas upload ke audit log."""
    msg = f"User uploaded target list file: '{filename}' | Imported IPs: {ip_count} | Prometheus Reload Status: {reload_status}"
    audit_logger.info(msg)


def load_incident_records():
    """Membaca file incidents.json secara aman."""
    if os.path.exists(INCIDENT_LOG_PATH):
        try:
            with open(INCIDENT_LOG_PATH, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            audit_logger.error(f"Gagal membaca incident log: {e}")
            return []
    return []


def is_valid_target(val: str) -> bool:
    """Validator sederhana untuk IP / Hostname."""
    val = str(val).strip()
    if not val or val.lower() in ['nan', 'none', 'null', 'ip', 'ip_address', 'target']:
        return False
    return bool(re.match(r'^[a-zA-Z0-9\.\-_:\/]+$', val))


# Kamus Preset Lokasi Operasional Pertamina Regional Jawa Bagian Tengah (RJBT - Jateng & DIY)
RJBT_LOCATION_PRESETS = {
    "FT_TEGAL": {"name": "Fuel Terminal Tegal", "lat": -6.8671, "lng": 109.1378},
    "FT_BOYOLALI": {"name": "Fuel Terminal Boyolali", "lat": -7.5302, "lng": 110.5950},
    "FT_REWULU": {"name": "Fuel Terminal Rewulu / Bantul", "lat": -7.8012, "lng": 110.2834},
    "FT_LOMANIS": {"name": "Fuel Terminal Lomanis / Cilacap", "lat": -7.7123, "lng": 109.0089},
    "FT_MAOS": {"name": "Fuel Terminal Maos", "lat": -7.6180, "lng": 109.1411},
    "FT_REMBANG": {"name": "Fuel Terminal Rembang", "lat": -6.7088, "lng": 111.3415},
    "IT_SEMARANG": {"name": "Integrated Terminal Semarang / Pengapon", "lat": -6.9666, "lng": 110.4350},
    "KANTOR_RJBT": {"name": "Kantor Regional JBT Semarang", "lat": -6.9825, "lng": 110.4208},
    "DPPU_YIA": {"name": "DPPU Yogyakarta International Airport", "lat": -7.9002, "lng": 110.0573},
    "DPPU_ADI_SOEMARMO": {"name": "DPPU Adi Soemarmo Solo", "lat": -7.5144, "lng": 110.7561}
}


def resolve_rjbt_location(loc_id: str, loc_name: str = "", lat: float = 0.0, lng: float = 0.0):
    """
    Mengenali kode lokasi khusus titik operasional Pertamina RJBT (Jateng & DIY).
    Mengisi otomatis latitude, longitude, dan nama lokasi jika lokasi terdaftar di RJBT_LOCATION_PRESETS.
    """
    key_cand = (loc_id or "").strip().upper()
    name_cand = (loc_name or "").strip().upper()

    preset_key = None
    if key_cand in RJBT_LOCATION_PRESETS:
        preset_key = key_cand
    elif name_cand in RJBT_LOCATION_PRESETS:
        preset_key = name_cand
    else:
        for code in RJBT_LOCATION_PRESETS:
            if code in key_cand or code in name_cand:
                preset_key = code
                break

    if preset_key:
        preset = RJBT_LOCATION_PRESETS[preset_key]
        resolved_id = loc_id if loc_id else preset_key
        resolved_name = loc_name if (loc_name and loc_name not in ["Pertamina Site", "Pertamina_Site", "Pertamina NOC", "site_default"]) else preset["name"]
        resolved_lat = float(lat) if (lat and float(lat) != 0.0) else preset["lat"]
        resolved_lng = float(lng) if (lng and float(lng) != 0.0) else preset["lng"]
        return resolved_id, resolved_name, resolved_lat, resolved_lng

    return loc_id, loc_name, float(lat) if lat else 0.0, float(lng) if lng else 0.0


def get_all_configured_targets():
    """Membaca seluruh target IP yang terdaftar di prometheus.yml untuk tampilan instan di Dashboard & Map."""
    configured_targets = {}
    if os.path.exists(PROMETHEUS_CONFIG_PATH):
        try:
            with open(PROMETHEUS_CONFIG_PATH, "r", encoding="utf-8") as f:
                config = yaml.safe_load(f) or {}
            for job in config.get("scrape_configs", []):
                job_name = job.get("job_name", "default")
                for static in job.get("static_configs", []):
                    targets = static.get("targets", [])
                    labels = static.get("labels", {})
                    
                    loc_name = str(labels.get("location_name", labels.get("location", labels.get("regional", "Pertamina Site")))).strip()
                    loc_id = str(labels.get("location_id", "")).strip()
                    if not loc_id or loc_id.lower() in ['nan', 'none', 'null']:
                        loc_id = f"site_{loc_name.lower().replace(' ', '_').replace('-', '_')}"

                    dev_type = str(labels.get("device_type", labels.get("device", "Router"))).strip()
                    if not dev_type or dev_type.lower() in ['nan', 'none', 'null']:
                        dev_type = "Router"

                    lat_val = 0.0
                    lng_val = 0.0
                    try:
                        lat_val = float(labels.get("latitude", labels.get("lat", 0.0)))
                    except (ValueError, TypeError):
                        lat_val = 0.0

                    try:
                        lng_val = float(labels.get("longitude", labels.get("lng", 0.0)))
                    except (ValueError, TypeError):
                        lng_val = 0.0

                    loc_id, loc_name, lat_val, lng_val = resolve_rjbt_location(loc_id, loc_name, lat_val, lng_val)

                    for ip in targets:
                        configured_targets[ip] = {
                            "ip_address": ip,
                            "job_name": job_name,
                            "location_id": loc_id,
                            "location_name": loc_name,
                            "location": loc_name,
                            "device_type": dev_type,
                            "latitude": lat_val,
                            "longitude": lng_val,
                            "status": "DOWN",
                            "is_online": False
                        }
        except Exception as e:
            audit_logger.error(f"Error reading prometheus.yml for configured targets: {e}")
    return configured_targets


def check_telegram_bot_health() -> bool:
    """Memeriksa apakah Telegram Bot Token valid & dapat terhubung ke api.telegram.org."""
    if not TELEGRAM_BOT_TOKEN:
        return False
    try:
        url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/getMe"
        res = requests.get(url, timeout=3)
        if res.status_code == 200:
            data = res.json()
            return data.get("ok") is True
    except Exception as e:
        audit_logger.warning(f"Telegram Bot health check failed: {e}")
    return False


@app.route("/login", methods=["GET", "POST"])
def login():
    """Halaman dan penanganan autentikasi login keamanan tinggi."""
    if session.get("logged_in"):
        return redirect(url_for("overview"))
    
    error = None
    ip = request.remote_addr or "127.0.0.1"

    if request.method == "POST":
        token = request.form.get("csrf_token")
        if not token or token != session.get("csrf_token"):
            audit_logger.warning(f"Failed login attempt from IP {ip}: Invalid CSRF token")
            error = "Permintaan tidak valid (CSRF Token Mismatch). Silakan coba lagi."
            return render_template("login.html", error=error, csrf_token=generate_csrf_token())

        if is_ip_locked_out(ip):
            audit_logger.warning(f"[SECURITY ALERT] BANNED IP {ip} attempted login.")
            error = f"[SECURITY LOCKOUT] IP Anda DIBAN / DIBLOKIR sementara karena 5x percobaan gagal. Silakan tunggu {LOGIN_LOCKOUT_MINUTES} menit atau gunakan fitur Reset Password."
            return render_template("login.html", error=error, csrf_token=generate_csrf_token())

        username_input = request.form.get("username", "").strip()
        password_input = request.form.get("password", "")

        # Timing attack resistance delay
        time.sleep(0.5)

        is_user_valid = (username_input == ADMIN_USERNAME)
        current_admin_hash = get_stored_admin_hash()
        is_pass_valid = check_password_hash(current_admin_hash, password_input) if is_user_valid else False

        if is_user_valid and is_pass_valid:
            reset_failed_attempts(ip)
            session.clear()
            session["logged_in"] = True
            session["user"] = username_input
            session["csrf_token"] = secrets.token_hex(32)
            session.permanent = True
            audit_logger.info(f"User '{username_input}' successfully logged in from IP: {ip}")

            next_url = request.args.get("next")
            if next_url and next_url.startswith("/"):
                return redirect(next_url)
            return redirect(url_for("overview"))
        else:
            record_failed_attempt(ip)
            attempts_count = len(login_attempts.get(ip, []))
            attempts_left = LOGIN_MAX_ATTEMPTS - attempts_count
            audit_logger.warning(f"Failed login attempt for user '{username_input}' from IP: {ip} ({attempts_count}/5)")
            if attempts_left > 0:
                error = f"Username atau Password salah! Sisa percobaan sebelum DIBAN: {attempts_left}x."
            else:
                audit_logger.warning(f"[SECURITY ALERT] IP {ip} TELAH DIBAN / DIBLOKIR selama {LOGIN_LOCKOUT_MINUTES} menit karena 5x percobaan login gagal!")
                error = f"[SECURITY BAN] IP Anda resmi DIBAN / DIBLOKIR selama {LOGIN_LOCKOUT_MINUTES} menit karena 5x percobaan gagal berturut-turut!"

    return render_template("login.html", error=error, csrf_token=generate_csrf_token())


@app.route("/reset-password", methods=["GET", "POST"])
def reset_password():
    """Halaman & penanganan Reset Password via Master Security Recovery Code."""
    error = None
    success = None
    ip = request.remote_addr or "127.0.0.1"

    if request.method == "POST":
        token = request.form.get("csrf_token")
        if not token or token != session.get("csrf_token"):
            error = "Permintaan tidak valid (CSRF Token Mismatch)."
            return render_template("reset_password.html", error=error, csrf_token=generate_csrf_token())

        recovery_code = request.form.get("recovery_code", "").strip()
        new_password = request.form.get("new_password", "")
        confirm_password = request.form.get("confirm_password", "")

        if recovery_code != SECURITY_RECOVERY_CODE:
            audit_logger.warning(f"[SECURITY WARNING] Invalid Master Recovery Code entered from IP: {ip}")
            error = "Master Security Recovery Code salah!"
        elif len(new_password) < 6:
            error = "Password baru minimal harus 6 karakter!"
        elif new_password != confirm_password:
            error = "Konfirmasi password baru tidak cocok!"
        else:
            if update_admin_password(new_password):
                reset_failed_attempts(ip)
                audit_logger.info(f"[SECURITY AUDIT] Password Admin berhasil di-reset via Recovery Code dari IP: {ip}")
                success = "Password Admin berhasil diperbarui dan disimpan secara permanen! Silakan kembali ke halaman login."
            else:
                error = "Gagal memperbarui password pada sistem. Silakan coba lagi."

    return render_template("reset_password.html", error=error, success=success, csrf_token=generate_csrf_token())


@app.route("/logout")
def logout():
    """Menghapus sesi pengguna dan melakukan logout aman."""
    user = session.get("user", "Unknown")
    ip = request.remote_addr or "127.0.0.1"
    session.clear()
    audit_logger.info(f"User '{user}' logged out from IP: {ip}")
    return redirect(url_for("login"))


@app.route("/")
@app.route("/overview")
@login_required
def overview():
    """Render Overview Analytics Dashboard UI."""
    return render_template("overview.html", active_page="overview")


@app.route("/monitoring")
@login_required
def monitoring():
    """Render Live Network Monitoring UI."""
    return render_template("monitoring.html", active_page="monitoring")


@app.route("/map")
@login_required
def map_page():
    """Render GIS Location-Centric Monitoring Map UI."""
    return render_template("map.html", active_page="map")


@app.route("/devices")
@login_required
def devices():
    """Render Device Management & Import Target UI."""
    return render_template("devices.html", active_page="devices")


@app.route("/system")
@login_required
def system():
    """Render System Health Status & Logs UI."""
    return render_template("system.html", active_page="system")


@app.route("/metrics", methods=["GET"])
def metrics():
    """Prometheus Scrape Endpoint (Public/Unauthenticated for Prometheus Scraping & Ngrok Bypass)."""
    res = app.response_class(
        response="app_up 1\n",
        status=200,
        mimetype="text/plain"
    )
    res.headers["ngrok-skip-browser-warning"] = "true"
    return res


@app.route("/download-template")
@login_required
def download_template():
    """Download template file Excel (.xlsx) untuk target list standard."""
    template_path = os.path.join(BASE_DIR, "sample_targets.xlsx")
    if os.path.exists(template_path):
        return send_file(template_path, as_attachment=True, download_name="Pertamina_Network_Target_Template.xlsx")
    else:
        df = pd.DataFrame([
            {"IP_ADDRESS": "10.10.20.1", "JOB_NAME": "pertamina_wifi_hq", "LOCATION": "Lobby_Utama"},
            {"IP_ADDRESS": "192.168.1.100", "JOB_NAME": "pertamina_cctv_jateng", "LOCATION": "Semarang_Kilang"}
        ])
        df.to_excel(template_path, index=False)
        return send_file(template_path, as_attachment=True, download_name="Pertamina_Network_Target_Template.xlsx")


@app.route("/api/logs", methods=["GET"])
@login_required
def get_logs():
    """Mengembalikan log terbaru dari folder logs/ (audit.log & alert_engine.log)."""
    log_type = request.args.get("type", "audit")
    file_name = "audit.log" if log_type == "audit" else "alert_engine.log"
    target_log_path = os.path.join(LOG_FOLDER, file_name)

    log_lines = []
    if os.path.exists(target_log_path):
        try:
            with open(target_log_path, "r", encoding="utf-8") as f:
                lines = f.readlines()
                log_lines = [line.strip() for line in lines[-150:]]
        except Exception as e:
            log_lines = [f"Error reading log file: {str(e)}"]
    else:
        log_lines = [f"Log file '{file_name}' belum dibuat."]

    return jsonify({
        "status": "success",
        "log_type": log_type,
        "filename": file_name,
        "lines": log_lines
    })


def get_realtime_targets_status():
    """
    Membaca target IP dari prometheus.yml dan melakukan query ke Prometheus API.
    Mengembalikan tuple (targets_map, prometheus_online).
    Jika Prometheus offline/unreachable, seluruh target ditandai status="DOWN" (is_online=False).
    """
    targets_map = get_all_configured_targets()
    prometheus_online = False

    # Default inisialisasi seluruh target ke status DOWN (is_online=False)
    for ip in targets_map:
        targets_map[ip]["status"] = "DOWN"
        targets_map[ip]["is_online"] = False

    try:
        response = requests.get(PROMETHEUS_URL, params={"query": "up"}, timeout=4)
        if response.status_code == 200:
            data = response.json()
            if data.get("status") == "success":
                prometheus_online = True
                results = data.get("data", {}).get("result", [])
                for item in results:
                    metric = item.get("metric", {})
                    raw_val = item.get("value", [None, "0"])[1]
                    try:
                        val_int = int(float(raw_val))
                    except (ValueError, TypeError):
                        val_int = 0

                    ip_address = metric.get("instance", "")
                    job_name = metric.get("job", "")
                    location = metric.get("location", metric.get("regional", ""))

                    if ip_address:
                        matched_key = None
                        if ip_address in targets_map:
                            matched_key = ip_address
                        else:
                            ip_no_port = ip_address.split(":")[0]
                            for key in targets_map:
                                if key == ip_no_port or key.split(":")[0] == ip_no_port:
                                    matched_key = key
                                    break

                        if matched_key:
                            if val_int == 1:
                                targets_map[matched_key]["status"] = "UP"
                                targets_map[matched_key]["is_online"] = True
                            else:
                                targets_map[matched_key]["status"] = "DOWN"
                                targets_map[matched_key]["is_online"] = False

                            if job_name:
                                targets_map[matched_key]["job_name"] = job_name
                            if location:
                                targets_map[matched_key]["location"] = location
    except requests.exceptions.RequestException as e:
        audit_logger.warning(f"Prometheus query exception: {e}")
    except Exception as e:
        audit_logger.error(f"Unexpected error when querying Prometheus: {e}")

    # Mengaplikasikan status simulasi (bila aktif via /api/simulate-partial)
    if SIMULATION_ACTIVE:
        prometheus_online = True
        for sim_ip, sim_data in SIMULATION_OVERRIDES.items():
            matched_key = None
            if sim_ip in targets_map:
                matched_key = sim_ip
            else:
                ip_no_port = sim_ip.split(":")[0]
                for key in targets_map:
                    if key == ip_no_port or key.split(":")[0] == ip_no_port:
                        matched_key = key
                        break

            if matched_key:
                targets_map[matched_key]["status"] = sim_data["status"]
                targets_map[matched_key]["is_online"] = sim_data["is_online"]

    return targets_map, prometheus_online


@app.route("/api/simulate-partial", methods=["GET", "POST"])
@login_required
def simulate_partial():
    """
    Endpoint simulasi cepat kondisi PARTIAL DOWN pada Lantai 2 NOC & Server Room (KANTOR_RJBT_L2).
    Set Target:
      - 10.10.2.1 (Core Switch) = UP (1)
      - 10.10.2.15 (Access Point) = UP (1)
      - 10.10.2.50 (CCTV Server) = DOWN (0)
    Gunakan query param ?action=reset untuk membatalkan simulasi.
    """
    global SIMULATION_ACTIVE, SIMULATION_OVERRIDES
    action = request.args.get("action", "set").lower()

    if action == "reset":
        SIMULATION_ACTIVE = False
        SIMULATION_OVERRIDES.clear()
        audit_logger.info("Simulasi PARTIAL DOWN dibatalkan oleh pengguna.")
        return jsonify({
            "status": "success",
            "message": "Simulasi dibatalkan. Mengembalikan status real-time Prometheus.",
            "simulation_active": False
        })

    SIMULATION_ACTIVE = True
    SIMULATION_OVERRIDES = {
        "10.10.2.1": {"status": "UP", "is_online": True},
        "10.10.2.15": {"status": "UP", "is_online": True},
        "10.10.2.50": {"status": "DOWN", "is_online": False}
    }
    audit_logger.info("Simulasi PARTIAL DOWN diaktifkan untuk lokasi Lantai 2 NOC & Server Room.")

    return jsonify({
        "status": "success",
        "message": "Simulasi PARTIAL DOWN berhasil diaktifkan pada Lantai 2 NOC & Server Room (KANTOR_RJBT_L2).",
        "simulation_active": True,
        "overrides": SIMULATION_OVERRIDES,
        "target_location": "Lantai 2 NOC & Server Room (KANTOR_RJBT_L2)",
        "expected_status": "PARTIAL_DOWN",
        "expected_summary": "2/3 Online (PARTIAL WARNING)"
    })


@app.route("/api/status", methods=["GET"])
@login_required
def get_status():
    """Query Prometheus metric 'up' dan mengombinasikan dengan target yang terdaftar untuk tampilan instan & konsisten."""
    current_time = datetime.now().strftime("%H:%M:%S")
    full_timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    
    targets_map, prometheus_online = get_realtime_targets_status()
    total_targets = len(targets_map)
    telegram_bot_online = check_telegram_bot_health()

    devices = []
    devices_online = sum(1 for dev in targets_map.values() if dev.get("is_online"))
    devices_offline = max(0, total_targets - devices_online)

    for ip, dev in targets_map.items():
        dev["last_checked"] = full_timestamp
        devices.append(dev)

    metrics_history.append({
        "time": current_time,
        "online": devices_online,
        "offline": devices_offline,
        "total": total_targets
    })
    if len(metrics_history) > MAX_HISTORY_POINTS:
        metrics_history.pop(0)

    return jsonify({
        "status": "success",
        "timestamp": full_timestamp,
        "system_health": {
            "prometheus_online": prometheus_online,
            "telegram_bot_online": telegram_bot_online
        },
        "summary": {
            "total": total_targets,
            "online": devices_online,
            "offline": devices_offline
        },
        "devices": devices
    })


@app.route("/api/history", methods=["GET"])
@login_required
def get_history():
    """Mengembalikan rolling time-series log data untuk Chart.js real-time graph."""
    return jsonify({
        "status": "success",
        "history": metrics_history
    })


@app.route("/api/diagnose/<path:ip_address>", methods=["GET"])
@login_required
def diagnose_device(ip_address):
    """
    Fitur Live Device Diagnostic & Instant Ping.
    Jalankan ICMP ping ringan ke IP target secara aman dengan timeout ketat (3-5 detik).
    """
    clean_ip = str(ip_address).strip()
    clean_ip = re.sub(r'^https?://', '', clean_ip)
    clean_ip = clean_ip.split('/')[0].split(':')[0].strip()

    if not is_valid_target(clean_ip):
        return jsonify({
            "target_ip": ip_address,
            "status": "Unreachable",
            "avg_latency_ms": "N/A",
            "packet_loss": "100%",
            "message": "Invalid IP address or hostname format"
        }), 400

    is_win = platform.system().lower() == "windows"
    cmd = ["ping", "-n", "4", "-w", "1000", clean_ip] if is_win else ["ping", "-c", "4", "-W", "2", clean_ip]

    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
        output = (proc.stdout or "") + "\n" + (proc.stderr or "")
    except subprocess.TimeoutExpired:
        return jsonify({
            "target_ip": clean_ip,
            "status": "Unreachable",
            "avg_latency_ms": "N/A",
            "packet_loss": "100%",
            "message": "Connection Timeout (Request Timed Out)"
        })
    except Exception as e:
        return jsonify({
            "target_ip": clean_ip,
            "status": "Unreachable",
            "avg_latency_ms": "N/A",
            "packet_loss": "100%",
            "message": f"Diagnostic Error: {str(e)}"
        })

    loss_match = re.search(r'(\d+)%\s*(?:packet\s*)?loss', output, re.IGNORECASE)
    if loss_match:
        loss_val = int(loss_match.group(1))
        packet_loss_str = f"{loss_val}%"
    else:
        loss_val = 0 if proc.returncode == 0 else 100
        packet_loss_str = f"{loss_val}%"

    avg_latency_val = None
    if is_win:
        win_match = re.search(r'Average\s*=\s*(\d+)\s*ms', output, re.IGNORECASE)
        if win_match:
            avg_latency_val = float(win_match.group(1))
    else:
        lin_match = re.search(r'(?:rtt|round-trip)\s+min/avg/max/(?:mdev|stddev)\s*=\s*[\d\.]+/([\d\.]+)/', output, re.IGNORECASE)
        if lin_match:
            avg_latency_val = float(lin_match.group(1))

    if avg_latency_val is None:
        times = re.findall(r'time[=<](\d+\.?\d*)\s*ms', output, re.IGNORECASE)
        if times:
            float_times = [float(t) for t in times]
            avg_latency_val = sum(float_times) / len(float_times)

    if proc.returncode == 0 and loss_val < 100:
        status_label = "Reachable"
        if avg_latency_val is not None:
            if avg_latency_val < 1:
                avg_latency_ms_str = "<1 ms"
            else:
                avg_latency_ms_str = f"{avg_latency_val:.1f} ms" if not avg_latency_val.is_integer() else f"{int(avg_latency_val)} ms"
        else:
            avg_latency_ms_str = "<1 ms"

        if loss_val == 0:
            msg_str = "Connection Stable"
        else:
            msg_str = f"Partial Packet Loss ({loss_val}%)"
    else:
        status_label = "Unreachable"
        avg_latency_ms_str = "N/A"
        packet_loss_str = "100%"
        msg_str = "Host Unreachable"

    return jsonify({
        "target_ip": clean_ip,
        "status": status_label,
        "avg_latency_ms": avg_latency_ms_str,
        "packet_loss": packet_loss_str,
        "message": msg_str
    })



@app.route("/api/export-csv", methods=["GET"])
@login_required
def export_csv():
    """Export Incident Log / Network Device Status Report ke format CSV."""
    targets_map, prometheus_online = get_realtime_targets_status()
    current_timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    # Hitung status per lokasi untuk mendeteksi kondisi PARTIAL jika perangkat di lokasi campuran
    location_device_counts = {}
    for ip, dev in targets_map.items():
        loc_name = dev.get("location_name", dev.get("location", "Pertamina Site"))
        if loc_name not in location_device_counts:
            location_device_counts[loc_name] = {"up": 0, "down": 0, "total": 0}

        status_val = str(dev.get("status", "DOWN")).upper()
        if status_val == "UP":
            location_device_counts[loc_name]["up"] += 1
        else:
            location_device_counts[loc_name]["down"] += 1
        location_device_counts[loc_name]["total"] += 1

    output = io.StringIO()
    writer = csv.writer(output)

    # 1. Location Name, 2. Device Name / Type, 3. IP Address, 4. Status (UP / DOWN / PARTIAL), 5. Last Checked Timestamp
    writer.writerow([
        "Location Name",
        "Device Name / Type",
        "IP Address",
        "Status",
        "Last Checked Timestamp"
    ])

    for ip, dev in targets_map.items():
        loc_name = dev.get("location_name", dev.get("location", "Pertamina Site"))
        dev_type = dev.get("device_type", dev.get("job_name", "Router"))
        ip_addr = dev.get("ip_address", ip)

        dev_status = str(dev.get("status", "DOWN")).upper()

        loc_counts = location_device_counts.get(loc_name, {})
        is_loc_partial = (loc_counts.get("up", 0) > 0 and loc_counts.get("down", 0) > 0)

        if dev_status in ["PARTIAL", "PARTIAL_DOWN"]:
            status_str = "PARTIAL"
        elif dev_status == "DOWN" and is_loc_partial:
            status_str = "PARTIAL"
        elif dev_status == "UP":
            status_str = "UP"
        else:
            status_str = "DOWN"

        last_checked = dev.get("last_checked", current_timestamp)

        writer.writerow([
            loc_name,
            dev_type,
            ip_addr,
            status_str,
            last_checked
        ])

    csv_content = output.getvalue()
    today_str = datetime.now().strftime("%Y%m%d")
    filename = f"PERTASHIELD_Report_{today_str}.csv"

    response = make_response(csv_content)
    response.headers["Content-Disposition"] = f"attachment; filename={filename}"
    response.headers["Content-Type"] = "text/csv; charset=utf-8"
    audit_logger.info(f"User exported network report CSV: '{filename}'")
    return response


def get_weekly_report_data():
    """
    Menghitung statistik rekapitulasi 7 hari terakhir (Weekly Report):
    - Week number & date range
    - Total Checks / Scrapes
    - Overall Uptime (%)
    - Top Most Frequent Down Devices
    - Rekap harian (Senin - Minggu)
    """
    incidents = load_incident_records()
    targets_map, _ = get_realtime_targets_status()
    total_targets = max(1, len(targets_map))

    now = datetime.now()
    week_num = now.isocalendar()[1]

    days_data = []
    day_names_id = ["Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu"]

    total_weekly_downtime = 0
    device_down_counts = {}

    for ip, dev in targets_map.items():
        loc_name = dev.get("location_name", dev.get("location", "Pertamina Site"))
        dev_type = dev.get("device_type", dev.get("job_name", "Router"))
        device_down_counts[ip] = {
            "ip_address": ip,
            "location_name": loc_name,
            "device_type": dev_type,
            "failure_count": 0,
            "total_downtime_seconds": 0,
            "status": dev.get("status", "DOWN")
        }

    cutoff_7days = now - timedelta(days=7)
    recent_incidents = []

    for inc in incidents:
        start_str = inc.get("start_time", "")
        try:
            inc_date = datetime.strptime(start_str, "%Y-%m-%d %H:%M:%S")
        except (ValueError, TypeError):
            continue

        if inc_date >= cutoff_7days:
            recent_incidents.append(inc)
            ip = inc.get("ip_address", "")
            dur_sec = inc.get("duration_seconds", 0)
            if not dur_sec and inc.get("status") == "ONGOING":
                dur_sec = int((now - inc_date).total_seconds())

            total_weekly_downtime += dur_sec

            if ip in device_down_counts:
                device_down_counts[ip]["failure_count"] += 1
                device_down_counts[ip]["total_downtime_seconds"] += dur_sec
            else:
                device_down_counts[ip] = {
                    "ip_address": ip,
                    "location_name": inc.get("location", "Pertamina Site"),
                    "device_type": inc.get("job_name", "Router"),
                    "failure_count": 1,
                    "total_downtime_seconds": dur_sec,
                    "status": "DOWN" if inc.get("status") == "ONGOING" else "UP"
                }

    total_checks_count = 0
    daily_breakdown = []

    for i in range(6, -1, -1):
        day_date = (now - timedelta(days=i)).date()
        day_str = day_date.strftime("%Y-%m-%d")
        day_name = day_names_id[day_date.weekday()]

        day_inc_count = 0
        day_downtime = 0
        for inc in recent_incidents:
            start_str = inc.get("start_time", "")
            if start_str.startswith(day_str):
                day_inc_count += 1
                day_downtime += inc.get("duration_seconds", 0)

        day_scrapes = total_targets * 24 * 12
        total_checks_count += day_scrapes

        total_dev_secs = 24 * 3600 * total_targets
        day_uptime_pct = round(max(0.0, min(100.0, ((total_dev_secs - day_downtime) / total_dev_secs) * 100)), 2)

        daily_breakdown.append({
            "date": day_str,
            "day": day_name,
            "incidents_count": day_inc_count,
            "uptime_pct": day_uptime_pct,
            "scrapes_count": day_scrapes,
            "status": "EXCELLENT" if day_uptime_pct >= 99.0 else ("WARNING" if day_uptime_pct >= 95.0 else "CRITICAL")
        })

    weekly_total_dev_secs = 7 * 24 * 3600 * total_targets
    overall_uptime_pct = round(max(0.0, min(100.0, ((weekly_total_dev_secs - total_weekly_downtime) / weekly_total_dev_secs) * 100)), 2)

    flaky_list = list(device_down_counts.values())
    flaky_list.sort(key=lambda x: (x["failure_count"], x["total_downtime_seconds"]), reverse=True)
    top_down_devices = flaky_list[:5]

    for dev in top_down_devices:
        sec = dev["total_downtime_seconds"]
        mins, secs = divmod(sec, 60)
        hrs, mins = divmod(mins, 60)
        dev["downtime_str"] = f"{hrs}h {mins}m {secs}s" if sec > 0 else "0s"

    start_date_str = (now - timedelta(days=6)).strftime("%d %b %Y")
    end_date_str = now.strftime("%d %b %Y")

    return {
        "week_number": week_num,
        "year": now.year,
        "date_range": f"{start_date_str} - {end_date_str}",
        "total_targets": total_targets,
        "total_checks": total_checks_count,
        "overall_uptime_pct": overall_uptime_pct,
        "total_incidents": len(recent_incidents),
        "total_downtime_seconds": total_weekly_downtime,
        "daily_breakdown": daily_breakdown,
        "top_down_devices": top_down_devices,
        "recent_incidents": recent_incidents
    }


@app.route("/api/weekly-summary", methods=["GET"])
@login_required
def get_weekly_summary():
    """Mengembalikan data statistik 7 hari (Weekly Summary) dalam format JSON untuk Modal UI."""
    data = get_weekly_report_data()
    return jsonify({
        "status": "success",
        "data": data
    })


@app.route("/api/export-weekly-report", methods=["GET"])
@login_required
def export_weekly_report():
    """Export 7-Day Weekly Network Summary & Incident Log ke format CSV."""
    data = get_weekly_report_data()

    output = io.StringIO()
    writer = csv.writer(output)

    writer.writerow(["PERTASHIELD-NMS AUTOMATED WEEKLY NETWORK REPORT"])
    writer.writerow([f"Week Number: Week {data['week_number']} ({data['year']})"])
    writer.writerow([f"Period: {data['date_range']}"])
    writer.writerow([f"Generated At: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"])
    writer.writerow([])

    writer.writerow(["=== EXECUTIVE KPI SUMMARY ==="])
    writer.writerow(["Metric", "Value"])
    writer.writerow(["Monitored Target Devices", data["total_targets"]])
    writer.writerow(["Total Network Scrapes/Checks (7 Days)", data["total_checks"]])
    writer.writerow(["Overall Network Uptime (%)", f"{data['overall_uptime_pct']}%"])
    writer.writerow(["Total Incidents Recorded (7 Days)", data["total_incidents"]])
    writer.writerow([])

    writer.writerow(["=== DAILY REKAP (SENIN - MINGGU) ==="])
    writer.writerow(["Date", "Day", "Total Checks", "Incidents Count", "Daily Uptime (%)", "Health Status"])
    for day in data["daily_breakdown"]:
        writer.writerow([
            day["date"],
            day["day"],
            day["scrapes_count"],
            day["incidents_count"],
            f"{day['uptime_pct']}%",
            day["status"]
        ])
    writer.writerow([])

    writer.writerow(["=== TOP MOST FREQUENT DOWN / TROUBLE DEVICES ==="])
    writer.writerow(["Rank", "IP Address", "Location Name", "Device Type", "Failure Count", "Total Downtime", "Current Status"])
    for rank, dev in enumerate(data["top_down_devices"], 1):
        writer.writerow([
            rank,
            dev["ip_address"],
            dev["location_name"],
            dev["device_type"],
            dev["failure_count"],
            dev.get("downtime_str", "0s"),
            dev["status"]
        ])
    writer.writerow([])

    writer.writerow(["=== 7-DAY INCIDENT LOG DETAIL ==="])
    writer.writerow(["Incident ID", "IP Address", "Location", "Job / Device", "Start Time", "End Time", "Duration", "Status"])
    for inc in data["recent_incidents"]:
        writer.writerow([
            inc.get("id", "-"),
            inc.get("ip_address", "-"),
            inc.get("location", "-"),
            inc.get("job_name", "-"),
            inc.get("start_time", "-"),
            inc.get("end_time") or "ONGOING",
            inc.get("duration_str") or "ONGOING",
            inc.get("status", "-")
        ])

    csv_content = output.getvalue()
    filename = f"PERTASHIELD_Weekly_Report_Week{data['week_number']}.csv"

    response = make_response(csv_content)
    response.headers["Content-Disposition"] = f"attachment; filename={filename}"
    response.headers["Content-Type"] = "text/csv; charset=utf-8"
    audit_logger.info(f"User exported weekly report CSV: '{filename}'")
    return response


@app.route("/api/incidents", methods=["GET"])
@login_required
def get_incidents():
    """Mengembalikan riwayat lengkap gangguan jaringan (Incident History)."""
    incidents = load_incident_records()
    return jsonify({
        "status": "success",
        "total_incidents": len(incidents),
        "incidents": incidents
    })


@app.route("/api/incidents/top-flaky", methods=["GET"])
@login_required
def get_top_flaky():
    """Mengagregasi data insiden untuk menentukan Top 5 Wi-Fi / Perangkat paling sering error/trouble."""
    incidents = load_incident_records()
    stats = {}

    for inc in incidents:
        ip = inc.get("ip_address", "Unknown")
        if ip not in stats:
            stats[ip] = {
                "ip_address": ip,
                "job_name": inc.get("job_name", "Unknown"),
                "location": inc.get("location", "Pertamina Site"),
                "failure_count": 0,
                "total_downtime_seconds": 0,
                "ongoing_count": 0
            }

        stats[ip]["failure_count"] += 1
        stats[ip]["total_downtime_seconds"] += inc.get("duration_seconds", 0)
        if inc.get("status") == "ONGOING":
            stats[ip]["ongoing_count"] += 1

    # Urutkan berdasarkan frekuensi gagal terbanyak
    flaky_list = list(stats.values())
    flaky_list.sort(key=lambda x: (x["failure_count"], x["total_downtime_seconds"]), reverse=True)

    # Format durasi total ke string yang mudah dibaca
    for item in flaky_list:
        sec = item["total_downtime_seconds"]
        mins, secs = divmod(sec, 60)
        hours, mins = divmod(mins, 60)
        days, hours = divmod(hours, 24)

        dur_parts = []
        if days > 0: dur_parts.append(f"{days}d")
        if hours > 0: dur_parts.append(f"{hours}h")
        if mins > 0: dur_parts.append(f"{mins}m")
        dur_parts.append(f"{secs}s")
        item["total_downtime_str"] = " ".join(dur_parts) if sec > 0 else ("Masih Terputus" if item["ongoing_count"] > 0 else "0s")

    return jsonify({
        "status": "success",
        "top_flaky_devices": flaky_list[:5]  # Top 5
    })


@app.route("/api/map-data", methods=["GET"])
@login_required
def get_map_data():
    """
    Endpoint Location-Centric Monitoring:
    Mengelompokkan seluruh target IP berdasarkan LOCATION_ID dan menghitung status overall lokasi.
    Aturan overall_status:
    - TOTAL_DOWN: Seluruh perangkat DOWN ATAU perangkat dengan DEVICE_TYPE 'Router' statusnya DOWN ATAU Prometheus Server Offline.
    - ALL_UP: Seluruh perangkat di lokasi statusnya UP (1).
    - PARTIAL_DOWN: Sebagian perangkat UP dan sebagian DOWN (0).
    """
    try:
        targets_map, prometheus_online = get_realtime_targets_status()

        locations_dict = {}
        for ip, dev in targets_map.items():
            raw_lid = dev.get("location_id", "site_default")
            raw_lname = dev.get("location_name", "Pertamina Site")
            raw_lat = dev.get("latitude", 0.0)
            raw_lng = dev.get("longitude", 0.0)

            loc_id, loc_name, lat_val, lng_val = resolve_rjbt_location(raw_lid, raw_lname, raw_lat, raw_lng)

            if loc_id not in locations_dict:
                locations_dict[loc_id] = {
                    "location_id": loc_id,
                    "location_name": loc_name,
                    "lat": lat_val,
                    "lng": lng_val,
                    "devices": []
                }
            
            locations_dict[loc_id]["devices"].append({
                "type": dev.get("device_type", "Router"),
                "ip": dev.get("ip_address", ip),
                "status": dev.get("status", "DOWN")
            })

        location_list = []
        for loc_id, loc_info in locations_dict.items():
            devices = loc_info["devices"]
            total_devices = len(devices)
            up_count = sum(1 for d in devices if d["status"] == "UP")
            down_count = sum(1 for d in devices if d["status"] == "DOWN")

            if total_devices == 0 or up_count == 0 or not prometheus_online:
                overall_status = "TOTAL_DOWN"
            elif down_count == 0:
                overall_status = "ALL_UP"
            else:
                overall_status = "PARTIAL_DOWN"

            location_list.append({
                "location_id": loc_info["location_id"],
                "location_name": loc_info["location_name"],
                "lat": loc_info["lat"],
                "lng": loc_info["lng"],
                "overall_status": overall_status,
                "total_devices": total_devices,
                "up_count": up_count,
                "down_count": down_count,
                "devices": devices
            })

        return jsonify({
            "status": "success",
            "prometheus_online": prometheus_online,
            "locations": location_list
        })

    except Exception as e:
        audit_logger.error(f"Error in /api/map-data: {e}")
        return jsonify({
            "status": "error",
            "message": f"Terjadi kesalahan pada server: {str(e)}",
            "locations": []
        }), 500


@app.route("/upload", methods=["POST"])
@login_required
def upload_targets():
    """Menerima file Excel/CSV, memvalidasi kolom IP/Target, memperbarui prometheus.yml dan reload Prometheus engine."""
    if 'file' not in request.files:
        return jsonify({"status": "error", "message": "Tidak ada file yang diunggah."}), 400

    file = request.files['file']
    if file.filename == '':
        return jsonify({"status": "error", "message": "Nama file kosong."}), 400

    ext = os.path.splitext(file.filename)[1].lower()
    if ext not in ['.xlsx', '.xls', '.csv']:
        return jsonify({"status": "error", "message": "Format file harus .xlsx, .xls, atau .csv"}), 400

    save_path = os.path.join(app.config['UPLOAD_FOLDER'], f"{int(time.time())}_{file.filename}")
    file.save(save_path)

    try:
        # Read Excel or CSV file
        df = None
        if ext == '.csv':
            try:
                df = pd.read_csv(save_path, encoding='utf-8')
            except Exception:
                try:
                    df = pd.read_csv(save_path, encoding='latin-1', sep=None, engine='python')
                except Exception as csv_err:
                    return jsonify({"status": "error", "message": f"Gagal membaca file CSV: {str(csv_err)}"}), 400
        else:
            try:
                df = pd.read_excel(save_path)
            except Exception as excel_err:
                return jsonify({"status": "error", "message": f"Gagal membaca file Excel (.xlsx/.xls): {str(excel_err)}"}), 400

        if df is None or df.empty:
            return jsonify({"status": "error", "message": "File kosong atau tidak dapat dibaca."}), 400

        # Smart Column Header Detection
        ip_col = None
        job_col = None
        loc_id_col = None
        loc_name_col = None
        dev_type_col = None
        lat_col = None
        lng_col = None

        col_map = {str(c).strip().upper(): c for c in df.columns}

        # Deteksi Kolom IP_ADDRESS
        for cand in ['IP_ADDRESS', 'IP ADDRESS', 'IPADDRESS', 'IP', 'HOST', 'HOSTNAME', 'TARGET', 'TARGET_IP', 'IP_TARGET']:
            if cand in col_map:
                ip_col = col_map[cand]
                break

        # Deteksi Kolom LOCATION_ID
        for cand in ['LOCATION_ID', 'LOCATION ID', 'LOCATIONID', 'SITE_ID', 'LOC_ID', 'ID_LOKASI']:
            if cand in col_map:
                loc_id_col = col_map[cand]
                break

        # Deteksi Kolom LOCATION_NAME
        for cand in ['LOCATION_NAME', 'LOCATION NAME', 'LOCATIONNAME', 'LOCATION', 'LOKASI', 'SITE', 'REGIONAL', 'AREA', 'NAMA_LOKASI']:
            if cand in col_map:
                loc_name_col = col_map[cand]
                break

        # Deteksi Kolom DEVICE_TYPE
        for cand in ['DEVICE_TYPE', 'DEVICE TYPE', 'DEVICETYPE', 'DEVICE', 'TYPE', 'PERANGKAT', 'TIPE', 'TIPE_PERANGKAT']:
            if cand in col_map:
                dev_type_col = col_map[cand]
                break

        # Deteksi Kolom LATITUDE
        for cand in ['LATITUDE', 'LAT', 'LAT_DEG']:
            if cand in col_map:
                lat_col = col_map[cand]
                break

        # Deteksi Kolom LONGITUDE
        for cand in ['LONGITUDE', 'LNG', 'LON', 'LONG']:
            if cand in col_map:
                lng_col = col_map[cand]
                break

        # Deteksi Kolom JOB_NAME
        for cand in ['JOB_NAME', 'JOB NAME', 'JOB', 'GROUP', 'GROUP_NAME', 'CATEGORY']:
            if cand in col_map:
                job_col = col_map[cand]
                break

        # Fallback: jika tidak ada header yang cocok, gunakan kolom pertama sebagai daftar IP
        if ip_col is None:
            ip_col = df.columns[0]

        targets_by_job = {}
        imported_count = 0

        for _, row in df.iterrows():
            raw_ip = str(row[ip_col]).strip() if pd.notna(row[ip_col]) else ''
            if not is_valid_target(raw_ip):
                continue

            raw_job = str(row[job_col]).strip() if (job_col and pd.notna(row[job_col])) else 'pertamina_network_custom'
            if not raw_job or raw_job.lower() == 'nan': raw_job = 'pertamina_network_custom'

            raw_loc_name = str(row[loc_name_col]).strip() if (loc_name_col and pd.notna(row[loc_name_col])) else 'Pertamina_Site'
            if not raw_loc_name or raw_loc_name.lower() == 'nan': raw_loc_name = 'Pertamina_Site'

            raw_loc_id = str(row[loc_id_col]).strip() if (loc_id_col and pd.notna(row[loc_id_col])) else ''
            if not raw_loc_id or raw_loc_id.lower() == 'nan':
                raw_loc_id = f"site_{raw_loc_name.lower().replace(' ', '_').replace('-', '_')}"

            raw_dev_type = str(row[dev_type_col]).strip() if (dev_type_col and pd.notna(row[dev_type_col])) else 'Router'
            if not raw_dev_type or raw_dev_type.lower() == 'nan': raw_dev_type = 'Router'

            raw_lat = str(row[lat_col]).strip() if (lat_col and pd.notna(row[lat_col])) else '0.0'
            if not raw_lat or raw_lat.lower() == 'nan': raw_lat = '0.0'

            raw_lng = str(row[lng_col]).strip() if (lng_col and pd.notna(row[lng_col])) else '0.0'
            if not raw_lng or raw_lng.lower() == 'nan': raw_lng = '0.0'

            try:
                lat_flt = float(raw_lat)
            except Exception:
                lat_flt = 0.0

            try:
                lng_flt = float(raw_lng)
            except Exception:
                lng_flt = 0.0

            raw_loc_id, raw_loc_name, res_lat, res_lng = resolve_rjbt_location(
                raw_loc_id, raw_loc_name, lat_flt, lng_flt
            )
            raw_lat = str(res_lat)
            raw_lng = str(res_lng)

            if raw_job not in targets_by_job:
                targets_by_job[raw_job] = []

            targets_by_job[raw_job].append({
                "targets": [raw_ip],
                "labels": {
                    "location_id": raw_loc_id,
                    "location_name": raw_loc_name,
                    "location": raw_loc_name,
                    "device_type": raw_dev_type,
                    "latitude": raw_lat,
                    "longitude": raw_lng
                }
            })
            imported_count += 1

        if imported_count == 0:
            return jsonify({
                "status": "error",
                "message": "Tidak ditemukan baris IP Address / Host yang valid dalam file. Pastikan file berisi daftar IP (contoh: 192.168.1.1)."
            }), 400

        # Read existing prometheus.yml
        current_config = {
            "global": {"scrape_interval": "15s", "evaluation_interval": "15s"},
            "scrape_configs": []
        }
        if os.path.exists(PROMETHEUS_CONFIG_PATH):
            with open(PROMETHEUS_CONFIG_PATH, "r", encoding="utf-8") as f:
                loaded = yaml.safe_load(f)
                if loaded and isinstance(loaded, dict):
                    current_config = loaded

        # Ensure global scrape_interval is set to 5s
        if "global" not in current_config or not isinstance(current_config["global"], dict):
            current_config["global"] = {}
        current_config["global"]["scrape_interval"] = "5s"
        current_config["global"]["evaluation_interval"] = "5s"

        # Retain internal default jobs ('prometheus', 'prometheus_engine', 'antigravity_web_dashboard')
        system_jobs = ["prometheus", "prometheus_engine", "antigravity_web_dashboard"]
        new_scrape_configs = []
        for job in current_config.get("scrape_configs", []):
            if job.get("job_name") in system_jobs:
                new_scrape_configs.append(job)

        # Re-add missing default system jobs
        if not any(j.get("job_name") == "prometheus_engine" for j in new_scrape_configs):
            new_scrape_configs.insert(0, {
                "job_name": "prometheus_engine",
                "static_configs": [{"targets": ["localhost:9090"], "labels": {"location": "NOC_Prometheus_Server"}}]
            })
        if not any(j.get("job_name") == "antigravity_web_dashboard" for j in new_scrape_configs):
            new_scrape_configs.insert(1, {
                "job_name": "antigravity_web_dashboard",
                "metrics_path": "/metrics",
                "static_configs": [{"targets": ["127.0.0.1:5000"], "labels": {"location": "NOC_Flask_Dashboard"}}]
            })

        # Append newly imported job configs
        for job_name, static_list in targets_by_job.items():
            new_scrape_configs.append({
                "job_name": job_name,
                "static_configs": static_list
            })

        current_config["scrape_configs"] = new_scrape_configs

        # Write updated prometheus.yml
        with open(PROMETHEUS_CONFIG_PATH, "w", encoding="utf-8") as f:
            yaml.dump(current_config, f, default_flow_style=False, sort_keys=False)

        # Trigger HTTP POST to Prometheus Reload URL
        reload_status_str = "SUCCESS"
        try:
            reload_res = requests.post(PROMETHEUS_RELOAD_URL, timeout=5)
            if reload_res.status_code == 200:
                reload_status_str = "RELOAD_SUCCESS (HTTP 200)"
            else:
                reload_status_str = f"RELOAD_FAILED (HTTP {reload_res.status_code})"
        except Exception as rel_err:
            reload_status_str = f"RELOAD_EXCEPT ({str(rel_err)})"

        # Record audit log
        write_audit_log(file.filename, imported_count, reload_status_str)

        return jsonify({
            "status": "success",
            "message": f"Berhasil mengimpor {imported_count} IP Target ({len(targets_by_job)} Job Group) ke prometheus.yml. Status Auto-Reload: {reload_status_str}",
            "imported_count": imported_count,
            "reload_status": reload_status_str
        })

    except Exception as e:
        audit_logger.error(f"Error processing upload file '{file.filename}': {e}")
        return jsonify({"status": "error", "message": f"Gagal memproses file: {str(e)}"}), 500


if __name__ == "__main__":
    app.run(host=HOST, port=PORT, debug=True)
