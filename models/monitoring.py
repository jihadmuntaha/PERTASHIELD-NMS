from datetime import datetime, timezone
from sqlalchemy import (
    Column,
    Integer,
    String,
    Float,
    Boolean,
    DateTime,
    Text,
    ForeignKey
)
from sqlalchemy.orm import relationship
from database import Base

def utc_now():
    return datetime.now(timezone.utc)


class MonitoredService(Base):
    """
    Model database SQLAlchemy untuk tabel target layanan yang dipantau (monitored_services).
    """
    __tablename__ = "monitored_services"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    name = Column(String(255), nullable=False, index=True)
    target_url = Column(String(500), nullable=False)
    check_type = Column(String(50), default="HTTP", nullable=False)
    interval_seconds = Column(Integer, default=60, nullable=False)
    expected_status_code = Column(Integer, default=200, nullable=False)
    timeout_seconds = Column(Float, default=5.0, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    current_status = Column(String(20), default="UNKNOWN", nullable=False)  # UNKNOWN, UP, DOWN
    last_check_at = Column(DateTime(timezone=True), nullable=True)
    last_status_change_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utc_now, nullable=False)

    # Field Enterprise Zabbix-like & Regional MOR IV
    region = Column(String(255), default="MOR IV (Jateng & DIY)", nullable=False)
    area = Column(String(255), default="Semarang", nullable=False)
    group_name = Column(String(255), default="General", nullable=False)  # Contoh: "SPBU Services", "Payment Gateway", "Core API"
    is_maintenance = Column(Boolean, default=False, nullable=False)  # Status mode pemeliharaan
    maintenance_until = Column(DateTime(timezone=True), nullable=True)  # Batas waktu otomatis mode pemeliharaan berakhir
    consecutive_failures = Column(Integer, default=0, nullable=False)  # Penghitung kegagalan berturut-turut untuk anti-flapping
    max_retries = Column(Integer, default=3, nullable=False)  # Batas toleransi kegagalan sebelum resmi divonis DOWN

    # Relationship ke IncidentLog (One-to-Many)
    incident_logs = relationship(
        "IncidentLog",
        back_populates="service",
        cascade="all, delete-orphan",
        order_by="desc(IncidentLog.created_at)"
    )

    def __repr__(self):
        return f"<MonitoredService(id={self.id}, name='{self.name}', status='{self.current_status}', region='{self.region}', area='{self.area}')>"


class IncidentLog(Base):
    """
    Model database SQLAlchemy untuk tabel histori log insiden/gangguan (incident_logs).
    """
    __tablename__ = "incident_logs"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    service_id = Column(Integer, ForeignKey("monitored_services.id", ondelete="CASCADE"), nullable=False, index=True)
    status = Column(String(50), nullable=False)  # "PROBLEM" / "RECOVERY"
    status_code = Column(Integer, nullable=True)
    error_message = Column(Text, nullable=True)
    response_time_ms = Column(Float, nullable=True)
    notified_via_wa = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime(timezone=True), default=utc_now, nullable=False, index=True)

    # Field Enterprise Zabbix-like untuk Insiden & Acknowledgment
    severity = Column(String(20), default="HIGH", nullable=False)  # "INFO", "WARNING", "AVERAGE", "HIGH", "DISASTER"
    is_acknowledged = Column(Boolean, default=False, nullable=False)  # Flag status acknowledgment oleh engineer
    acknowledged_by = Column(String(255), nullable=True)  # Nama PIC/engineer yang menangani
    acknowledged_at = Column(DateTime(timezone=True), nullable=True)  # Waktu saat insiden di-acknowledge
    ack_message = Column(Text, nullable=True)  # Catatan investigasi/penanganan singkat dari engineer

    # Relationship back ke MonitoredService (Many-to-One)
    service = relationship("MonitoredService", back_populates="incident_logs")

    def __repr__(self):
        return f"<IncidentLog(id={self.id}, service_id={self.service_id}, status='{self.status}', severity='{self.severity}')>"
