"""
Ping router - handles incoming vehicle telemetry pings with batch writing for high traffic.
"""
from fastapi import APIRouter, HTTPException
from typing import List
import json

from models import Ping, PingResponse
from database import get_connection, INCOMING_RECENT_DB
from config import THRESHOLD_DB
from services.alert_checker import process_immediate_alerts, get_threshold
from services.notification import process_alerts, check_recent_notification


router = APIRouter(prefix="/ping", tags=["Ping"])


@router.post("/", response_model=PingResponse)
async def receive_ping(ping: Ping):
    """
    Receive a vehicle ping.
    1. Save to incoming_recent.db
    2. Check cooldown for all alert types FIRST (don't create alerts if recently notified)
    3. Only create and process alerts if cooldown check passes
    Uses WAL mode for better concurrent performance.
    """
    try:
        # 0. Get threshold for snapshot and checks
        threshold = get_threshold(ping.vehicle_id)
        if not threshold:
            # No threshold configured - just save ping, no alerts
            with get_connection(INCOMING_RECENT_DB) as conn:
                cursor = conn.execute("""
                    INSERT INTO incoming_recent (vehicle_id, vehicle_type, speed, fuel_perc, engine_state, miles, timestamp)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                """, (
                    ping.vehicle_id, ping.vehicle_type, ping.speed, ping.fuel_perc,
                    ping.engine_state, ping.miles, ping.timestamp
                ))
                conn.commit()

            return PingResponse(
                id=cursor.lastrowid,
                vehicle_id=ping.vehicle_id,
                speed_alert=False,
                unauthorized_alert=False,
                fuel_alert_queued=True
            )

        threshold_snapshot = json.dumps(threshold)

        # 1. Save to incoming_recent.db
        with get_connection(INCOMING_RECENT_DB) as conn:
            cursor = conn.execute("""
                INSERT INTO incoming_recent (vehicle_id, vehicle_type, speed, fuel_perc, engine_state, miles, timestamp)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (
                ping.vehicle_id, ping.vehicle_type, ping.speed, ping.fuel_perc,
                ping.engine_state, ping.miles, ping.timestamp
            ))
            conn.commit()
            recent_id = cursor.lastrowid

        # 2. Check cooldown BEFORE creating alerts
        speed_in_cooldown = check_recent_notification(ping.vehicle_id, "SPEED_EXCEEDED")
        unauthorized_in_cooldown = check_recent_notification(ping.vehicle_id, "UNAUTHORIZED_USE")

        # 3. Only check alerts that are NOT in cooldown
        alerts = []

        # Check speed alert (only if not in cooldown)
        if not speed_in_cooldown and ping.speed > threshold["max_speed"]:
            from models import AlertDetail, AlertType
            alerts.append(AlertDetail(
                vehicle_id=ping.vehicle_id,
                vehicle_type=ping.vehicle_type,
                alert_type=AlertType.SPEED.value,
                details=f"Speed {ping.speed} km/h exceeds max {threshold['max_speed']} km/h",
                timestamp=ping.timestamp,
                manager_id=threshold["manager_id"]
            ))

        # Check unauthorized time (only if not in cooldown)
        from services.alert_checker import is_within_authorized_time
        if not unauthorized_in_cooldown and not is_within_authorized_time(threshold["authorized_time"], ping.timestamp):
            from models import AlertDetail, AlertType
            alerts.append(AlertDetail(
                vehicle_id=ping.vehicle_id,
                vehicle_type=ping.vehicle_type,
                alert_type=AlertType.UNAUTHORIZED.value,
                details=f"Vehicle used outside authorized hours: {threshold['authorized_time']}",
                timestamp=ping.timestamp,
                manager_id=threshold["manager_id"]
            ))

        # 4. Process only non-cooldown alerts
        if alerts:
            process_alerts(alerts, threshold_snapshots={ping.vehicle_id: threshold_snapshot})

        # Build response
        speed_alert = len([a for a in alerts if a.alert_type == "SPEED_EXCEEDED"]) > 0
        unauthorized_alert = len([a for a in alerts if a.alert_type == "UNAUTHORIZED_USE"]) > 0

        return PingResponse(
            id=recent_id,
            vehicle_id=ping.vehicle_id,
            speed_alert=speed_alert,
            unauthorized_alert=unauthorized_alert,
            fuel_alert_queued=True
        )

    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/batch")
async def receive_batch(pings: List[Ping]):
    """
    Receive multiple pings in batch.
    For high traffic scenarios where client batches data.
    Uses bulk insert for efficiency.
    """
    try:
        with get_connection(INCOMING_RECENT_DB) as conn:
            conn.execute("BEGIN TRANSACTION")
            ids = []
            try:
                for ping in pings:
                    cursor = conn.execute("""
                        INSERT INTO incoming_recent (vehicle_id, vehicle_type, speed, fuel_perc, engine_state, miles, timestamp)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                    """, (
                        ping.vehicle_id, ping.vehicle_type, ping.speed, ping.fuel_perc,
                        ping.engine_state, ping.miles, ping.timestamp
                    ))
                    ids.append(cursor.lastrowid)
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise

        return {"processed": len(pings), "ids": ids}

    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/stats")
async def get_stats():
    """Get ping statistics."""
    with get_connection(INCOMING_RECENT_DB) as conn:
        cursor = conn.execute("SELECT COUNT(*) as cnt FROM incoming_recent")
        count = cursor.fetchone()["cnt"]
    return {"incoming_recent_count": count}


@router.get("/data")
async def get_data():
    """Get all data from incoming_recent."""
    with get_connection(INCOMING_RECENT_DB) as conn:
        cursor = conn.execute("SELECT * FROM incoming_recent ORDER BY timestamp DESC LIMIT 100")
        rows = cursor.fetchall()
    return {"incoming_recent": [dict(r) for r in rows]}


@router.get("/journal_mode")
async def get_journal_mode():
    """Check current journal mode."""
    with get_connection(INCOMING_RECENT_DB) as conn:
        cursor = conn.execute("PRAGMA journal_mode")
        mode = cursor.fetchone()[0]
    return {"journal_mode": mode}