import csv
import io
import re
from datetime import datetime, timezone, timedelta, date
from typing import List, Optional
import pandas as pd
from fastapi import APIRouter, Depends, HTTPException, Query, File, UploadFile, status
from fastapi.responses import Response, StreamingResponse
from sqlalchemy.orm import Session
from sqlalchemy import func

from database import get_db
from models.monitoring import MonitoredService, IncidentLog
from schemas.monitoring import (
    ServiceCreate,
    ServiceUpdate,
    ServiceResponse,
    MaintenanceToggleRequest,
    IncidentAcknowledgeRequest,
    IncidentLogResponse,
    AreaSummaryResponse,
    RegionOverviewResponse,
    MonitoringStatsResponse
)

router = APIRouter(
    prefix="/api/v1",
    tags=["Monitoring"]
)


def _format_utc_datetime(dt: Optional[datetime]) -> Optional[datetime]:
    """Memastikan datetime object memiliki timezone UTC sebelum diserialisasi ke JSON."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def _format_wib(dt: Optional[datetime]) -> str:
    """Format datetime object ke format string 'YYYY-MM-DD HH:MM:SS WIB' dalam timezone UTC+7 (WIB)."""
    if dt is None:
        return ""
    if dt.tzinfo is None:
        wib_dt = dt + timedelta(hours=7)
    else:
        wib_tz = timezone(timedelta(hours=7))
        wib_dt = dt.astimezone(wib_tz)
    return wib_dt.strftime("%Y-%m-%d %H:%M:%S WIB")



def _enrich_service_response(db: Session, service: MonitoredService) -> ServiceResponse:
    """Helper function untuk mengonversi DB Model MonitoredService ke Pydantic ServiceResponse."""
    latest_log = db.query(IncidentLog)\
        .filter(IncidentLog.service_id == service.id)\
        .filter(IncidentLog.response_time_ms.isnot(None))\
        .order_by(IncidentLog.created_at.desc())\
        .first()

    last_latency = latest_log.response_time_ms if latest_log else None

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
        last_check_at=_format_utc_datetime(service.last_check_at),
        last_status_change_at=_format_utc_datetime(service.last_status_change_at),
        region=getattr(service, 'region', 'MOR IV (Jateng & DIY)') or 'MOR IV (Jateng & DIY)',
        area=getattr(service, 'area', 'Semarang') or 'Semarang',
        group_name=getattr(service, 'group_name', 'General') or 'General',
        is_maintenance=getattr(service, 'is_maintenance', False) or False,
        maintenance_until=_format_utc_datetime(getattr(service, 'maintenance_until', None)),
        consecutive_failures=getattr(service, 'consecutive_failures', 0) or 0,
        max_retries=getattr(service, 'max_retries', 3) or 3,
        created_at=_format_utc_datetime(getattr(service, 'created_at', None)),
        last_response_time_ms=last_latency
    )


def _enrich_incident_response(log: IncidentLog) -> IncidentLogResponse:
    """Helper function untuk mengonversi DB Model IncidentLog ke Pydantic IncidentLogResponse."""
    return IncidentLogResponse(
        id=log.id,
        service_id=log.service_id,
        service_name=log.service.name if log.service else "Unknown Service",
        target_url=log.service.target_url if log.service else None,
        status=log.status,
        severity=getattr(log, 'severity', 'HIGH') or 'HIGH',
        status_code=getattr(log, 'status_code', None),
        response_time_ms=log.response_time_ms,
        error_message=log.error_message,
        wa_alert_sent=getattr(log, 'notified_via_wa', False) or False,
        is_acknowledged=getattr(log, 'is_acknowledged', False) or False,
        acknowledged_by=getattr(log, 'acknowledged_by', None),
        acknowledged_at=_format_utc_datetime(getattr(log, 'acknowledged_at', None)),
        ack_message=getattr(log, 'ack_message', None),
        created_at=_format_utc_datetime(log.created_at)
    )


# ============================================================================
# 1. CRUD SERVICES & MULTI-FILTER MOR IV
# ============================================================================

@router.get(
    "/services",
    response_model=List[ServiceResponse],
    summary="Mengambil daftar seluruh target monitoring beserta status terkini"
)
def get_services(
    region: Optional[str] = Query(None, description="Filter berdasarkan region MOR IV"),
    area: Optional[str] = Query(None, description="Filter berdasarkan area lokasi"),
    group_name: Optional[str] = Query(None, description="Filter berdasarkan nama group/kelompok"),
    status_filter: Optional[str] = Query(None, alias="status", description="Filter berdasarkan status (UP/DOWN/UNKNOWN/WARNING)"),
    is_active: Optional[bool] = Query(None, description="Filter status aktif (is_active=True/False)"),
    search: Optional[str] = Query(None, description="Pencarian nama service atau target URL"),
    db: Session = Depends(get_db)
):
    """
    Mengambil daftar target monitoring beserta status terkini (`UP`, `DOWN`, `UNKNOWN`),
    latensi terakhir, serta dukungan multi-filter MOR IV (region, area, group, status, is_active).
    """
    query = db.query(MonitoredService)

    if region:
        query = query.filter(MonitoredService.region.ilike(f"%{region.strip()}%"))
    if area:
        query = query.filter(MonitoredService.area.ilike(f"%{area.strip()}%"))
    if group_name:
        query = query.filter(MonitoredService.group_name.ilike(f"%{group_name.strip()}%"))
    if status_filter:
        query = query.filter(MonitoredService.current_status == status_filter.upper())
    if is_active is not None:
        query = query.filter(MonitoredService.is_active == is_active)
    if search:
        search_pattern = f"%{search.strip()}%"
        query = query.filter(
            (MonitoredService.name.ilike(search_pattern)) |
            (MonitoredService.target_url.ilike(search_pattern))
        )

    services = query.order_by(MonitoredService.id.asc()).all()
    return [_enrich_service_response(db, svc) for svc in services]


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

    target_url_str = str(service_in.target_url).strip()
    if not target_url_str:
        raise HTTPException(status_code=400, detail="Target URL tidak boleh kosong.")

    new_service = MonitoredService(
        name=service_in.name.strip(),
        target_url=target_url_str,
        check_type=service_in.check_type,
        interval_seconds=service_in.interval_seconds,
        expected_status_code=service_in.expected_status_code,
        timeout_seconds=service_in.timeout_seconds,
        is_active=service_in.is_active,
        current_status="UNKNOWN",
        region=service_in.region,
        area=service_in.area,
        group_name=service_in.group_name,
        is_maintenance=service_in.is_maintenance,
        maintenance_until=service_in.maintenance_until,
        max_retries=service_in.max_retries,
        consecutive_failures=0,
        created_at=datetime.now(timezone.utc)
    )

    db.add(new_service)
    db.commit()
    db.refresh(new_service)

    return _enrich_service_response(db, new_service)


# ============================================================================
# 2. BULK IMPORT & TEMPLATE PARSER (Must be before /services/{service_id})
# ============================================================================

@router.get(
    "/services/template",
    summary="Download template CSV untuk bulk import target monitoring"
)
def download_import_template():
    """
    Mengembalikan file template CSV standar yang siap diisi untuk impor massal target monitoring.
    """
    csv_content = (
        "name,target_url,check_type,interval_seconds,expected_status_code,timeout_seconds,region,area,group_name\n"
        "Pertamina Core API Gateway,http://10.10.1.1:8000/health,HTTP,30,200,3.0,MOR IV (Jateng & DIY),Semarang,Core API\n"
        "Pertamina Kilang Rewulu,http://10.20.45.12:8080/metrics,HTTP,60,200,5.0,MOR IV (Jateng & DIY),Yogyakarta,Fuel Terminal\n"
        "Pertamina SPBU Central Solo,https://httpbin.org/status/200,HTTP,15,200,5.0,MOR IV (Jateng & DIY),Solo,SPBU Services\n"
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
    Mendukung fleksibilitas penamaan header kolom (region, area, group_name) dan validasi URL otomatis.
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

    # Normalize column names for ultra-flexible matching
    columns_map = {re.sub(r'[\s_\-]+', '', str(col).lower()): col for col in df.columns}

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
    region_col = find_col(["region", "wilayah", "regional", "mor"])
    area_col = find_col(["area", "area_lokasi", "lokasi", "kota", "kabupaten"])
    group_name_col = find_col(["group_name", "group", "grup", "kelompok", "category", "kategori"])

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

        check_type = "HTTP"
        if check_type_col and pd.notna(row[check_type_col]):
            ct_val = str(row[check_type_col]).strip().upper()
            if ct_val in ["HTTP", "HTTPS", "PING", "TCP"]:
                check_type = ct_val

        target_url = raw_url
        if check_type in ["HTTP", "HTTPS"] and not re.match(r'^https?://', target_url, re.IGNORECASE):
            target_url = f"http://{target_url}"

        interval_sec = 60
        if interval_col and pd.notna(row[interval_col]):
            try:
                interval_sec = max(5, int(float(row[interval_col])))
            except ValueError:
                pass

        expected_code = 200
        if expected_code_col and pd.notna(row[expected_code_col]):
            try:
                expected_code = int(float(row[expected_code_col]))
            except ValueError:
                pass

        timeout_sec = 5.0
        if timeout_col and pd.notna(row[timeout_col]):
            try:
                timeout_sec = max(0.5, float(row[timeout_col]))
            except ValueError:
                pass

        region_val = "MOR IV (Jateng & DIY)"
        if region_col and pd.notna(row[region_col]):
            r_str = str(row[region_col]).strip()
            if r_str and r_str.lower() not in ["nan", "none", "null"]:
                region_val = r_str

        area_val = "Semarang"
        if area_col and pd.notna(row[area_col]):
            a_str = str(row[area_col]).strip()
            if a_str and a_str.lower() not in ["nan", "none", "null"]:
                area_val = a_str

        group_val = "General"
        if group_name_col and pd.notna(row[group_name_col]):
            g_str = str(row[group_name_col]).strip()
            if g_str and g_str.lower() not in ["nan", "none", "null"]:
                group_val = g_str

        svc = MonitoredService(
            name=raw_name,
            target_url=target_url,
            check_type=check_type,
            interval_seconds=interval_sec,
            expected_status_code=expected_code,
            timeout_seconds=timeout_sec,
            is_active=True,
            current_status="UNKNOWN",
            region=region_val,
            area=area_val,
            group_name=group_val,
            created_at=datetime.now(timezone.utc)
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


# ============================================================================
# 3. PARAMETERIZED SERVICE ENDPOINTS (/services/{service_id})
# ============================================================================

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
    Update konfigurasi target monitoring (nama, URL, interval, status aktif, region, area, dll).
    """
    service = db.query(MonitoredService).filter(MonitoredService.id == service_id).first()
    if not service:
        raise HTTPException(status_code=404, detail=f"Service dengan ID {service_id} tidak ditemukan.")

    update_data = service_update.model_dump(exclude_unset=True)

    for field, value in update_data.items():
        if value is not None:
            if field == "target_url":
                value = str(value)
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


# ============================================================================
# 4. ENDPOINT MODE MAINTENANCE
# ============================================================================

@router.post(
    "/services/{service_id}/maintenance",
    response_model=ServiceResponse,
    summary="Mengaktifkan atau menonaktifkan mode maintenance pada service"
)
def toggle_maintenance_mode(
    service_id: int,
    maintenance_in: MaintenanceToggleRequest,
    db: Session = Depends(get_db)
):
    """
    Mengaktifkan atau menonaktifkan mode pemeliharaan (maintenance) untuk target monitoring tertentu.
    Jika diaktifkan dengan duration_minutes, maintenance_until akan dihitung secara otomatis.
    """
    service = db.query(MonitoredService).filter(MonitoredService.id == service_id).first()
    if not service:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Service dengan ID {service_id} tidak ditemukan."
        )

    service.is_maintenance = maintenance_in.is_maintenance

    if maintenance_in.is_maintenance:
        if maintenance_in.duration_minutes and maintenance_in.duration_minutes > 0:
            service.maintenance_until = datetime.now(timezone.utc) + timedelta(minutes=maintenance_in.duration_minutes)
        else:
            service.maintenance_until = None
    else:
        service.maintenance_until = None

    db.commit()
    db.refresh(service)

    return _enrich_service_response(db, service)


# ============================================================================
# 5. ENDPOINT RINGKASAN KESEHATAN WILAYAH MOR IV
# ============================================================================

@router.get(
    "/regions/summary",
    response_model=RegionOverviewResponse,
    summary="Ringkasan statistik kesehatan layanan MOR IV per area"
)
def get_region_summary(
    region: str = Query("MOR IV (Jateng & DIY)", description="Nama regional yang ingin ditinjau"),
    db: Session = Depends(get_db)
):
    """
    Mengelompokkan seluruh service berdasarkan area di wilayah MOR IV (Semarang, Solo, Tegal, Cilacap, Yogyakarta, dll).
    Menghitung total_services, services_up, services_down, services_warning, services_maintenance, dan health_percentage.
    """
    services = db.query(MonitoredService).filter(MonitoredService.region == region).all()

    default_areas = ["Semarang", "Solo", "Tegal", "Cilacap", "Yogyakarta"]

    area_map = {}
    for svc in services:
        area_name = svc.area or "Semarang"
        if area_name not in area_map:
            area_map[area_name] = []
        area_map[area_name].append(svc)

    for d_area in default_areas:
        if d_area not in area_map:
            area_map[d_area] = []

    area_summaries = []
    for area_name, svcs in area_map.items():
        total_services = len(svcs)
        services_up = sum(1 for s in svcs if s.current_status == "UP" and not getattr(s, 'is_maintenance', False))
        services_down = sum(1 for s in svcs if s.current_status == "DOWN" and not getattr(s, 'is_maintenance', False))
        services_warning = sum(1 for s in svcs if s.current_status == "WARNING" and not getattr(s, 'is_maintenance', False))
        services_maintenance = sum(1 for s in svcs if getattr(s, 'is_maintenance', False))

        if total_services > 0:
            health_percentage = round((services_up / total_services) * 100.0, 2)
        else:
            health_percentage = 100.0

        area_summaries.append(
            AreaSummaryResponse(
                area=area_name,
                total_services=total_services,
                services_up=services_up,
                services_down=services_down,
                services_warning=services_warning,
                services_maintenance=services_maintenance,
                health_percentage=health_percentage
            )
        )

    area_summaries.sort(key=lambda x: x.area)

    return RegionOverviewResponse(
        region=region,
        areas=area_summaries
    )


# ============================================================================
# 6. ENDPOINT PROBLEM ACKNOWLEDGMENT (ACK) & INSIDEN
# ============================================================================

@router.post(
    "/incidents/{incident_id}/ack",
    response_model=IncidentLogResponse,
    summary="Acknowledge insiden oleh engineer/PIC penangan"
)
def acknowledge_incident(
    incident_id: int,
    ack_in: IncidentAcknowledgeRequest,
    db: Session = Depends(get_db)
):
    """
    Mengubah status insiden menjadi 'Acknowledged' oleh engineer/PIC yang menangani.
    """
    log = db.query(IncidentLog).filter(IncidentLog.id == incident_id).first()
    if not log:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Log insiden dengan ID {incident_id} tidak ditemukan."
        )

    if not ack_in.acknowledged_by.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Nama engineer penangan (acknowledged_by) tidak boleh kosong."
        )

    log.is_acknowledged = True
    log.acknowledged_by = ack_in.acknowledged_by.strip()
    log.acknowledged_at = datetime.now(timezone.utc)
    log.ack_message = ack_in.ack_message.strip() if ack_in.ack_message else None

    db.commit()
    db.refresh(log)

    return _enrich_incident_response(log)


@router.get(
    "/incidents/export",
    summary="Ekspor laporan insiden ke format CSV / Excel"
)
def export_incidents_csv(
    start_date: Optional[date] = Query(None, description="Filter tanggal awal (YYYY-MM-DD)"),
    end_date: Optional[date] = Query(None, description="Filter tanggal akhir (YYYY-MM-DD)"),
    area: Optional[str] = Query(None, description="Filter area MOR IV (Semarang, Solo, Tegal, Cilacap, Yogyakarta)"),
    severity: Optional[str] = Query(None, description="Filter tingkat keparahan (INFO, WARNING, HIGH, DISASTER)"),
    unacknowledged_only: bool = Query(False, description="Filter hanya insiden yang belum di-acknowledge"),
    db: Session = Depends(get_db)
):
    """
    Ekspor data laporan insiden ke format CSV yang kompatibel dengan Microsoft Excel (UTF-8 BOM).
    Mendukung filter tanggal awal/akhir, area MOR IV, severity level, dan status ACK.
    """
    query = db.query(IncidentLog).join(MonitoredService, IncidentLog.service_id == MonitoredService.id)

    if start_date:
        start_dt = datetime.combine(start_date, datetime.min.time()).replace(tzinfo=timezone.utc)
        query = query.filter(IncidentLog.created_at >= start_dt)

    if end_date:
        end_dt = datetime.combine(end_date, datetime.max.time()).replace(tzinfo=timezone.utc)
        query = query.filter(IncidentLog.created_at <= end_dt)

    if area and area.strip() and area.upper() != "ALL":
        query = query.filter(MonitoredService.area.ilike(f"%{area.strip()}%"))

    if severity and severity.strip() and severity.upper() != "ALL":
        query = query.filter(IncidentLog.severity == severity.strip().upper())

    if unacknowledged_only:
        query = query.filter(IncidentLog.is_acknowledged == False)

    query = query.order_by(IncidentLog.created_at.desc())

    def csv_generator():
        # UTF-8 Byte Order Mark (BOM) agar MS Excel otomatis membaca encoding UTF-8 tanpa karakter acak
        yield '\ufeff'

        output = io.StringIO()
        writer = csv.writer(output)

        headers = [
            "Waktu Kejadian",
            "Target / Layanan",
            "Area MOR IV",
            "Group",
            "Severity Level",
            "Status Code / Detail Error",
            "Response Time (ms)",
            "Status ACK",
            "Ditangani Oleh (PIC)",
            "Catatan Penanganan",
            "Waktu ACK"
        ]
        writer.writerow(headers)
        yield output.getvalue()
        output.seek(0)
        output.truncate(0)

        logs = query.yield_per(100)
        for log in logs:
            svc = log.service
            waktu_kejadian = _format_wib(log.created_at)
            target_layanan = svc.name if svc else "Unknown Service"
            area_mor = getattr(svc, 'area', '') if svc else ''
            group_name = getattr(svc, 'group_name', '') if svc else ''
            severity_level = getattr(log, 'severity', 'HIGH') or 'HIGH'

            detail_error = ""
            if log.status_code and log.error_message:
                detail_error = f"[{log.status_code}] {log.error_message}"
            elif log.error_message:
                detail_error = log.error_message
            elif log.status_code:
                detail_error = f"Status Code: {log.status_code}"
            else:
                detail_error = log.status or ""

            resp_time = f"{log.response_time_ms:.1f}" if log.response_time_ms is not None else ""
            status_ack = "Sudah" if getattr(log, 'is_acknowledged', False) else "Belum"
            pic = getattr(log, 'acknowledged_by', '') or ''
            catatan = getattr(log, 'ack_message', '') or ''
            waktu_ack = _format_wib(getattr(log, 'acknowledged_at', None))

            writer.writerow([
                waktu_kejadian,
                target_layanan,
                area_mor,
                group_name,
                severity_level,
                detail_error,
                resp_time,
                status_ack,
                pic,
                catatan,
                waktu_ack
            ])
            yield output.getvalue()
            output.seek(0)
            output.truncate(0)

    filename_date = datetime.now().strftime("%Y%m%d")
    filename = f"Pertamina_Shield_Incidents_MOR_IV_{filename_date}.csv"

    return StreamingResponse(
        csv_generator(),
        media_type="text/csv",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"'
        }
    )


@router.get(
    "/incidents",
    response_model=List[IncidentLogResponse],
    summary="Mengambil daftar riwayat insiden terbaru"
)
def get_incidents(
    limit: int = Query(200, ge=1, le=500, description="Jumlah limit log insiden terbaru"),
    service_id: Optional[int] = Query(None, description="Filter log insiden untuk ID service tertentu"),
    status_filter: Optional[str] = Query(None, alias="status", description="Filter status insiden (PROBLEM/RECOVERY)"),
    unacknowledged_only: bool = Query(False, description="Filter hanya insiden yang belum di-acknowledge"),
    severity: Optional[str] = Query(None, description="Filter tingkat keparahan (INFO/WARNING/AVERAGE/HIGH/DISASTER)"),
    date_filter: Optional[str] = Query(None, alias="date", description="Filter tanggal spesifik YYYY-MM-DD"),
    db: Session = Depends(get_db)
):
    """
    Mengambil daftar riwayat insiden terbaru dari tabel `incident_logs`.
    Mendukung filter berdasarkan service_id, status insiden, unacknowledged_only, severity, dan tanggal (YYYY-MM-DD).
    """
    query = db.query(IncidentLog).join(MonitoredService, IncidentLog.service_id == MonitoredService.id)

    if service_id is not None:
        query = query.filter(IncidentLog.service_id == service_id)
    if status_filter:
        query = query.filter(IncidentLog.status == status_filter.upper())
    if unacknowledged_only:
        query = query.filter(IncidentLog.is_acknowledged == False)
    if severity:
        query = query.filter(IncidentLog.severity == severity.upper())
    if date_filter:
        try:
            target_date = datetime.strptime(date_filter.strip(), "%Y-%m-%d").date()
            start_dt = datetime.combine(target_date, datetime.min.time()).replace(tzinfo=timezone.utc)
            end_dt = datetime.combine(target_date, datetime.max.time()).replace(tzinfo=timezone.utc)
            query = query.filter(IncidentLog.created_at >= start_dt, IncidentLog.created_at <= end_dt)
        except ValueError:
            pass

    logs = query.order_by(IncidentLog.created_at.desc()).limit(limit).all()

    return [_enrich_incident_response(log) for log in logs]


# ============================================================================
# 7. STATISTIK MONITORING
# ============================================================================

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
