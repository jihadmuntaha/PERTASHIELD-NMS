import asyncio
import os
import sys
from datetime import datetime
from dotenv import load_dotenv

# Ensure environment variables are loaded from .env file
load_dotenv()

# Set console output encoding to UTF-8 for Windows compatibility
if hasattr(sys.stdout, 'reconfigure'):
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except Exception:
        pass

# Import helper functions from whatsapp_service module
from services.whatsapp_service import (
    send_problem_alert,
    send_recovery_alert,
    get_fonnte_config
)


async def run_unit_tests():
    print("=" * 65)
    print(" 🚀 PERTAMINA SHIELD - WHATSAPP NOTIFIER UNIT TEST (FONNTE API)")
    print("=" * 65)

    token, target = get_fonnte_config()
    masked_token = f"{token[:6]}...{token[-4:]}" if len(token) > 10 else (token or "BELUM DIISI")
    print(f"🔑 FONNTE_TOKEN          : {masked_token}")
    print(f"📱 WHATSAPP_TARGET_NUMBER: {target or 'BELUM DIISI'}")
    print("-" * 65)

    if not token or token == "your_fonnte_token_here":
        print("⚠️ PERINGATAN: FONNTE_TOKEN di file .env masih menggunakan placeholder.")
        print("💡 Masukkan token Fonnte asli Anda pada file .env untuk benar-benar terhubung ke WhatsApp.")
        print("-" * 65)

    # 1. Test Problem Alert
    print("\n[TEST 1] Mengirim Pesan Tes Problem Alert (🚨)...")
    service_name = "Pertamina Kilang Balongan Server #1"
    target_url = "http://10.20.45.12:8080/health"
    error_detail = "503 Service Unavailable (High Latency)"

    problem_result = await send_problem_alert(
        service_name=service_name,
        target_url=target_url,
        error_detail=error_detail
    )

    if problem_result:
        print("✅ [TEST 1 RESULT] Problem alert berhasil terkirim ke WhatsApp!")
    else:
        print("❌ [TEST 1 RESULT] Problem alert gagal terkirim (Cek log di atas).")

    await asyncio.sleep(2)  # Short delay between tests

    # 2. Test Recovery Alert
    print("\n[TEST 2] Mengirim Pesan Tes Recovery Alert (✅)...")
    recovery_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S WIB")

    recovery_result = await send_recovery_alert(
        service_name=service_name,
        target_url=target_url,
        recovery_time=recovery_time
    )

    if recovery_result:
        print("✅ [TEST 2 RESULT] Recovery alert berhasil terkirim ke WhatsApp!")
    else:
        print("❌ [TEST 2 RESULT] Recovery alert gagal terkirim (Cek log di atas).")

    print("\n" + "=" * 65)
    if problem_result and recovery_result:
        print("🎉 SELAMAT! Seluruh pengujian WhatsApp Notifier Fonnte BERHASIL!")
    else:
        print("ℹ️ Pengujian selesai. Untuk pengiriman nyata, pastikan FONNTE_TOKEN & WHATSAPP_TARGET_NUMBER valid.")
    print("=" * 65)


if __name__ == "__main__":
    asyncio.run(run_unit_tests())
