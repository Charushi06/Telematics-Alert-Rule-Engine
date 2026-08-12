"""
Notifications router - view and manage notification history with alert lifecycle
"""
from fastapi import APIRouter, HTTPException
from typing import List, Optional
from datetime import datetime
from pydantic import BaseModel

from models import (
    Notification,
    AlertAcknowledge,
    AlertResolve,
    AlertDismiss,
    AlertStatus
)
from database import get_connection, get_manager_by_id, NOTIFICATION_DB
from config import NOTIFICATION_DB as NOTIF_DB_PATH


router = APIRouter(prefix="/notifications", tags=["Notifications"])


class AlertReopen(BaseModel):
    """Request to reopen an alert."""
    manager_id: int


@router.get("/", response_model=List[Notification])
async def list_notifications(
    vehicle_id: Optional[int] = None,
    manager_id: Optional[int] = None,
    status: Optional[str] = None,
    alert_type: Optional[str] = None,
    limit: int = 100,
    
):
    """List notifications with optional filters."""
    query = "SELECT * FROM notifications WHERE 1=1"
    params = []

    if vehicle_id is not None:
        query += " AND vehicle_id = ?"
        params.append(vehicle_id)
    if manager_id is not None:
        query += " AND manager_id = ?"
        params.append(manager_id)
    if status is not None:
        query += " AND status = ?"
        params.append(status)
    if alert_type is not None:
        query += " AND alert_type = ?"
        params.append(alert_type)

    query += " ORDER BY timestamp DESC LIMIT ?"
    params.append(limit)

    with get_connection(NOTIFICATION_DB) as conn:
        cursor = conn.execute(query, params)
        rows = cursor.fetchall()
        return [dict(row) for row in rows]


@router.get("/pending")
async def list_pending_notifications(manager_id: Optional[int] = None, limit: int = 50):
    """
    List all pending (unacknowledged) alerts.
    Useful for dashboard to show active alerts needing attention.
    """
    query = "SELECT * FROM notifications WHERE status = ?"
    params = [AlertStatus.PENDING.value]

    if manager_id is not None:
        query += " AND manager_id = ?"
        params.append(manager_id)

    query += " ORDER BY timestamp DESC LIMIT ?"
    params.append(limit)

    with get_connection(NOTIFICATION_DB) as conn:
        cursor = conn.execute(query, params)
        rows = cursor.fetchall()
        return {
            "total": len(rows),
            "notifications": [dict(row) for row in rows]
        }


@router.get("/{notification_id}", response_model=Notification)
async def get_notification(notification_id: int):
    """Get a specific notification by ID."""
    with get_connection(NOTIFICATION_DB) as conn:
        cursor = conn.execute(
            "SELECT * FROM notifications WHERE id = ?",
            (notification_id,)
        )
        row = cursor.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Notification not found")
        return dict(row)


@router.get("/vehicle/{vehicle_id}", response_model=List[Notification])
async def get_vehicle_notifications(
    vehicle_id: int,
    status: Optional[str] = None,
    limit: int = 50
):
    """Get all notifications for a specific vehicle."""
    query = "SELECT * FROM notifications WHERE vehicle_id = ?"
    params = [vehicle_id]

    if status:
        query += " AND status = ?"
        params.append(status)

    query += " ORDER BY timestamp DESC LIMIT ?"
    params.append(limit)

    with get_connection(NOTIFICATION_DB) as conn:
        cursor = conn.execute(query, params)
        rows = cursor.fetchall()
        return [dict(row) for row in rows]


@router.get("/manager/{manager_id}", response_model=List[Notification])
async def get_manager_notifications(
    manager_id: int,
    status: Optional[str] = None,
    limit: int = 50
):
    """Get all notifications assigned to a specific manager."""
    manager = get_manager_by_id(manager_id)
    if not manager:
        raise HTTPException(status_code=404, detail="Manager not found")

    query = "SELECT * FROM notifications WHERE manager_id = ?"
    params = [manager_id]

    if status:
        query += " AND status = ?"
        params.append(status)

    query += " ORDER BY timestamp DESC LIMIT ?"
    params.append(limit)

    with get_connection(NOTIFICATION_DB) as conn:
        cursor = conn.execute(query, params)
        rows = cursor.fetchall()
        return [dict(row) for row in rows]


# ============ Alert Lifecycle Endpoints ============

@router.post("/{notification_id}/acknowledge")
async def acknowledge_alert(notification_id: int, action: AlertAcknowledge):
    """
    Acknowledge an alert - manager has seen it and is working on it.
    Only PENDING alerts can be acknowledged.
    """
    manager = get_manager_by_id(action.manager_id)
    if not manager:
        raise HTTPException(status_code=404, detail="Manager not found")

    with get_connection(NOTIFICATION_DB) as conn:
        # Get current notification
        cursor = conn.execute(
            "SELECT * FROM notifications WHERE id = ?",
            (notification_id,)
        )
        row = cursor.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Notification not found")

        if row["status"] != AlertStatus.PENDING.value:
            raise HTTPException(
                status_code=400,
                detail=f"Cannot acknowledge alert with status '{row['status']}'. Only PENDING alerts can be acknowledged."
            )

        # Update notification
        acknowledged_at = datetime.utcnow().isoformat()
        conn.execute("""
            UPDATE notifications
            SET status = ?, acknowledged_by = ?, acknowledged_at = ?
            WHERE id = ?
        """, (AlertStatus.ACKNOWLEDGED.value, action.manager_id, acknowledged_at, notification_id))
        conn.commit()

    return {
        "message": "Alert acknowledged",
        "notification_id": notification_id,
        "acknowledged_by": action.manager_id,
        "acknowledged_at": acknowledged_at
    }


@router.post("/{notification_id}/resolve")
async def resolve_alert(notification_id: int, action: AlertResolve):
    """
    Resolve an alert - issue has been addressed.
    Only ACKNOWLEDGED alerts can be resolved.
    Requires resolution notes.
    """
    manager = get_manager_by_id(action.manager_id)
    if not manager:
        raise HTTPException(status_code=404, detail="Manager not found")

    with get_connection(NOTIFICATION_DB) as conn:
        # Get current notification
        cursor = conn.execute(
            "SELECT * FROM notifications WHERE id = ?",
            (notification_id,)
        )
        row = cursor.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Notification not found")

        if row["status"] == AlertStatus.RESOLVED.value:
            raise HTTPException(status_code=400, detail="Alert is already resolved")

        if row["status"] == AlertStatus.DISMISSED.value:
            raise HTTPException(status_code=400, detail="Cannot resolve a dismissed alert")

        # Update notification
        resolved_at = datetime.utcnow().isoformat()
        conn.execute("""
            UPDATE notifications
            SET status = ?, resolved_by = ?, resolved_at = ?, resolution_notes = ?
            WHERE id = ?
        """, (
            AlertStatus.RESOLVED.value,
            action.manager_id,
            resolved_at,
            action.notes,
            notification_id
        ))
        conn.commit()

    return {
        "message": "Alert resolved",
        "notification_id": notification_id,
        "resolved_by": action.manager_id,
        "resolved_at": resolved_at,
        "resolution_notes": action.notes
    }


@router.post("/{notification_id}/dismiss")
async def dismiss_alert(notification_id: int, action: AlertDismiss):
    """
    Dismiss an alert - false positive or intentional ignore.
    Can dismiss PENDING or ACKNOWLEDGED alerts.
    """
    manager = get_manager_by_id(action.manager_id)
    if not manager:
        raise HTTPException(status_code=404, detail="Manager not found")

    with get_connection(NOTIFICATION_DB) as conn:
        # Get current notification
        cursor = conn.execute(
            "SELECT * FROM notifications WHERE id = ?",
            (notification_id,)
        )
        row = cursor.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Notification not found")

        if row["status"] == AlertStatus.RESOLVED.value:
            raise HTTPException(status_code=400, detail="Cannot dismiss a resolved alert")

        # Update notification
        dismissed_at = datetime.utcnow().isoformat()
        conn.execute("""
            UPDATE notifications
            SET status = ?, resolved_by = ?, resolved_at = ?, resolution_notes = ?
            WHERE id = ?
        """, (
            AlertStatus.DISMISSED.value,
            action.manager_id,
            dismissed_at,
            action.notes or "Dismissed by manager",
            notification_id
        ))
        conn.commit()

    return {
        "message": "Alert dismissed",
        "notification_id": notification_id,
        "dismissed_by": action.manager_id,
        "dismissed_at": dismissed_at
    }


@router.post("/{notification_id}/reopen")
async def reopen_alert(notification_id: int, action: AlertReopen):
    """
    Reopen a resolved or dismissed alert - start fresh.
    Only RESOLVED or DISMISSED alerts can be reopened.
    """
    manager = get_manager_by_id(action.manager_id)
    if not manager:
        raise HTTPException(status_code=404, detail="Manager not found")

    with get_connection(NOTIFICATION_DB) as conn:
        cursor = conn.execute(
            "SELECT * FROM notifications WHERE id = ?",
            (notification_id,)
        )
        row = cursor.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Notification not found")

        if row["status"] not in [AlertStatus.RESOLVED.value, AlertStatus.DISMISSED.value]:
            raise HTTPException(
                status_code=400,
                detail=f"Cannot reopen alert with status '{row['status']}'"
            )

        conn.execute("""
            UPDATE notifications
            SET status = ?,
                acknowledged_by = NULL,
                acknowledged_at = NULL,
                resolved_by = NULL,
                resolved_at = NULL,
                resolution_notes = NULL
            WHERE id = ?
        """, (AlertStatus.PENDING.value, notification_id))
        conn.commit()

    return {
        "message": "Alert reopened",
        "notification_id": notification_id,
        "new_status": AlertStatus.PENDING.value
    }


@router.get("/stats/summary")
async def get_notification_stats(
    manager_id: Optional[int] = None
):
    """
    Get notification statistics - counts by status.
    Useful for dashboard.
    """
    where_clause = "WHERE 1=1"
    params = []

    if manager_id is not None:
        where_clause += " AND manager_id = ?"
        params.append(manager_id)

    with get_connection(NOTIFICATION_DB) as conn:
        # Get counts by status
        cursor = conn.execute(f"""
            SELECT status, COUNT(*) as count
            FROM notifications
            {where_clause}
            GROUP BY status
        """, params)
        status_counts = {row["status"]: row["count"] for row in cursor.fetchall()}

        # Get counts by alert type
        cursor = conn.execute(f"""
            SELECT alert_type, COUNT(*) as count
            FROM notifications
            {where_clause}
            GROUP BY alert_type
        """, params)
        alert_type_counts = {row["alert_type"]: row["count"] for row in cursor.fetchall()}

        # Total
        cursor = conn.execute(f"""
            SELECT COUNT(*) as total FROM notifications {where_clause}
        """, params)
        total = cursor.fetchone()["total"]

    return {
        "total": total,
        "by_status": {
            "pending": status_counts.get(AlertStatus.PENDING.value, 0),
            "acknowledged": status_counts.get(AlertStatus.ACKNOWLEDGED.value, 0),
            "resolved": status_counts.get(AlertStatus.RESOLVED.value, 0),
            "dismissed": status_counts.get(AlertStatus.DISMISSED.value, 0)
        },
        "by_alert_type": alert_type_counts
    }