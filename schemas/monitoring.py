from datetime import datetime
from typing import Optional
from pydantic import BaseModel, Field, ConfigDict


class ServiceBase(BaseModel):
    """Base Pydantic Schema untuk data MonitoredService."""
    name: str = Field(..., json_schema_extra={"example": "Pertamina Core Web Server"}, description="Nama layanan yang dipantau")
    target_url: str = Field(..., json_schema_extra={"example": "http://10.10.1.1:8080/health"}, description="URL/IP target pemantauan")
    check_type: str = Field(default="HTTP", json_schema_extra={"example": "HTTP"}, description="Jenis pengecekan (HTTP/PING/TCP)")
    interval_seconds: int = Field(default=60, ge=5, json_schema_extra={"example": 60}, description="Interval pengecekan dalam detik")
    expected_status_code: int = Field(default=200, json_schema_extra={"example": 200}, description="Status code HTTP yang diharapkan")
    timeout_seconds: float = Field(default=5.0, gt=0, json_schema_extra={"example": 5.0}, description="Timeout batas waktu respons (detik)")
    is_active: bool = Field(default=True, json_schema_extra={"example": True}, description="Status aktif/non-aktifkan pemantauan target")


class ServiceCreate(ServiceBase):
    """Pydantic Schema untuk input validasi saat membuat target monitoring baru."""
    pass


class ServiceUpdate(BaseModel):
    """Pydantic Schema untuk input pembaruan (partial update) data target monitoring."""
    name: Optional[str] = Field(None, json_schema_extra={"example": "Pertamina Core Web Server #2"})
    target_url: Optional[str] = Field(None, json_schema_extra={"example": "http://10.10.1.2:8080/health"})
    check_type: Optional[str] = Field(None, json_schema_extra={"example": "HTTP"})
    interval_seconds: Optional[int] = Field(None, ge=5)
    expected_status_code: Optional[int] = Field(None)
    timeout_seconds: Optional[float] = Field(None, gt=0)
    is_active: Optional[bool] = Field(None)
    current_status: Optional[str] = Field(None, json_schema_extra={"example": "UP"})  # UNKNOWN, UP, DOWN


class ServiceResponse(ServiceBase):
    """Pydantic Schema untuk format serialisasi output JSON data MonitoredService."""
    id: int
    current_status: str = Field(default="UNKNOWN", json_schema_extra={"example": "UP"})
    last_check_at: Optional[datetime] = None
    last_status_change_at: Optional[datetime] = None
    last_response_time_ms: Optional[float] = Field(None, description="Latensi pengecekan terakhir (ms)")

    model_config = ConfigDict(from_attributes=True)


class IncidentLogResponse(BaseModel):
    """Pydantic Schema untuk format serialisasi output JSON data IncidentLog."""
    id: int
    service_id: int
    service_name: Optional[str] = Field(None, description="Nama layanan terkait insiden")
    target_url: Optional[str] = Field(None, description="URL target layanan")
    status: str = Field(..., json_schema_extra={"example": "PROBLEM"}, description="Status insiden ('PROBLEM' / 'RECOVERY')")
    error_message: Optional[str] = Field(None, json_schema_extra={"example": "503 Service Unavailable"})
    response_time_ms: Optional[float] = Field(None, json_schema_extra={"example": 145.2})
    notified_via_wa: bool = Field(default=False, json_schema_extra={"example": True})
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class MonitoringStatsResponse(BaseModel):
    """Pydantic Schema untuk output statistik umum NOC Monitoring."""
    total_services: int = Field(..., json_schema_extra={"example": 10})
    total_up: int = Field(..., json_schema_extra={"example": 8})
    total_down: int = Field(..., json_schema_extra={"example": 1})
    total_unknown: int = Field(..., json_schema_extra={"example": 1})
    avg_response_time_ms: float = Field(..., json_schema_extra={"example": 45.8})

    model_config = ConfigDict(from_attributes=True)

