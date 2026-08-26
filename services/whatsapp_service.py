import os
import asyncio
import logging
from datetime import datetime
import httpx
import requests
from dotenv import load_dotenv

# Ensure .env is loaded
load_dotenv()

# Logger configuration for WhatsApp service
logger = logging.getLogger("WhatsAppService")
if not logger.handlers:
    handler = logging.StreamHandler()
    formatter = logging.Formatter('[%(asctime)s] [%(levelname)s] [WhatsAppService] %(message)s')
    handler.setFormatter(formatter)
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)

FONNTE_API_URL = "https://api.fonnte.com/send"


def get_fonnte_config():
    """Retrieve Fonnte API Token and Target WhatsApp Number from environment variables."""
    token = os.getenv("FONNTE_TOKEN", "").strip()
    target = os.getenv("WHATSAPP_TARGET_NUMBER", "").strip()
    return token, target


def check_whatsapp_gateway_health() -> bool:
    """
    Memeriksa kesehatan koneksi Fonnte WhatsApp API Gateway & konfigurasi Token.
    Returns True jika token terkonfigurasi dan server Fonnte dapat terjangkau.
    """
    token, target = get_fonnte_config()
    if not token or token == "your_fonnte_token_here" or not target:
        return False

    try:
        # Pengecekan jaringan/server Fonnte
        res = requests.get("https://api.fonnte.com/", timeout=4)
        return res.status_code in [200, 404, 405]
    except Exception as e:
        logger.warning(f"Health check Fonnte WhatsApp Gateway gagal: {e}")
        return False


async def send_whatsapp_message(message: str, target_number: str = None) -> bool:
    """
    Kirim pesan WhatsApp menggunakan API Gateway Fonnte secara asynchronous via httpx.
    
    :param message: Isi pesan yang akan dikirim.
    :param target_number: Nomor WhatsApp tujuan (opsional, fallback ke WHATSAPP_TARGET_NUMBER env).
    :return: True jika berhasil terkirim, False jika gagal.
    """
    token, env_target = get_fonnte_config()
    recipient = target_number or env_target

    if not token or token == "your_fonnte_token_here":
        logger.warning("Peringatan: FONNTE_TOKEN belum dikonfigurasi di environment variable.")
        return False

    if not recipient:
        logger.warning("Peringatan: WHATSAPP_TARGET_NUMBER belum dikonfigurasi.")
        return False

    headers = {
        "Authorization": token
    }

    payload = {
        "target": recipient,
        "message": message
    }

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.post(FONNTE_API_URL, headers=headers, data=payload)

            if response.status_code == 200:
                res_data = response.json()
                if res_data.get("status") is True or res_data.get("status") == "true":
                    logger.info(f"Pesan WhatsApp berhasil dikirim ke {recipient}.")
                    return True
                else:
                    logger.error(f"Fonnte API merespons error: {res_data}")
                    return False
            else:
                logger.error(f"Gagal mengirim pesan WhatsApp (HTTP {response.status_code}): {response.text}")
                return False

    except httpx.TimeoutException:
        logger.error("Timeout terjadi saat menghubungi Fonnte API Gateway (https://api.fonnte.com/send).")
        return False
    except httpx.HTTPError as exc:
        logger.error(f"HTTP Exception terjadi saat menghubungi Fonnte API: {exc}")
        return False
    except Exception as exc:
        logger.error(f"Kesalahan tidak terduga saat mengirim WhatsApp: {exc}")
        return False


async def send_problem_alert(service_name: str, target_url: str, error_detail: str) -> bool:
    """
    Mengirimkan notifikasi insiden/masalah ke WhatsApp dengan icon 🚨 merah.
    """
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S WIB")

    message = (
        f"🚨 *[PERTAMINA SHIELD ALERT]* 🚨\n"
        f"━━━━━━━━━━━━━━━━━━━━━━\n"
        f"📌 *Layanan:* {service_name}\n"
        f"🌐 *Target URL/IP:* {target_url}\n"
        f"⚠️ *Detail Error:* {error_detail}\n"
        f"⏰ *Waktu Insiden:* {timestamp}\n"
        f"━━━━━━━━━━━━━━━━━━━━━━\n"
        f"🔔 *Tindakan:* Harap segera dilakukan pengecekan pada sistem!"
    )

    return await send_whatsapp_message(message)


async def send_recovery_alert(service_name: str, target_url: str, recovery_time: str) -> bool:
    """
    Mengirimkan notifikasi pemulihan/recovery ke WhatsApp dengan icon ✅ hijau.
    """
    message = (
        f"✅ *[PERTAMINA SHIELD RECOVERY]* ✅\n"
        f"━━━━━━━━━━━━━━━━━━━━━━\n"
        f"📌 *Layanan:* {service_name}\n"
        f"🌐 *Target URL/IP:* {target_url}\n"
        f"🟢 *Status:* PULIH / ONLINE\n"
        f"⏰ *Waktu Pemulihan:* {recovery_time}\n"
        f"━━━━━━━━━━━━━━━━━━━━━━\n"
        f"🎉 *Keterangan:* Layanan telah beroperasi secara normal kembali."
    )

    return await send_whatsapp_message(message)


# Synchronous Helper Functions untuk pemanggilan dari modul/thread sinkron (seperti alert_engine.py)

def send_whatsapp_message_sync(message: str, target_number: str = None) -> bool:
    """Synchronous wrapper untuk send_whatsapp_message."""
    try:
        return asyncio.run(send_whatsapp_message(message, target_number))
    except Exception as e:
        logger.error(f"Gagal menjalankan send_whatsapp_message_sync: {e}")
        return False


def send_problem_alert_sync(service_name: str, target_url: str, error_detail: str) -> bool:
    """Synchronous wrapper untuk send_problem_alert."""
    try:
        return asyncio.run(send_problem_alert(service_name, target_url, error_detail))
    except Exception as e:
        logger.error(f"Gagal menjalankan send_problem_alert_sync: {e}")
        return False


def send_recovery_alert_sync(service_name: str, target_url: str, recovery_time: str) -> bool:
    """Synchronous wrapper untuk send_recovery_alert."""
    try:
        return asyncio.run(send_recovery_alert(service_name, target_url, recovery_time))
    except Exception as e:
        logger.error(f"Gagal menjalankan send_recovery_alert_sync: {e}")
        return False
