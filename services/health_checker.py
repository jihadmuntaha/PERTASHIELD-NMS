import asyncio
import time
import logging
from datetime import datetime, timezone
from typing import Tuple, Optional, List, Any

import httpx
from sqlalchemy.orm import Session

# Safe import for APScheduler
try:
    # pyrefly: ignore [missing-import]
    from apscheduler.schedulers.asyncio import AsyncIOScheduler
    HAS_APSCHEDULER = True
except Exception:
    AsyncIOScheduler = None  # type: ignore
    HAS_APSCHEDULER = False

from database import SessionLocal
from models.monitoring import MonitoredService, IncidentLog
from services.whatsapp_service import send_problem_alert, send_recovery_alert

# Logger configuration
logger = logging.getLogger("HealthChecker")
if not logger.handlers:
    handler = logging.StreamHandler()
    formatter = logging.Formatter('[%(asctime)s] [%(levelname)s] [HealthChecker] %(message)s')
    handler.setFormatter(formatter)
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)

# Global background scheduler/task instances
_scheduler: Any = None
_bg_task: Optional[asyncio.Task] = None


async def check_single_service_health(
    target_url: str,
    expected_status_code: int = 200,
    timeout_seconds: float = 5.0
) -> Tuple[bool, Optional[int], float, Optional[str]]:
    """
    Melakukan HTTP Health Check ke target_url secara asynchronous menggunakan httpx.
    
    :return: Tuple (is_up: bool, status_code: Optional[int], response_time_ms: float, error_detail: Optional[str])
    """
    start_time = time.perf_counter()
    status_code = None
    error_detail = None

    try:
        async with httpx.AsyncClient(timeout=timeout_seconds, follow_redirects=True) as client:
            response = await client.get(target_url)
            elapsed_ms = (time.perf_counter() - start_time) * 1000.0
            status_code = response.status_code

            if status_code == expected_status_code:
                return True, status_code, elapsed_ms, None
            else:
                error_detail = f"HTTP Status {status_code} (Diharapkan: {expected_status_code})"
                return False, status_code, elapsed_ms, error_detail

    except httpx.TimeoutException:
        elapsed_ms = (time.perf_counter() - start_time) * 1000.0
        error_detail = f"Connection Timeout ({timeout_seconds}s)"
        return False, None, elapsed_ms, error_detail

    except httpx.RequestError as exc:
        elapsed_ms = (time.perf_counter() - start_time) * 1000.0
        error_detail = f"Network Connection Error: {str(exc)}"
        return False, None, elapsed_ms, error_detail

    except Exception as exc:
        elapsed_ms = (time.perf_counter() - start_time) * 1000.0
        error_detail = f"Unexpected Error: {str(exc)}"
        return False, None, elapsed_ms, error_detail


async def process_service_check(db: Session, service: MonitoredService):
    """
    Evaluasi kesehatan single service dan eksekusi logika State Change (Anti-Spam Alert).
    """
    is_up, status_code, response_time_ms, error_detail = await check_single_service_health(
        target_url=service.target_url,
        expected_status_code=service.expected_status_code,
        timeout_seconds=service.timeout_seconds
    )

    now_utc = datetime.now(timezone.utc)
    new_status = "UP" if is_up else "DOWN"
    previous_status = service.current_status

    # Update last check timestamp
    service.last_check_at = now_utc

    # 🟢 KONDISI 1: PROBLEM (UP/UNKNOWN -> DOWN)
    if new_status == "DOWN" and previous_status != "DOWN":
        logger.warning(f"🚨 [PROBLEM DETECTED] Service '{service.name}' ({service.target_url}) berubah ke DOWN! Error: {error_detail}")
        
        service.current_status = "DOWN"
        service.last_status_change_at = now_utc

        # Create Incident Log entry
        incident = IncidentLog(
            service_id=service.id,
            status="PROBLEM",
            error_message=error_detail or f"HTTP Status: {status_code}",
            response_time_ms=response_time_ms,
            notified_via_wa=False,
            created_at=now_utc
        )
        db.add(incident)
        db.commit()
        db.refresh(incident)

        # Trigger WhatsApp Alert
        wa_success = await send_problem_alert(
            service_name=service.name,
            target_url=service.target_url,
            error_detail=error_detail or f"Status Code: {status_code}"
        )

        if wa_success:
            incident.notified_via_wa = True
            db.commit()

    # 🟢 KONDISI 2: RECOVERY (DOWN -> UP)
    elif new_status == "UP" and previous_status == "DOWN":
        logger.info(f"✅ [RECOVERY DETECTED] Service '{service.name}' ({service.target_url}) pulih ke status UP! Latency: {response_time_ms:.1f}ms")

        service.current_status = "UP"
        service.last_status_change_at = now_utc

        # Create Incident Log entry
        incident = IncidentLog(
            service_id=service.id,
            status="RECOVERY",
            error_message=None,
            response_time_ms=response_time_ms,
            notified_via_wa=False,
            created_at=now_utc
        )
        db.add(incident)
        db.commit()
        db.refresh(incident)

        # Format recovery time
        recovery_time_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S WIB")

        # Trigger WhatsApp Alert
        wa_success = await send_recovery_alert(
            service_name=service.name,
            target_url=service.target_url,
            recovery_time=recovery_time_str
        )

        if wa_success:
            incident.notified_via_wa = True
            db.commit()

    # 🟢 KONDISI 3: STATUS TIDAK BERUBAH (UP->UP atau DOWN->DOWN)
    else:
        # Cukup update status jika tadinya UNKNOWN ke UP pada inisialisasi awal
        if previous_status == "UNKNOWN":
            service.current_status = new_status
            service.last_status_change_at = now_utc
            logger.info(f"ℹ️ [INITIAL CHECK] Service '{service.name}' status inisialisasi: {new_status}")
        else:
            logger.debug(f"Status '{service.name}' tetap {new_status} ({response_time_ms:.1f}ms). No alert needed.")
        
        db.commit()


async def run_monitoring_cycle():
    """
    Eksekusi 1 cycle polling pemantauan seluruh service yang aktif (is_active = True).
    """
    db = SessionLocal()
    try:
        active_services: List[MonitoredService] = db.query(MonitoredService).filter(MonitoredService.is_active == True).all()
        if not active_services:
            logger.info("Tidak ada target layanan aktif (is_active = True) untuk dipantau.")
            return

        logger.info(f"Memulai siklus pemantauan untuk {len(active_services)} target layanan...")
        
        # Run service checks concurrently
        tasks = [process_service_check(db, svc) for svc in active_services]
        await asyncio.gather(*tasks, return_exceptions=True)

        logger.info("Siklus pemantauan selesai.")
    except Exception as e:
        logger.error(f"Error pada run_monitoring_cycle: {e}")
    finally:
        db.close()


async def _asyncio_monitoring_loop(interval_seconds: int):
    """Fallback asyncio periodic loop handler."""
    logger.info(f"🚀 AsyncIO Fallback Loop Health Checker aktif (Interval: {interval_seconds}s).")
    while True:
        try:
            await run_monitoring_cycle()
        except asyncio.CancelledError:
            logger.info("AsyncIO Health Checker Loop dibatalkan.")
            break
        except Exception as e:
            logger.error(f"Loop Exception: {e}")
        await asyncio.sleep(interval_seconds)


def start_monitoring_scheduler(interval_seconds: int = 30):
    """
    Memulai background scheduler untuk menjalankan run_monitoring_cycle secara berkala.
    Menggunakan APScheduler jika tersedia, atau fallback ke AsyncIO Task Loop.
    """
    global _scheduler, _bg_task

    if HAS_APSCHEDULER and AsyncIOScheduler is not None:
        if _scheduler is not None and getattr(_scheduler, "running", False):
            logger.warning("APScheduler monitoring sudah berjalan.")
            return _scheduler

        _scheduler = AsyncIOScheduler()
        _scheduler.add_job(
            run_monitoring_cycle,
            'interval',
            seconds=interval_seconds,
            id='pertamina_health_check_job',
            replace_existing=True
        )
        _scheduler.start()
        logger.info(f"🚀 Background APScheduler Health Checker aktif (Interval: {interval_seconds}s).")
        return _scheduler
    else:
        if _bg_task is not None and not _bg_task.done():
            logger.warning("AsyncIO Health Checker Task sudah berjalan.")
            return _bg_task

        try:
            loop = asyncio.get_running_loop()
            _bg_task = loop.create_task(_asyncio_monitoring_loop(interval_seconds))
        except RuntimeError:
            _bg_task = asyncio.create_task(_asyncio_monitoring_loop(interval_seconds))

        return _bg_task


def stop_monitoring_scheduler():
    """
    Menghentikan background scheduler/task jika sedang berjalan.
    """
    global _scheduler, _bg_task

    if _scheduler is not None and getattr(_scheduler, "running", False):
        _scheduler.shutdown(wait=False)
        logger.info("APScheduler Health Checker dihentikan.")
        _scheduler = None

    if _bg_task is not None and not _bg_task.done():
        _bg_task.cancel()
        logger.info("AsyncIO Health Checker Task dibatalkan.")
        _bg_task = None


def start_monitoring_thread(interval_seconds: int = 15):
    """
    Memulai background daemon thread untuk mengeksekusi run_monitoring_cycle secara berkala.
    Cocok untuk integrasi dengan aplikasi Flask / WSGI server.
    """
    import threading

    def _thread_worker():
        logger.info(f"🚀 Background Health Checker Thread aktif (Interval: {interval_seconds}s).")
        while True:
            try:
                asyncio.run(run_monitoring_cycle())
            except Exception as e:
                logger.error(f"Error pada thread monitoring cycle: {e}")
            time.sleep(interval_seconds)

    t = threading.Thread(target=_thread_worker, daemon=True)
    t.start()
    return t
