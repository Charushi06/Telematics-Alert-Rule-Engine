"""
Archiver service - moves old data from recent to old database
"""
from datetime import datetime, timedelta
from database import get_connection
from config import INCOMING_RECENT_DB, INCOMING_OLD_DB, THRESHOLD_DB, ARCHIVE_INTERVAL_MINUTES


def get_max_fuel_duration() -> int:
    """Get the maximum time_min_fuel across all vehicles."""
    with get_connection(THRESHOLD_DB) as conn:
        cursor = conn.execute("SELECT MAX(time_min_fuel) as max_dur FROM thresholds")
        row = cursor.fetchone()
        return row["max_dur"] if row and row["max_dur"] else 0


def get_vehicle_fuel_duration(vehicle_id: int) -> int:
    """Get the time_min_fuel for a specific vehicle."""
    with get_connection(THRESHOLD_DB) as conn:
        cursor = conn.execute(
            "SELECT time_min_fuel FROM thresholds WHERE vehicle_id = ?",
            (vehicle_id,)
        )
        row = cursor.fetchone()
        return row["time_min_fuel"] if row else 0


def get_archive_cutoff_for_vehicle(vehicle_id: int) -> datetime:
    """
    Get the oldest timestamp to keep for a vehicle.
    Must keep at least 2x time_min_fuel to detect persistence.
    """
    vehicle_duration = get_vehicle_fuel_duration(vehicle_id)
    # Keep enough data for 2x the persistence threshold (for gap detection)
    min_keep = max(vehicle_duration * 2, ARCHIVE_INTERVAL_MINUTES)
    return datetime.utcnow() - timedelta(minutes=min_keep)


def archive_old_data():
    """
    Move pings from recent to old database.
    Per-vehicle: only archive records older than max(time_min_fuel*2, ARCHIVE_INTERVAL_MINUTES).
    This ensures fuel persistence checks always have enough data.
    """
    results = []

    with get_connection(INCOMING_RECENT_DB) as conn_recent:
        # Get all vehicle_ids in recent
        cursor = conn_recent.execute("SELECT DISTINCT vehicle_id FROM incoming_recent")
        vehicle_ids = [row["vehicle_id"] for row in cursor.fetchall()]

        for vehicle_id in vehicle_ids:
            cutoff = get_archive_cutoff_for_vehicle(vehicle_id)
            cutoff_iso = cutoff.isoformat()

            # Get old records for this vehicle
            cursor = conn_recent.execute("""
                SELECT * FROM incoming_recent
                WHERE vehicle_id = ? AND timestamp < ?
            """, (vehicle_id, cutoff_iso))
            rows = cursor.fetchall()

            if not rows:
                continue

            # Insert into old DB
            with get_connection(INCOMING_OLD_DB) as conn_old:
                for row in rows:
                    conn_old.execute("""
                        INSERT INTO incoming_old (vehicle_id, vehicle_type, speed, fuel_perc, engine_state, miles, timestamp)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                    """, (
                        row["vehicle_id"],
                        row["vehicle_type"],
                        row["speed"],
                        row["fuel_perc"],
                        row["engine_state"],
                        row["miles"],
                        row["timestamp"]
                    ))
                conn_old.commit()

            # Delete from recent
            conn_recent.execute(
                "DELETE FROM incoming_recent WHERE vehicle_id = ? AND timestamp < ?",
                (vehicle_id, cutoff_iso)
            )

            results.append({"vehicle_id": vehicle_id, "moved": len(rows)})

    total_moved = sum(r["moved"] for r in results)
    return {"moved": total_moved, "details": results}


def cleanup_old_data(days: int = 90):
    """
    Clean up data older than X days from incoming_old.
    Call periodically to prevent unbounded growth.
    """
    cutoff_time = datetime.utcnow() - timedelta(days=days)
    cutoff_iso = cutoff_time.isoformat()

    with get_connection(INCOMING_OLD_DB) as conn:
        cursor = conn.execute("""
            DELETE FROM incoming_old WHERE timestamp < ?
        """, (cutoff_iso,))
        conn.commit()
        return {"deleted": cursor.rowcount}