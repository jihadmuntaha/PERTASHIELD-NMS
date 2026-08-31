import io
import re
from typing import List, Optional
import pandas as pd
from fastapi import APIRouter, Depends, HTTPException, Query, File, UploadFile, status
from fastapi.responses import Response
from sqlalchemy.orm import Session
from sqlalchemy import func

from database import get_db
from models.monitoring import MonitoredService, IncidentLog
from schemas.monitoring import (
    ServiceCreate,
    ServiceUpdate,
    ServiceResponse,
    IncidentLogResponse,
    MonitoringStatsResponse
)

router = APIRouter(
    prefix="/api/v1",
    tags=["Monitoring"]
)


def _enrich_service_response(db: Session, service: MonitoredService) -> ServiceResponse:
    """Helper function to convert MonitoredService DB model into ServiceResponse schema with last response_time_ms."""
    # Find latest response_time_ms from incident_logs if available
    latest_log = db.query(IncidentLog)\
        .filter(IncidentLog.service_id == service.id)\
        .filter(IncidentLog.response_time_ms.isnot(None))\
        .order_by(IncidentLog.created_at.desc())\
        .first()

    last_latency = latest_log.response_time_ms if latest_log else None

    # Construct ServiceResponse
    return ServiceResponse(
        id=service.id,
        name=service.name,
        target_url=service.target_url,
        check_type=service.check_type,
        interval_seconds=service.interval_seconds,
        expected_status_code=service.expected_status_code,
        timeout_seconds=service.timeout_seconds,
        is_active=service.is_active,
        current_status=service.current_status,
        last_check_at=service.last_check_at,
        last_status_change_at=service.last_status_change_at,
        group_name=getattr(service, 'group_name', 'General') or 'General',
        is_maintenance=getattr(service, 'is_maintenance', False) or False,
        maintenance_until=getattr(service, 'maintenance_until', None),
        consecutive_failures=getattr(service, 'consecutive_failures', 0) or 0,
        max_retries=getattr(service, 'max_retries', 3) or 3,
        last_response_time_ms=last_latency
    )


@router.post(
    "/services",
    response_model=ServiceResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Menambahkan target endpoint baru ke database"
)
def create_service(
    service_in: ServiceCreate,
    db: Session = Depends(get_db)
):
    """
    Menambahkan target endpoint monitoring baru ke dalam database `monitored_services`.
    """
    if not service_in.name.strip():
        raise HTTPException(status_code=400, detail="Nama service tidak boleh kosong.")
    if not service_in.target_url.strip():
        raise HTTPException(status_code=400, detail="Target URL tidak boleh kosong.")

    # Prevent duplicate target_url if desired or log warning
    new_service = MonitoredService(
        name=service_in.name.strip(),
        target_url=service_in.target_url.strip(),
        check_type=service_in.check_type,
        interval_seconds=service_in.interval_seconds,
        expected_status_code=service_in.expected_status_code,
        timeout_seconds=service_in.timeout_seconds,
        is_active=service_in.is_active,
        current_status="UNKNOWN",
        group_name=service_in.group_name,
        is_maintenance=service_in.is_maintenance,
        maintenance_until=service_in.maintenance_until,
        max_retries=service_in.max_retries,
        consecutive_failures=0
    )

    db.add(new_service)
    db.commit()
    db.refresh(new_service)

    return _enrich_service_response(db, new_service)


@router.get(
    "/services",
    response_model=List[ServiceResponse],
    summary="Mengambil daftar seluruh target monitoring beserta status terkini"
)
def get_services(
    status_filter: Optional[str] = Query(None, alias="status", description="Filter berdasarkan status (UP/DOWN/UNKNOWN)"),
    active_only: Optional[bool] = Query(None, description="Filter hanya target yang aktif (is_active=True)"),
    search: Optional[str] = Query(None, description="Pencarian nama service atau target URL"),
    db: Session = Depends(get_db)
):
    """
    Mengambil daftar seluruh target monitoring beserta status terkini (`UP`, `DOWN`, `UNKNOWN`),
    latensi terakhir (`response_time_ms`), dan timestamp pengecekan (`last_check_at`).
    """
    query = db.query(MonitoredService)

    if status_filter:
        query = query.filter(MonitoredService.current_status == status_filter.upper())
    if active_only is not None:
        query = query.filter(MonitoredService.is_active == active_only)
    if search:
        search_pattern = f"%{search.strip()}%"
        query = query.filter(
            (MonitoredService.name.ilike(search_pattern)) |
            (MonitoredService.target_url.ilike(search_pattern))
        )

    services = query.order_by(MonitoredService.id.asc()).all()
    return [_enrich_service_response(db, svc) for svc in services]


@router.get(
    "/services/template",
    summary="Download template CSV untuk bulk import target monitoring"
)
def download_import_template():
    """
    Mengembalikan file template CSV standar yang siap diisi untuk impor massal target monitoring.
    """
    csv_content = (
        "name,target_url,check_type,interval_seconds,expected_status_code,timeout_seconds\n"
        "Pertamina Core API Gateway,http://10.10.1.1:8000/health,HTTP,30,200,3.0\n"
        "Pertamina Kilang Balongan Server #1,http://10.20.45.12:8080/metrics,HTTP,60,200,5.0\n"
        "Pertamina WiFi HQ,https://httpbin.org/status/200,HTTP,15,200,5.0\n"
    )
    return Response(
        content=csv_content,
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=monitored_services_template.csv"}
    )


@router.post(
    "/services/import",
    summary="Bulk import target monitoring dari file CSV atau Excel (.xlsx)"
)
async def import_services(
    file: UploadFile = File(...),
    db: Session = Depends(get_db)
):
    """
    Bulk import target monitoring dari file CSV atau Excel (.xlsx/.xls).
    Mendukung fleksibilitas penamaan header kolom dan validasi URL otomatis.
    """
    filename = (file.filename or "").lower()
    if not (filename.endswith(".csv") or filename.endswith(".xlsx") or filename.endswith(".xls")):
        raise HTTPException(
            status_code=400,
            detail="Format file tidak didukung. Harap upload file berekstensi .csv atau .xlsx / .xls"
        )

    try:
        contents = await file.read()
        if not contents:
            raise HTTPException(status_code=400, detail="File yang di-upload kosong.")

        if filename.endswith(".csv"):
            try:
                df = pd.read_csv(io.BytesIO(contents))
            except Exception:
                df = pd.read_csv(io.StringIO(contents.decode('utf-8-sig', errors='ignore')))
        else:
            df = pd.read_excel(io.BytesIO(contents))

    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Gagal membaca file '{file.filename}': {str(e)}")

    if df.empty:
        raise HTTPException(status_code=400, detail="File tidak berisi baris data.")

    # Normalize column names for ultra-flexible matching (stripping spaces/underscores/hyphens)
    columns_map = {re.sub(r'[\s_\-]+', '', str(col).lower()): col for col in df.columns}

    # Helper function to find matching column
    def find_col(candidates):
        for cand in candidates:
            norm_cand = re.sub(r'[\s_\-]+', '', cand.lower())
            if norm_cand in columns_map:
                return columns_map[norm_cand]
        return None

    name_col = find_col(["name", "nama", "service_name", "nama_service", "target_name", "nama_layanan", "layanan"])
    url_col = find_col(["target_url", "url", "ip_address", "ip", "target", "endpoint", "host"])

    if not name_col or not url_col:
        raise HTTPException(
            status_code=400,
            detail=f"Header kolom wajib tidak ditemukan. Wajib ada kolom nama (contoh: 'name' atau 'nama') dan URL target (contoh: 'target_url' atau 'ip_address'). Kolom ditemukan: {list(df.columns)}"
        )

    check_type_col = find_col(["check_type", "type", "tipe", "tipe_check"])
    interval_col = find_col(["interval_seconds", "interval", "check_interval"])
    expected_code_col = find_col(["expected_status_code", "expected_code", "status_code", "expected_status"])
    timeout_col = find_col(["timeout_seconds", "timeout", "timeout_sec"])

    imported_count = 0
    failed_count = 0
    errors = []
    new_services = []

    for idx, row in df.iterrows():
        row_num = idx + 2  # 1-indexed header offset
        raw_name = str(row[name_col]).strip() if pd.notna(row[name_col]) else ""
        raw_url = str(row[url_col]).strip() if pd.notna(row[url_col]) else ""

        if not raw_name or raw_name.lower() in ["nan", "none", "null"]:
            failed_count += 1
            errors.append(f"Baris {row_num}: Nama service kosong.")
            continue

        if not raw_url or raw_url.lower() in ["nan", "none", "null"]:
            failed_count += 1
            errors.append(f"Baris {row_num}: Target URL/IP '{raw_name}' kosong.")
            continue

        # Check type
        check_type = "HTTP"
        if check_type_col and pd.notna(row[check_type_col]):
            ct_val = str(row[check_type_col]).strip().upper()
            if ct_val in ["HTTP", "HTTPS", "PING", "TCP"]:
                check_type = ct_val

        # Target URL formatting
        target_url = raw_url
        if check_type in ["HTTP", "HTTPS"] and not re.match(r'^https?://', target_url, re.IGNORECASE):
            target_url = f"http://{target_url}"

        # Interval seconds
        interval_sec = 60
        if interval_col and pd.notna(row[interval_col]):
            try:
                interval_sec = max(5, int(float(row[interval_col])))
            except ValueError:
                pass

        # Expected status code
        expected_code = 200
        if expected_code_col and pd.notna(row[expected_code_col]):
            try:
                expected_code = int(float(row[expected_code_col]))
            except ValueError:
                pass

        # Timeout seconds
        timeout_sec = 5.0
        if timeout_col and pd.notna(row[timeout_col]):
            try:
                timeout_sec = max(0.5, float(row[timeout_col]))
            except ValueError:
                pass

        svc = MonitoredService(
            name=raw_name,
            target_url=target_url,
            check_type=check_type,
            interval_seconds=interval_sec,
            expected_status_code=expected_code,
            timeout_seconds=timeout_sec,
            is_active=True,
            current_status="UNKNOWN"
        )
        new_services.append(svc)
        imported_count += 1

    if new_services:
        db.add_all(new_services)
        db.commit()

    return {
        "status": "success",
        "message": f"Berhasil mengimpor {imported_count} target monitoring baru.",
        "imported_count": imported_count,
        "failed_count": failed_count,
        "total_rows": len(df),
        "errors": errors
    }


@router.get(
    "/services/{service_id}",
    response_model=ServiceResponse,
    summary="Mengambil detail target monitoring spesifik berdasarkan ID"
)
def get_service_by_id(
    service_id: int,
    db: Session = Depends(get_db)
):
    """
    Mengambil detail satu target monitoring berdasarkan ID.
    """
    service = db.query(MonitoredService).filter(MonitoredService.id == service_id).first()
    if not service:
        raise HTTPException(status_code=404, detail=f"Service dengan ID {service_id} tidak ditemukan.")
    return _enrich_service_response(db, service)


@router.put(
    "/services/{service_id}",
    response_model=ServiceResponse,
    summary="Update konfigurasi target monitoring"
)
def update_service(
    service_id: int,
    service_update: ServiceUpdate,
    db: Session = Depends(get_db)
):
    """
    Update konfigurasi target monitoring (nama, URL, interval, status aktif, dll).
    """
    service = db.query(MonitoredService).filter(MonitoredService.id == service_id).first()
    if not service:
        raise HTTPException(status_code=404, detail=f"Service dengan ID {service_id} tidak ditemukan.")

    update_data = service_update.model_dump(exclude_unset=True)

    for field, value in update_data.items():
        if value is not None:
            setattr(service, field, value)

    db.commit()
    db.refresh(service)

    return _enrich_service_response(db, service)


@router.delete(
    "/services/{service_id}",
    summary="Menghapus target monitoring"
)
def delete_service(
    service_id: int,
    db: Session = Depends(get_db)
):
    """
    Menghapus target monitoring dari database `monitored_services`.
    """
    service = db.query(MonitoredService).filter(MonitoredService.id == service_id).first()
    if not service:
        raise HTTPException(status_code=404, detail=f"Service dengan ID {service_id} tidak ditemukan.")

    db.delete(service)
    db.commit()

    return {
        "status": "success",
        "message": f"Target monitoring '{service.name}' (ID: {service_id}) berhasil dihapus."
    }


@router.get(
    "/incidents",
    response_model=List[IncidentLogResponse],
    summary="Mengambil daftar riwayat insiden terbaru"
)
def get_incidents(
    limit: int = Query(50, ge=1, le=100, description="Jumlah limit log insiden terbaru (20-100)"),
    service_id: Optional[int] = Query(None, description="Filter log insiden untuk ID service tertentu"),
    status_filter: Optional[str] = Query(None, alias="status", description="Filter status insiden (PROBLEM/RECOVERY)"),
    db: Session = Depends(get_db)
):
    """
    Mengambil daftar riwayat insiden terbaru dari tabel `incident_logs` (limit 20-50 logs terbaru).
    """
    query = db.query(IncidentLog).join(MonitoredService, IncidentLog.service_id == MonitoredService.id)

    if service_id is not None:
        query = query.filter(IncidentLog.service_id == service_id)
    if status_filter:
        query = query.filter(IncidentLog.status == status_filter.upper())

    logs = query.order_by(IncidentLog.created_at.desc()).limit(limit).all()

    result = []
    for log in logs:
        res = IncidentLogResponse(
            id=log.id,
            service_id=log.service_id,
            service_name=log.service.name if log.service else "Unknown Service",
            target_url=log.service.target_url if log.service else None,
            status=log.status,
            severity=getattr(log, 'severity', 'HIGH') or 'HIGH',
            error_message=log.error_message,
            response_time_ms=log.response_time_ms,
            notified_via_wa=log.notified_via_wa,
            is_acknowledged=getattr(log, 'is_acknowledged', False) or False,
            acknowledged_by=getattr(log, 'acknowledged_by', None),
            acknowledged_at=getattr(log, 'acknowledged_at', None),
            ack_message=getattr(log, 'ack_message', None),
            created_at=log.created_at
        )
        result.append(res)

    return result


@router.get(
    "/stats",
    response_model=MonitoringStatsResponse,
    summary="Ringkasan statistik NOC Monitoring"
)
def get_monitoring_stats(
    db: Session = Depends(get_db)
):
    """
    Ringkasan statistik (Total Services, Total UP, Total DOWN, Total UNKNOWN, Average Response Time).
    """
    total_services = db.query(MonitoredService).count()
    total_up = db.query(MonitoredService).filter(MonitoredService.current_status == "UP").count()
    total_down = db.query(MonitoredService).filter(MonitoredService.current_status == "DOWN").count()
    total_unknown = db.query(MonitoredService).filter(MonitoredService.current_status == "UNKNOWN").count()

    # Calculate average response time across recent incident logs
    avg_latency_query = db.query(func.avg(IncidentLog.response_time_ms))\
        .filter(IncidentLog.response_time_ms.isnot(None))\
        .scalar()

    avg_response_time_ms = round(float(avg_latency_query), 2) if avg_latency_query is not None else 0.0

    return MonitoringStatsResponse(
        total_services=total_services,
        total_up=total_up,
        total_down=total_down,
        total_unknown=total_unknown,
        avg_response_time_ms=avg_response_time_ms
    )

