"""
Notification service - handles SMTP emails and deduplication
"""
import smtplib
import json
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from datetime import datetime, timedelta
from typing import List, Optional

from config import (
    SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASSWORD, SMTP_FROM,
    NOTIFICATION_COOLDOWN_MINUTES, NOTIFICATION_DB
)
from database import get_connection, get_manager_by_id, get_threshold_snapshot
from models import AlertDetail, AlertStatus


def check_recent_notification(vehicle_id: int, alert_type: str) -> bool:
    """
    Check if a similar notification was sent recently.
    Returns True if notification should be skipped (cooldown active).
    Cooldown includes both SENT and FAILED attempts (don't spam retries).
    """
    cutoff_time = datetime.utcnow() - timedelta(minutes=NOTIFICATION_COOLDOWN_MINUTES)

    with get_connection(NOTIFICATION_DB) as conn:
        cursor = conn.execute("""
            SELECT id FROM notifications
            WHERE vehicle_id = ?
            AND alert_type = ?
            AND status IN (?, ?)
            AND timestamp > ?
        """, (vehicle_id, alert_type, "SENT", "FAILED", cutoff_time.isoformat()))

        return cursor.fetchone() is not None


def save_notification(
    manager_id: int,
    vehicle_id: int,
    timestamp: str,
    status: str,
    vehicle_type: str,
    alert_type: str = "",
    details: str = "",
    threshold_snapshot: str = ""
) -> int:
    """Save notification to database and return its ID."""
    with get_connection(NOTIFICATION_DB) as conn:
        cursor = conn.execute("""
            INSERT INTO notifications (manager_id, vehicle_id, timestamp, status, vehicle_type, alert_type, details, threshold_snapshot)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (manager_id, vehicle_id, timestamp, status, vehicle_type, alert_type, details, threshold_snapshot))
        conn.commit()
        return cursor.lastrowid


def send_smtp_email(manager_email: str, alert: AlertDetail) -> bool:
    """
    Send SMTP email for an alert.
    Returns True if sent successfully, False otherwise.
    """
    try:
        msg = MIMEMultipart()
        msg['From'] = SMTP_FROM
        msg['To'] = manager_email
        msg['Subject'] = f"[ALERT] {alert.alert_type} - Vehicle {alert.vehicle_id}"

        body = f"""
        Telematics Alert Notification

        Vehicle ID: {alert.vehicle_id}
        Vehicle Type: {alert.vehicle_type}
        Alert Type: {alert.alert_type}
        Details: {alert.details}
        Timestamp: {alert.timestamp}

        Please take appropriate action.

        ---
        Telematics Alert Rule Engine
        MotorQ
        """

        msg.attach(MIMEText(body, 'plain'))

        with smtplib.SMTP(SMTP_HOST, SMTP_PORT) as server:
            server.starttls()
            server.login(SMTP_USER, SMTP_PASSWORD)
            server.send_message(msg)

        return True
    except Exception as e:
        print(f"Failed to send email: {e}")
        return False


def get_manager_email(manager_id: int) -> Optional[str]:
    """
    Get manager email from managers table.
    Returns None if manager not found.
    """
    manager = get_manager_by_id(manager_id)
    if manager:
        return manager.get("email")
    return None


def process_alert(alert: AlertDetail, threshold_snapshot: str = "") -> dict:
    """
    Process an alert: check dedup, save notification, send email.
    Stores threshold_snapshot so manager changes don't affect pending alerts.
    Returns dict with status and notification_id.
    """
    result = {
        "alert_type": alert.alert_type,
        "vehicle_id": alert.vehicle_id,
        "notification_id": None,
        "status": "skipped",
        "email_sent": False
    }

    # Check cooldown
    if check_recent_notification(alert.vehicle_id, alert.alert_type):
        # Save as skipped notification
        notif_id = save_notification(
            manager_id=alert.manager_id or 0,
            vehicle_id=alert.vehicle_id,
            timestamp=alert.timestamp,
            status=AlertStatus.DISMISSED.value,  # Use DISMISSED for cooldown skips
            vehicle_type=alert.vehicle_type,
            alert_type=alert.alert_type,
            details=f"Skipped: cooldown active. {alert.details}",
            threshold_snapshot=threshold_snapshot
        )
        result["status"] = "skipped_cooldown"
        result["notification_id"] = notif_id
        return result

    # Get manager email
    manager_email = get_manager_email(alert.manager_id) if alert.manager_id else None

    if not manager_email:
        # Save failed notification
        notif_id = save_notification(
            manager_id=alert.manager_id or 0,
            vehicle_id=alert.vehicle_id,
            timestamp=alert.timestamp,
            status=AlertStatus.PENDING.value,  # Pending - no valid email
            vehicle_type=alert.vehicle_type,
            alert_type=alert.alert_type,
            details=alert.details,
            threshold_snapshot=threshold_snapshot
        )
        result["status"] = "no_manager_email"
        result["notification_id"] = notif_id
        return result

    # Send email
    email_sent = send_smtp_email(manager_email, alert)

    # Save notification - FAILED if email didn't send, SENT if it did
    status = AlertStatus.SENT.value if email_sent else AlertStatus.FAILED.value
    notif_id = save_notification(
        manager_id=alert.manager_id,
        vehicle_id=alert.vehicle_id,
        timestamp=alert.timestamp,
        status=status,
        vehicle_type=alert.vehicle_type,
        alert_type=alert.alert_type,
        details=alert.details,
        threshold_snapshot=threshold_snapshot
    )

    result["notification_id"] = notif_id
    result["status"] = status
    result["email_sent"] = email_sent

    return result


def process_alerts(alerts: List[AlertDetail], threshold_snapshots: dict = None) -> List[dict]:
    """
    Process multiple alerts with optional threshold snapshots.
    threshold_snapshots: dict mapping vehicle_id -> json snapshot string
    """
    snapshots = threshold_snapshots or {}
    results = []
    for alert in alerts:
        snapshot = snapshots.get(alert.vehicle_id, "")
        result = process_alert(alert, threshold_snapshot=snapshot)
        results.append(result)
    return results