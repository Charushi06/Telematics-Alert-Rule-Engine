"""
Pydantic models for Telematics Alert Rule Engine
"""
from datetime import datetime
from typing import Optional, List
from pydantic import BaseModel, Field
from enum import Enum


# ============ Manager Models ============

class Manager(BaseModel):
    """Manager/User entity."""
    manager_id: int
    name: str
    email: str
    phone: Optional[str] = None
    created_at: Optional[str] = None


class ManagerCreate(BaseModel):
    """For creating a new manager."""
    name: str = Field(min_length=1)
    email: str = Field(pattern=r"^[\w\.-]+@[\w\.-]+\.\w+$")
    phone: Optional[str] = None


class ManagerUpdate(BaseModel):
    """For updating manager fields."""
    name: Optional[str] = None
    email: Optional[str] = Field(default=None, pattern=r"^[\w\.-]+@[\w\.-]+\.\w+$")
    phone: Optional[str] = None


# ============ Alert Lifecycle States ============

class AlertStatus(str, Enum):
    """Alert lifecycle status."""
    PENDING = "PENDING"           # New, unreviewed
    SENT = "SENT"                 # Email sent successfully
    FAILED = "FAILED"             # Email send failed
    ACKNOWLEDGED = "ACKNOWLEDGED" # Manager has seen it
    RESOLVED = "RESOLVED"         # Issue addressed
    DISMISSED = "DISMISSED"       # False positive / ignored


# ============ Incoming Ping Models ============

class Ping(BaseModel):
    """Incoming vehicle ping data."""
    vehicle_id: int
    vehicle_type: str
    speed: float = Field(ge=0)
    fuel_perc: float = Field(ge=0, le=100)
    engine_state: str = Field(pattern="^(ON|OFF)$")
    miles: float = Field(ge=0)
    timestamp: Optional[str] = None  # ISO format, auto-generated if not provided

    def __init__(self, **data):
        if "timestamp" not in data or data["timestamp"] is None:
            data["timestamp"] = datetime.utcnow().isoformat()
        super().__init__(**data)


class PingResponse(BaseModel):
    """Response after processing a ping."""
    id: int
    vehicle_id: int
    speed_alert: bool = False
    unauthorized_alert: bool = False
    fuel_alert_queued: bool = False


# ============ Threshold Models ============

class Threshold(BaseModel):
    """Threshold configuration for a vehicle."""
    vehicle_id: int
    vehicle_type: str
    max_speed: float = Field(gt=0)
    min_fuel_perc: float = Field(ge=0, le=100)
    time_min_fuel: int = Field(ge=1, description="Minutes fuel must be below threshold")
    authorized_time: str = Field(description="Format: HH:MM-HH:MM or comma-separated")
    manager_id: int
    timestamp: Optional[str] = None


class ThresholdCreate(Threshold):
    """For creating a new threshold (vehicle_id generated if not provided)."""
    pass


class ThresholdUpdate(BaseModel):
    """For updating threshold fields (all optional)."""
    vehicle_type: Optional[str] = None
    max_speed: Optional[float] = None
    min_fuel_perc: Optional[float] = None
    time_min_fuel: Optional[int] = None
    authorized_time: Optional[str] = None
    manager_id: Optional[int] = None


# ============ Notification Models ============

class Notification(BaseModel):
    """Notification record."""
    id: int
    manager_id: int
    vehicle_id: int
    timestamp: str
    status: str
    vehicle_type: str
    alert_type: Optional[str] = None
    details: Optional[str] = None
    threshold_snapshot: Optional[str] = None  # JSON snapshot of threshold at time of alert
    acknowledged_by: Optional[int] = None
    acknowledged_at: Optional[str] = None
    resolved_by: Optional[int] = None
    resolved_at: Optional[str] = None
    resolution_notes: Optional[str] = None


class NotificationCreate(BaseModel):
    """For creating a notification record."""
    manager_id: int
    vehicle_id: int
    timestamp: str
    status: str
    vehicle_type: str
    alert_type: str = ""
    details: str = ""


class AlertAcknowledge(BaseModel):
    """Request to acknowledge an alert."""
    manager_id: int
    notes: Optional[str] = None


class AlertResolve(BaseModel):
    """Request to resolve an alert."""
    manager_id: int
    notes: str = Field(min_length=1, description="Resolution notes required")


class AlertDismiss(BaseModel):
    """Request to dismiss an alert."""
    manager_id: int
    notes: Optional[str] = None


# ============ Alert Types ============

class AlertType(str, Enum):
    SPEED = "SPEED_EXCEEDED"
    UNAUTHORIZED = "UNAUTHORIZED_USE"
    LOW_FUEL_PERSISTENT = "LOW_FUEL_PERSISTENT"


class AlertDetail(BaseModel):
    """Details of an alert for email content."""
    vehicle_id: int
    vehicle_type: str
    alert_type: str
    details: str
    timestamp: str
    manager_id: Optional[int] = None
    notification_id: Optional[int] = None