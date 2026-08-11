# Antigravity Pertamina Network Monitor (Enterprise Windows Server Release)

Sistem Monitoring Jaringan Enterprise berbasis Python & Prometheus yang siap dideploy secara *Production-Ready* pada lingkungan **Windows Server 2019 / 2022** milik PT Pertamina (Persero).

---

## 📐 Arsitektur & Komponen Utama

```
project_monitoring/
│
├── app.py                      # Flask Application API & Excel Target Importer
├── waitress_server.py          # WSGI Production Server untuk Windows Server Environment
├── alert_engine.py             # Background Monitoring Engine & Notifikasi Telegram
├── prometheus.yml              # Prometheus Scrape & Target Configuration
├── config.py                   # Centralized Environment Configuration & Directory Init
├── .env.example                # Template Environment Variables (Token, Port, Path)
├── uploads/                    # Directory upload sementara untuk Excel/CSV (Auto-created)
├── logs/                       # Production Audit & System Logs (Auto-created)
│   ├── alert_engine.log        # Log aktivitas deteksi & notifikasi Telegram
│   └── audit.log               # Audit log pengunggahan file target IP
├── templates/
│   └── index.html              # Modern Enterprise Dark NOC Dashboard UI
└── requirements.txt            # Python Enterprise Dependencies
```

---

## 🛠️ Prasyarat (Prerequisites) pada Windows Server

1. **Python 3.10+ (x64)** terinstall pada Windows Server. Pastikan opsi *"Add Python to PATH"* dicentang saat instalasi.
2. **Prometheus v2.x (Windows x64 Binary)**.
3. **NSSM (Non-Sucking Service Manager)** untuk meregistrasikan script Python & Prometheus sebagai Windows Services otomatis.

---

## 🚀 Panduan Deployment pada Windows Server

### Langkah 1: Persiapan Environment Python

1. Buka PowerShell / Command Prompt sebagai **Administrator** di folder project `C:\Users\Admin\Desktop\project_monitoring`.
2. Buat dan aktifkan Virtual Environment (Virtualenv):
   ```powershell
   python -m venv venv
   .\venv\Scripts\activate
   ```
3. Install semua dependensi Python:
   ```powershell
   pip install -r requirements.txt
   ```
4. Salin file `.env.example` menjadi `.env` lalu sesuaikan konfigurasi Token Telegram & Port jika diperlukan:
   ```powershell
   copy .env.example .env
   ```

---

### Langkah 2: Menjalankan Prometheus dengan Service Reload Enabled

Agar Prometheus dapat menerima instruksi pembaruan target IP secara otomatis dari tombol upload Dashboard NOC, Prometheus **wajib** dijalankan dengan flag `--web.enable-lifecycle`.

1. Unduh Prometheus x64 Windows dari `https://prometheus.io/download/` dan ekstraks ke folder `C:\Prometheus\`.
2. Salin atau arahkan file `prometheus.yml` dari folder project ini ke `C:\Prometheus\prometheus.yml`.
3. Buka PowerShell Admin dan jalankan perintah NSSM untuk memasang **Service 1: Prometheus**:
   ```powershell
   nssm install PrometheusService "C:\Prometheus\prometheus.exe" "--config.file=C:\Users\Admin\Desktop\project_monitoring\prometheus.yml --web.enable-lifecycle"
   nssm set PrometheusService AppDirectory "C:\Prometheus"
   nssm set PrometheusService Start SERVICE_AUTO_START
   nssm start PrometheusService
   ```

---

### Langkah 3: Registrasi Waitress WSGI Web Server sebagai Windows Service

Web server dashboard NOC menggunakan Waitress WSGI agar stabil di lingkungan multi-threaded Windows Server.

Jalankan perintah PowerShell Admin berikut untuk memasang **Service 2: WaitressWebServer**:

```powershell
# Path ke python executable di virtualenv
$PythonExec = "C:\Users\Admin\Desktop\project_monitoring\venv\Scripts\python.exe"
$AppDir = "C:\Users\Admin\Desktop\project_monitoring"

nssm install WaitressWebServer "$PythonExec" "$AppDir\waitress_server.py"
nssm set WaitressWebServer AppDirectory "$AppDir"
nssm set WaitressWebServer Start SERVICE_AUTO_START
nssm start WaitressWebServer
```

---

### Langkah 4: Registrasi Monitoring & Telegram Alert Engine sebagai Windows Service

Background Worker memantau Prometheus API setiap 5 detik dan mengirimkan notifikasi Telegram secara real-time.

Jalankan perintah PowerShell Admin berikut untuk memasang **Service 3: AlertEngineService**:

```powershell
$PythonExec = "C:\Users\Admin\Desktop\project_monitoring\venv\Scripts\python.exe"
$AppDir = "C:\Users\Admin\Desktop\project_monitoring"

nssm install AlertEngineService "$PythonExec" "$AppDir\alert_engine.py"
nssm set AlertEngineService AppDirectory "$AppDir"
nssm set AlertEngineService Start SERVICE_AUTO_START
nssm start AlertEngineService
```

---

## 🔍 Verifikasi Status Services

Gunakan Service Manager Windows (`services.msc`) atau PowerShell untuk memastikan ketiga service berjalan dengan status `Running`:

```powershell
Get-Service PrometheusService, WaitressWebServer, AlertEngineService
```

Buka Browser dan akses NOC Control Center Dashboard pada:
`http://localhost:5000` atau `http://<IP-SERVER-PERTAMINA>:5000`

---

## 📊 Fitur Utama Dashboard NOC & Flow Notifikasi

1. **Live Summary KPI Cards**: Menampilkan jumlah Total Devices, Devices Online (UP), dan Devices Offline (DOWN).
2. **Auto Target Reload (Excel/CSV)**:
   - Format File: Excel (`.xlsx`, `.xls`) atau CSV (`.csv`).
   - Header Wajib: `IP_ADDRESS` (Header Opsional: `JOB_NAME`, `LOCATION`).
   - Pengunggahan file otomatis meregenerasi `prometheus.yml`, mempertahankan job internal `prometheus`, lalu memicu HTTP POST `http://127.0.0.1:9090/-/reload`.
   - Jejak audit tersimpan otomatis pada file `logs/audit.log`.
3. **Notifikasi Telegram Presisi**:
   - `🚨 [DETEKSI AWAL] Perangkat Down`: Notifikasi pertama kali saat service start jika ada perangkat DOWN.
   - `🚨 [ALERT] Network Interrupted`: Terpemicu saat status perangkat berubah dari `UP (1)` ke `DOWN (0)`.
   - `✅ [RECOVERY] Network Restored`: Terpemicu saat status perangkat pulih dari `DOWN (0)` kembali ke `UP (1)`.
