from datetime import datetime
from typing import List, Optional, Union
from pydantic import BaseModel, Field, HttpUrl, ConfigDict, AliasChoices


# ============================================================================
# 1. SKEMA SERVICE (TARGET MONITORING)
# ============================================================================

class ServiceBase(BaseModel):
    """Base Pydantic Schema untuk data MonitoredService."""
    name: str = Field(
        ...,
        json_schema_extra={"example": "Pertamina Core Web Server"},
        description="Nama layanan yang dipantau"
    )
    target_url: Union[HttpUrl, str] = Field(
        ...,
        json_schema_extra={"example": "http://10.10.1.1:8080/health"},
        description="URL/IP target pemantauan"
    )
    check_type: str = Field(
        default="HTTP",
        json_schema_extra={"example": "HTTP"},
        description="Jenis pengecekan (HTTP/PING/TCP)"
    )
    interval_seconds: int = Field(
        default=60,
        ge=5,
        json_schema_extra={"example": 60},
        description="Interval pengecekan dalam detik"
    )
    expected_status_code: int = Field(
        default=200,
        json_schema_extra={"example": 200},
        description="Status code HTTP yang diharapkan"
    )
    timeout_seconds: float = Field(
        default=5.0,
        gt=0,
        json_schema_extra={"example": 5.0},
        description="Timeout batas waktu respons (detik)"
    )
    is_active: bool = Field(
        default=True,
        json_schema_extra={"example": True},
        description="Status aktif/non-aktifkan pemantauan target"
    )
    region: str = Field(
        default="MOR IV (Jateng & DIY)",
        json_schema_extra={"example": "MOR IV (Jateng & DIY)"},
        description="Wilayah regional lokasi target"
    )
    area: str = Field(
        default="Semarang",
        json_schema_extra={"example": "Semarang"},
        description="Area lokasi (opsi: Semarang, Solo, Tegal, Cilacap, Yogyakarta, dll.)"
    )
    group_name: str = Field(
        default="General",
        json_schema_extra={"example": "SPBU Services"},
        description="Kelompok host/layanan (opsi: Fuel Terminal, SPBU Services, Core API, dll.)"
    )
    is_maintenance: bool = Field(
        default=False,
        json_schema_extra={"example": False},
        description="Status mode pemeliharaan (maintenance mode)"
    )
    maintenance_until: Optional[datetime] = Field(
        default=None,
        description="Batas waktu otomatis mode pemeliharaan berakhir"
    )
    max_retries: int = Field(
        default=3,
        ge=1,
        json_schema_extra={"example": 3},
        description="Batas toleransi kegagalan sebelum resmi divonis DOWN"
    )


class ServiceCreate(ServiceBase):
    """Pydantic Schema untuk input validasi saat membuat target monitoring baru."""
    pass


class ServiceUpdate(BaseModel):
    """Pydantic Schema untuk input pembaruan (partial update) data target monitoring."""
    name: Optional[str] = Field(None, json_schema_extra={"example": "Pertamina Core Web Server #2"})
    target_url: Optional[Union[HttpUrl, str]] = Field(None, json_schema_extra={"example": "http://10.10.1.2:8080/health"})
    check_type: Optional[str] = Field(None, json_schema_extra={"example": "HTTP"})
    interval_seconds: Optional[int] = Field(None, ge=5)
    expected_status_code: Optional[int] = Field(None)
    timeout_seconds: Optional[float] = Field(None, gt=0)
    region: Optional[str] = Field(None, json_schema_extra={"example": "MOR IV (Jateng & DIY)"})
    area: Optional[str] = Field(None, json_schema_extra={"example": "Semarang"})
    group_name: Optional[str] = Field(None, json_schema_extra={"example": "SPBU Services"})
    max_retries: Optional[int] = Field(None, ge=1)
    is_active: Optional[bool] = Field(None, json_schema_extra={"example": True})
    current_status: Optional[str] = Field(None, json_schema_extra={"example": "UP"})
    consecutive_failures: Optional[int] = Field(None, ge=0)
    is_maintenance: Optional[bool] = Field(None, json_schema_extra={"example": False})
    maintenance_until: Optional[datetime] = Field(None)


class ServiceResponse(ServiceBase):
    """Pydantic Schema untuk format serialisasi output JSON data MonitoredService."""
    id: int
    current_status: str = Field(default="UNKNOWN", json_schema_extra={"example": "UP"})
    consecutive_failures: int = Field(default=0, json_schema_extra={"example": 0}, description="Penghitung kegagalan berturut-turut saat ini")
    last_response_time_ms: Optional[float] = Field(None, description="Latensi pengecekan terakhir (ms)")
    last_check_at: Optional[datetime] = Field(None, description="Waktu pengecekan terakhir")
    last_status_change_at: Optional[datetime] = Field(None, description="Waktu perubahan status terakhir")
    created_at: Optional[datetime] = Field(None, description="Waktu target monitoring dibuat")

    model_config = ConfigDict(from_attributes=True)


# ============================================================================
# 2. SKEMA MAINTENANCE MODE
# ============================================================================

class MaintenanceToggleRequest(BaseModel):
    """Pydantic Schema untuk permintaan pengaktifan/non-aktifkan mode maintenance."""
    is_maintenance: bool = Field(..., description="Status mode maintenance (True = Aktif, False = Non-aktif)")
    duration_minutes: Optional[int] = Field(
        default=None,
        ge=1,
        json_schema_extra={"example": 60},
        description="Durasi maintenance dalam menit (digunakan untuk menghitung maintenance_until otomatis)"
    )


# ============================================================================
# 3. SKEMA INCIDENT & ACKNOWLEDGMENT
# ============================================================================

class IncidentAcknowledgeRequest(BaseModel):
    """Pydantic Schema untuk input permintaan acknowledgment insiden oleh engineer."""
    acknowledged_by: str = Field(
        ...,
        json_schema_extra={"example": "Budi Santoso"},
        description="Nama PIC/engineer yang menangani insiden"
    )
    ack_message: Optional[str] = Field(
        default=None,
        json_schema_extra={"example": "Sedang penanganan perbaikan jaringan di lokasi"},
        description="Catatan analisis/tindakan singkat dari engineer"
    )


class IncidentLogResponse(BaseModel):
    """Pydantic Schema untuk format serialisasi output JSON data IncidentLog."""
    id: int
    service_id: int
    service_name: Optional[str] = Field(None, description="Nama layanan terkait insiden")
    target_url: Optional[str] = Field(None, description="URL target layanan")
    status: str = Field(..., json_schema_extra={"example": "PROBLEM"}, description="Status insiden ('PROBLEM' / 'RECOVERY')")
    severity: str = Field(default="HIGH", json_schema_extra={"example": "HIGH"}, description="Tingkat keparahan ('INFO', 'WARNING', 'AVERAGE', 'HIGH', 'DISASTER')")
    status_code: Optional[int] = Field(None, json_schema_extra={"example": 503}, description="Status code HTTP saat insiden terjadi")
    response_time_ms: Optional[float] = Field(None, json_schema_extra={"example": 145.2}, description="Waktu respons dalam milidetik")
    error_message: Optional[str] = Field(None, json_schema_extra={"example": "503 Service Unavailable"}, description="Pesan error atau penjelasan kegagalan")
    wa_alert_sent: bool = Field(
        default=False,
        validation_alias=AliasChoices('wa_alert_sent', 'notified_via_wa'),
        json_schema_extra={"example": True},
        description="Flag apakah notifikasi WA telah terkirim"
    )
    is_acknowledged: bool = Field(default=False, json_schema_extra={"example": False}, description="Flag status acknowledgment oleh engineer")
    acknowledged_by: Optional[str] = Field(None, json_schema_extra={"example": "Budi Santoso"}, description="Nama PIC/engineer yang menangani")
    acknowledged_at: Optional[datetime] = Field(None, description="Waktu saat insiden di-acknowledge")
    ack_message: Optional[str] = Field(None, json_schema_extra={"example": "Sedang dalam investigasi tim NOC"}, description="Catatan investigasi/penanganan singkat")
    created_at: Optional[datetime] = Field(None, description="Waktu kejadian insiden dicatat")

    @property
    def notified_via_wa(self) -> bool:
        """Properti kompatibilitas untuk notified_via_wa."""
        return self.wa_alert_sent

    model_config = ConfigDict(from_attributes=True)


# ============================================================================
# 4. SKEMA AGREGASI STATISTIK & RINGKASAN AREA
# ============================================================================

class AreaSummaryResponse(BaseModel):
    """Pydantic Schema untuk ringkasan status monitoring per area lokasi."""
    area: str = Field(..., json_schema_extra={"example": "Semarang"}, description="Nama area lokasi")
    total_services: int = Field(default=0, json_schema_extra={"example": 15}, description="Total layanan di area tersebut")
    services_up: int = Field(default=0, json_schema_extra={"example": 12}, description="Jumlah layanan status UP")
    services_down: int = Field(default=0, json_schema_extra={"example": 1}, description="Jumlah layanan status DOWN")
    services_warning: int = Field(default=0, json_schema_extra={"example": 1}, description="Jumlah layanan status WARNING")
    services_maintenance: int = Field(default=0, json_schema_extra={"example": 1}, description="Jumlah layanan status Maintenance")
    health_percentage: float = Field(default=100.0, json_schema_extra={"example": 80.0}, description="Persentase kesehatan layanan di area (%)")

    model_config = ConfigDict(from_attributes=True)


class RegionOverviewResponse(BaseModel):
    """Pydantic Schema untuk ringkasan agregasi monitoring tingkat regional."""
    region: str = Field(..., json_schema_extra={"example": "MOR IV (Jateng & DIY)"}, description="Nama wilayah regional")
    areas: List[AreaSummaryResponse] = Field(default_factory=list, description="Daftar ringkasan tiap area dalam regional")

    model_config = ConfigDict(from_attributes=True)


class MonitoringStatsResponse(BaseModel):
    """Pydantic Schema untuk output statistik umum NOC Monitoring."""
    total_services: int = Field(..., json_schema_extra={"example": 10})
    total_up: int = Field(..., json_schema_extra={"example": 8})
    total_down: int = Field(..., json_schema_extra={"example": 1})
    total_unknown: int = Field(..., json_schema_extra={"example": 1})
    avg_response_time_ms: float = Field(..., json_schema_extra={"example": 45.8})

    model_config = ConfigDict(from_attributes=True)
