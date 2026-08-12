"""
Alert checking service for Telematics Alert Rule Engine
"""
from datetime import datetime, time as dt_time
from typing import List, Optional, Tuple
from database import get_connection, get_manager_by_id, get_threshold_snapshot
from config import THRESHOLD_DB, INCOMING_RECENT_DB
from models import AlertDetail, AlertType
import json


def get_threshold(vehicle_id: int) -> Optional[dict]:
    """Get threshold config for a vehicle."""
    with get_connection(THRESHOLD_DB) as conn:
        cursor = conn.execute(
            "SELECT * FROM thresholds WHERE vehicle_id = ?",
            (vehicle_id,)
        )
        row = cursor.fetchone()
        return dict(row) if row else None


def parse_time_str(time_str: str) -> Optional[dt_time]:
    """Parse HH:MM or H:MM time string to time object."""
    time_str = time_str.strip()
    formats = ["%H:%M:%S", "%H:%M", "%H:%M:%S.%f"]

    for fmt in formats:
        try:
            return datetime.strptime(time_str, fmt).time()
        except ValueError:
            continue

    return None


def parse_authorized_time(auth_time_str: str) -> List[dict]:
    """
    Parse authorized_time string into list of time windows.
    Format: "HH:MM-HH:MM,HH:MM-HH:MM" or single "HH:MM-HH:MM"
    Handles overnight windows like "22:00-06:00"
    Returns list of dicts with start_time, end_time, is_overnight.
    """
    if not auth_time_str or auth_time_str.strip() == "":
        return []  # No restrictions if empty

    windows = []
    for window in auth_time_str.split(","):
        window = window.strip()
        if "-" not in window:
            continue

        try:
            start_str, end_str = window.split("-", 1)
            start = parse_time_str(start_str.strip())
            end = parse_time_str(end_str.strip())

            if start is None or end is None:
                continue

            # Handle overnight window (e.g., "22:00-06:00")
            is_overnight = end < start

            windows.append({
                "start": start,
                "end": end,
                "overnight": is_overnight
            })
        except Exception:
            continue

    return windows


def parse_timestamp(ts_str: str) -> Optional[datetime]:
    """Parse timestamp string to datetime, handling various formats."""
    if not ts_str:
        return None

    ts_str = ts_str.strip().replace(" ", "T")

    formats = [
        "%Y-%m-%dT%H:%M:%S.%f",
        "%Y-%m-%dT%H:%M:%S",
        "%Y-%m-%dT%H:%M",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%Y-%m-%d"
    ]

    for fmt in formats:
        try:
            return datetime.strptime(ts_str, fmt)
        except ValueError:
            continue

    # Try ISO format as fallback
    try:
        return datetime.fromisoformat(ts_str)
    except ValueError:
        return None


def is_within_authorized_time(authorized_time: str, timestamp: str) -> bool:
    """
    Check if timestamp falls within authorized time windows.
    Uses .time() comparison for clean, simple logic.
    Handles both normal windows (09:00-17:00) and overnight windows (22:00-06:00).
    """
    if not authorized_time or authorized_time.strip() == "":
        return True  # No restrictions

    ping_dt = parse_timestamp(timestamp)
    if ping_dt is None:
        return True  # Can't parse, assume authorized to avoid false alerts

    ping_time = ping_dt.time()
    windows = parse_authorized_time(authorized_time)

    if not windows:
        return True  # No windows defined = always authorized

    for window in windows:
        if window["overnight"]:
            # Overnight window: check if time is >= start OR <= end
            if ping_time >= window["start"] or ping_time <= window["end"]:
                return True
        else:
            # Normal window: check if time is between start and end
            if window["start"] <= ping_time <= window["end"]:
                return True

    return False


def check_speed_alert(speed: float, max_speed: float) -> bool:
    """Check if speed exceeds threshold."""
    if speed is None or max_speed is None:
        return False
    return speed > max_speed


def check_fuel_persistence(vehicle_id: int) -> List[AlertDetail]:
    """
    Check if fuel has been below threshold for continuous X minutes.
    Queries incoming_recent.db for recent entries of the vehicle.
    """
    alerts = []
    threshold = get_threshold(vehicle_id)
    if not threshold:
        return alerts

    min_fuel_perc = threshold["min_fuel_perc"]
    time_min_fuel = threshold["time_min_fuel"]
    manager_id = threshold["manager_id"]
    threshold_snapshot = json.dumps(threshold)  # Store snapshot

    if time_min_fuel <= 0 or min_fuel_perc < 0:
        return alerts

    # Get recent pings for this vehicle
    with get_connection(INCOMING_RECENT_DB) as conn:
        cursor = conn.execute("""
            SELECT * FROM incoming_recent
            WHERE vehicle_id = ?
            ORDER BY timestamp DESC
        """, (vehicle_id,))
        rows = cursor.fetchall()

    if not rows:
        return alerts

    # Find continuous sequence of low fuel readings
    low_fuel_readings = []

    for row in rows:
        fuel = row["fuel_perc"]
        ts = parse_timestamp(row["timestamp"])

        if ts is None:
            continue

        if fuel < min_fuel_perc:
            low_fuel_readings.append({"timestamp": ts, "fuel": fuel, "row": row})

    if len(low_fuel_readings) < 2:
        return alerts

    # Check for continuous readings with gap detection
    sorted_readings = sorted(low_fuel_readings, key=lambda x: x["timestamp"])

    continuous_readings = []
    for i, reading in enumerate(sorted_readings):
        if i == 0:
            continuous_readings.append(reading)
        else:
            gap = (reading["timestamp"] - sorted_readings[i-1]["timestamp"]).total_seconds() / 60
            if gap <= 5:  # 5 minute gap tolerance
                continuous_readings.append(reading)
            else:
                # Gap too large, start fresh
                continuous_readings = [reading]

    if len(continuous_readings) >= 2:
        oldest_cont = min(r["timestamp"] for r in continuous_readings)
        newest_cont = max(r["timestamp"] for r in continuous_readings)
        duration_cont = (newest_cont - oldest_cont).total_seconds() / 60

        if duration_cont >= time_min_fuel:
            avg_fuel = sum(r["fuel"] for r in continuous_readings) / len(continuous_readings)
            alerts.append(AlertDetail(
                vehicle_id=vehicle_id,
                vehicle_type=threshold["vehicle_type"],
                alert_type=AlertType.LOW_FUEL_PERSISTENT.value,
                details=f"Fuel at {avg_fuel:.1f}% (below {min_fuel_perc}%) for {duration_cont:.1f} minutes (threshold: {time_min_fuel} min)",
                timestamp=datetime.utcnow().isoformat(),
                manager_id=manager_id
            ))

    return alerts


def process_immediate_alerts(vehicle_id: int, speed: float, timestamp: str, vehicle_type: str) -> List[AlertDetail]:
    """
    Process speed and unauthorized time checks immediately.
    Called when ping is received.
    Stores threshold snapshot for each alert.
    """
    alerts = []
    threshold = get_threshold(vehicle_id)

    if not threshold:
        # No threshold configured - no alerts possible
        return alerts

    manager_id = threshold["manager_id"]
    threshold_snapshot = json.dumps(threshold)  # Store snapshot at alert time

    # Check speed
    if check_speed_alert(speed, threshold["max_speed"]):
        alerts.append(AlertDetail(
            vehicle_id=vehicle_id,
            vehicle_type=vehicle_type,
            alert_type=AlertType.SPEED.value,
            details=f"Speed {speed} km/h exceeds max {threshold['max_speed']} km/h",
            timestamp=timestamp,
            manager_id=manager_id
        ))

    # Check authorized time
    if not is_within_authorized_time(threshold["authorized_time"], timestamp):
        alerts.append(AlertDetail(
            vehicle_id=vehicle_id,
            vehicle_type=vehicle_type,
            alert_type=AlertType.UNAUTHORIZED.value,
            details=f"Vehicle used outside authorized hours: {threshold['authorized_time']}",
            timestamp=timestamp,
            manager_id=manager_id
        ))

    return alerts


def get_vehicles_needing_fuel_check() -> List[int]:
    """Get list of all vehicle IDs that have thresholds configured."""
    with get_connection(THRESHOLD_DB) as conn:
        cursor = conn.execute("SELECT vehicle_id FROM thresholds")
        return [row["vehicle_id"] for row in cursor.fetchall()]
    