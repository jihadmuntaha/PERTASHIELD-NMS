import os
import time
import json
import logging
from logging.handlers import RotatingFileHandler
from datetime import datetime
import requests

from config import (
    PROMETHEUS_URL,
    TELEGRAM_BOT_TOKEN,
    TELEGRAM_CHAT_ID,
    LOG_FOLDER,
    INCIDENT_LOG_PATH
)

# Setup internal logging to logs/alert_engine.log and console
log_file_path = os.path.join(LOG_FOLDER, "alert_engine.log")
logger = logging.getLogger("AlertEngine")
logger.setLevel(logging.INFO)

# Formatter
formatter = logging.Formatter('[%(asctime)s] [%(levelname)s] %(message)s')

# File handler
file_handler = RotatingFileHandler(log_file_path, maxBytes=5*1024*1024, backupCount=3, encoding='utf-8')
file_handler.setFormatter(formatter)
logger.addHandler(file_handler)

# Console handler
console_handler = logging.StreamHandler()
console_handler.setFormatter(formatter)
logger.addHandler(console_handler)

# Memory state dictionary to track device status across checks
# Key: instance (IP/Hostname), Value: status (1=UP, 0=DOWN)
last_states = {}
device_states = last_states  # Alias for compatibility
prometheus_online_state = True


def load_incidents():
    """Membaca daftar insiden dari file JSON persistent."""
    if os.path.exists(INCIDENT_LOG_PATH):
        try:
            with open(INCIDENT_LOG_PATH, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            logger.error(f"Gagal membaca incidents.json: {e}")
            return []
    return []


def save_incidents(incidents):
    """Menyimpan daftar insiden ke file JSON persistent."""
    try:
        with open(INCIDENT_LOG_PATH, "w", encoding="utf-8") as f:
            json.dump(incidents, f, indent=2, ensure_ascii=False)
    except Exception as e:
        logger.error(f"Gagal menyimpan incidents.json: {e}")


def record_incident_start(instance: str, job: str, location: str):
    """Mencatat awal mula terjadi gangguan (DOWN) ke riwayat insiden."""
    incidents = load_incidents()
    # Cek apakah sudah ada insiden ONGOING untuk perangkat ini
    for inc in incidents:
        if inc.get("ip_address") == instance and inc.get("status") == "ONGOING":
            return  # Sudah tercatat aktif

    current_time_str = time.strftime('%Y-%m-%d %H:%M:%S')
    new_inc = {
        "id": f"INC-{int(time.time())}-{len(incidents)+1}",
        "ip_address": instance,
        "job_name": job,
        "location": location,
        "start_time": current_time_str,
        "end_time": None,
        "duration_seconds": 0,
        "duration_str": "ONGOING",
        "status": "ONGOING"
    }
    incidents.insert(0, new_inc)  # Paling baru di atas
    save_incidents(incidents)
    logger.info(f"Recorded incident start: {new_inc['id']} for {instance} ({job})")


def record_incident_end(instance: str):
    """Mencatat pemulihan gangguan (UP) dan menghitung durasi total downtime."""
    incidents = load_incidents()
    updated = False
    now = datetime.now()
    now_str = now.strftime('%Y-%m-%d %H:%M:%S')

    for inc in incidents:
        if inc.get("ip_address") == instance and inc.get("status") == "ONGOING":
            start_str = inc.get("start_time")
            inc["end_time"] = now_str
            inc["status"] = "RESOLVED"
            
            try:
                start_dt = datetime.strptime(start_str, '%Y-%m-%d %H:%M:%S')
                duration_sec = int((now - start_dt).total_seconds())
            except Exception:
                duration_sec = 0

            inc["duration_seconds"] = duration_sec

            # Format human readable duration (e.g. 2d 4h 15m 30s)
            mins, secs = divmod(duration_sec, 60)
            hours, mins = divmod(mins, 60)
            days, hours = divmod(hours, 24)

            dur_parts = []
            if days > 0: dur_parts.append(f"{days}d")
            if hours > 0: dur_parts.append(f"{hours}h")
            if mins > 0: dur_parts.append(f"{mins}m")
            dur_parts.append(f"{secs}s")

            inc["duration_str"] = " ".join(dur_parts)
            updated = True
            logger.info(f"Resolved incident {inc.get('id')} for {instance}. Duration: {inc['duration_str']}")

    if updated:
        save_incidents(incidents)


def send_telegram_alert(message: str):
    """Fungsi enterprise untuk mengirim notifikasi Markdown ke Telegram Bot."""
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        logger.warning("Telegram Bot Token atau Chat ID belum dikonfigurasi.")
        return

    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id": TELEGRAM_CHAT_ID,
        "text": message,
        "parse_mode": "Markdown",
        "disable_web_page_preview": True
    }
    
    try:
        response = requests.post(url, json=payload, timeout=8)
        if response.status_code == 200:
            logger.info("Notifikasi Telegram berhasil terkirim.")
        else:
            logger.error(f"Gagal mengirim notifikasi Telegram (HTTP {response.status_code}): {response.text}")
    except Exception as e:
        logger.error(f"Exception terjadi saat menghubungi Telegram API: {e}")


def send_prometheus_offline_alert(current_time_str: str):
    """Mengirim alert darurat ke Telegram bahwa Server Prometheus Terputus/Mati dan menandai seluruh device UP menjadi DOWN."""
    global device_states
    msg = (
        f"*[PERTASHIELD-NMS ALERT] Prometheus Server Offline!*\n"
        f"━━━━━━━━━━━━━━━━━━━━━━\n"
        f"⚠️ *Status:* SERVER PROMETHEUS MATI / UNREACHABLE\n"
        f"🖥️ *Detail:* Layanan pemantauan utama terputus. Seluruh target jaringan ditandai DOWN!\n"
        f"⏰ *Waktu:* `{current_time_str}`"
    )
    logger.error("[CRITICAL ALERT] Sending Prometheus Server Offline Alert to Telegram.")
    send_telegram_alert(msg)

    # Transisi semua perangkat yang tadinya UP menjadi DOWN & catat insiden
    for instance, status in list(device_states.items()):
        if status == 1:
            device_states[instance] = 0
            record_incident_start(instance, "prometheus_system", "Pertamina NOC")
            dev_msg = (
                f"*[PERTASHIELD-NMS ALERT]*\n"
                f"━━━━━━━━━━━━━━━━━━━━━━\n"
                f"🖥️ *Target IP:* `{instance}`\n"
                f"❌ *Status:* DOWN (Koneksi Pemantauan Terputus)\n"
                f"⏰ *Waktu:* `{current_time_str}`"
            )
            send_telegram_alert(dev_msg)


def check_prometheus():
    """Melakukan polling ke Prometheus API dan memproses logika notifikasi Telegram + Incident History."""
    global last_states, device_states, prometheus_online_state
    current_time = time.strftime('%Y-%m-%d %H:%M:%S')
    
    try:
        response = requests.get(
            PROMETHEUS_URL,
            params={"query": "up"},
            timeout=5
        )
        
        if response.status_code != 200:
            logger.warning(f"Prometheus API mengembalikan HTTP Status: {response.status_code}")
            if prometheus_online_state:
                prometheus_online_state = False
                send_prometheus_offline_alert(current_time)
            return

        data = response.json()
        if data.get("status") != "success":
            logger.warning(f"Respon Prometheus tidak sukses: {data.get('status')}")
            return

        # Jika sebelumnya Prometheus offline, kirim alert recovery bahwa Prometheus Server online kembali
        if not prometheus_online_state:
            prometheus_online_state = True
            msg = (
                f"✅ *[PERTASHIELD-NMS RECOVERY]*\n"
                f"━━━━━━━━━━━━━━━━━━━━━━\n"
                f"🟢 *Status:* Prometheus Engine Service Active\n"
                f"🖥️ *Detail:* Pemantauan jaringan Pertamina pulih & beroperasi normal.\n"
                f"⏰ *Waktu:* `{current_time}`"
            )
            logger.info("[RECOVERY] Prometheus Engine Server is online again.")
            send_telegram_alert(msg)

        results = data.get("data", {}).get("result", [])

        for item in results:
            metric = item.get("metric", {})
            raw_val = item.get("value", [None, "0"])[1]
            try:
                value = int(float(raw_val))
            except (ValueError, TypeError):
                value = 0

            instance = metric.get("instance", "Unknown Target")
            job = metric.get("job", "Unknown Job")
            location = metric.get("location", metric.get("regional", "Pertamina Network"))

            # DETEKSI AWAL: Saat service pertama kali dijalankan & target bernilai DOWN (0)
            if instance not in last_states:
                last_states[instance] = value
                if value == 0:
                    record_incident_start(instance, job, location)
                    msg = (
                        f"*[PERTASHIELD-NMS ALERT]*\n"
                        f"━━━━━━━━━━━━━━━━━━━━━━\n"
                        f"🖥️ *Target IP:* `{instance}`\n"
                        f"🏷️ *Job Group:* `{job}`\n"
                        f"📍 *Lokasi:* `{location}`\n"
                        f"⚠️ *Status:* DOWN (Terputus saat Service Inisialisasi)\n"
                        f"⏰ *Waktu:* `{current_time}`"
                    )
                    logger.warning(f"[INITIAL DOWN] Perangkat {instance} terdeteksi DOWN pada inisialisasi.")
                    send_telegram_alert(msg)
                continue

            previous_status = last_states[instance]

            # Transition 1 -> 0 (ALERT: UP -> DOWN)
            if previous_status == 1 and value == 0:
                record_incident_start(instance, job, location)
                msg = (
                    f"*[PERTASHIELD-NMS ALERT]*\n"
                    f"━━━━━━━━━━━━━━━━━━━━━━\n"
                    f"🖥️ *Target IP:* `{instance}`\n"
                    f"🏷️ *Job Group:* `{job}`\n"
                    f"📍 *Lokasi:* `{location}`\n"
                    f"❌ *Status:* DOWN / Terputus\n"
                    f"⏰ *Waktu:* `{current_time}`"
                )
                logger.warning(f"[ALERT NETWORK DOWN] {instance} ({job}) berubah dari UP ke DOWN!")
                send_telegram_alert(msg)

            # Transition 0 -> 1 (RECOVERY: DOWN -> UP)
            elif previous_status == 0 and value == 1:
                record_incident_end(instance)
                msg = (
                    f"✅ *[PERTASHIELD-NMS RECOVERY]*\n"
                    f"━━━━━━━━━━━━━━━━━━━━━━\n"
                    f"🖥️ *Target IP:* `{instance}`\n"
                    f"🏷️ *Job Group:* `{job}`\n"
                    f"📍 *Lokasi:* `{location}`\n"
                    f"🟢 *Status:* UP / Normal Kembali\n"
                    f"⏰ *Waktu:* `{current_time}`"
                )
                logger.info(f"[RECOVERY NETWORK] {instance} ({job}) pulih kembali ke status UP!")
                send_telegram_alert(msg)

            # Update status tersimpan
            last_states[instance] = value

    except requests.exceptions.RequestException as e:
        logger.error(f"Prometheus Engine offline/restart atau tidak dapat dijangkau: {e}")
        if prometheus_online_state:
            prometheus_online_state = False
            send_prometheus_offline_alert(current_time)
    except Exception as e:
        logger.error(f"Unexpected error pada check_prometheus: {e}")


def main():
    logger.info("=" * 60)
    logger.info("🚀 Antigravity Pertamina Alerting & Incident Tracker Engine Service Started")
    logger.info(f"Connecting to Prometheus: {PROMETHEUS_URL}")
    logger.info("=" * 60)

    # Kirim notifikasi startup service ke Telegram
    startup_msg = (
        "*PERTASHIELD-NMS Monitoring Service Online*\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n"
        "Status: Active & Monitoring Target Network.\n"
        f"Waktu Boot: `{time.strftime('%Y-%m-%d %H:%M:%S')}`"
    )
    send_telegram_alert(startup_msg)

    while True:
        try:
            check_prometheus()
        except Exception as e:
            logger.error(f"Loop Exception Handled: {e}")
        time.sleep(30)  # Pengecekan dilakukan setiap 30 detik sekali


if __name__ == "__main__":
    main()