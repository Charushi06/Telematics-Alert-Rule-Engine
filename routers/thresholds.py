"""
Thresholds router - CRUD for threshold configurations
"""
from fastapi import APIRouter, HTTPException
from typing import List, Optional
from datetime import datetime

from models import Threshold, ThresholdCreate, ThresholdUpdate
from database import get_connection
from config import THRESHOLD_DB


router = APIRouter(prefix="/thresholds", tags=["Thresholds"])


@router.post("/", response_model=Threshold)
async def create_threshold(threshold: ThresholdCreate):
    """Create a new threshold configuration for a vehicle."""
    try:
        timestamp = datetime.utcnow().isoformat()

        with get_connection(THRESHOLD_DB) as conn:
            cursor = conn.execute("""
                INSERT INTO thresholds (vehicle_id, vehicle_type, max_speed, min_fuel_perc, time_min_fuel, authorized_time, manager_id, timestamp)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                threshold.vehicle_id,
                threshold.vehicle_type,
                threshold.max_speed,
                threshold.min_fuel_perc,
                threshold.time_min_fuel,
                threshold.authorized_time,
                threshold.manager_id,
                timestamp
            ))
            conn.commit()

        return threshold

    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/", response_model=List[Threshold])
async def list_thresholds():
    """List all threshold configurations."""
    with get_connection(THRESHOLD_DB) as conn:
        cursor = conn.execute("SELECT * FROM thresholds ORDER BY vehicle_id")
        rows = cursor.fetchall()
        return [dict(row) for row in rows]


@router.get("/{vehicle_id}", response_model=Threshold)
async def get_threshold(vehicle_id: int):
    """Get threshold configuration for a specific vehicle."""
    with get_connection(THRESHOLD_DB) as conn:
        cursor = conn.execute(
            "SELECT * FROM thresholds WHERE vehicle_id = ?",
            (vehicle_id,)
        )
        row = cursor.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Vehicle threshold not found")
        return dict(row)


@router.put("/{vehicle_id}", response_model=Threshold)
async def update_threshold(vehicle_id: int, update: ThresholdUpdate):
    """Update threshold configuration for a vehicle."""
    # Build dynamic update query
    updates = []
    values = []

    if update.vehicle_type is not None:
        updates.append("vehicle_type = ?")
        values.append(update.vehicle_type)
    if update.max_speed is not None:
        updates.append("max_speed = ?")
        values.append(update.max_speed)
    if update.min_fuel_perc is not None:
        updates.append("min_fuel_perc = ?")
        values.append(update.min_fuel_perc)
    if update.time_min_fuel is not None:
        updates.append("time_min_fuel = ?")
        values.append(update.time_min_fuel)
    if update.authorized_time is not None:
        updates.append("authorized_time = ?")
        values.append(update.authorized_time)
    if update.manager_id is not None:
        updates.append("manager_id = ?")
        values.append(update.manager_id)

    if not updates:
        raise HTTPException(status_code=400, detail="No fields to update")

    # Add timestamp update
    updates.append("timestamp = ?")
    values.append(datetime.utcnow().isoformat())
    values.append(vehicle_id)

    with get_connection(THRESHOLD_DB) as conn:
        query = f"UPDATE thresholds SET {', '.join(updates)} WHERE vehicle_id = ?"
        cursor = conn.execute(query, values)
        conn.commit()

        if cursor.rowcount == 0:
            raise HTTPException(status_code=404, detail="Vehicle threshold not found")

    # Return updated record
    return await get_threshold(vehicle_id)


@router.delete("/{vehicle_id}")
async def delete_threshold(vehicle_id: int):
    """Delete threshold configuration for a vehicle."""
    with get_connection(THRESHOLD_DB) as conn:
        cursor = conn.execute("DELETE FROM thresholds WHERE vehicle_id = ?", (vehicle_id,))
        conn.commit()

        if cursor.rowcount == 0:
            raise HTTPException(status_code=404, detail="Vehicle threshold not found")

    return {"message": f"Threshold for vehicle {vehicle_id} deleted"}