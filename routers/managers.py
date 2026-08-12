"""
Managers router - CRUD for manager accounts
"""
from fastapi import APIRouter, HTTPException
from typing import List, Optional
from datetime import datetime

from models import Manager, ManagerCreate, ManagerUpdate
from database import get_connection, get_manager_by_id
from config import THRESHOLD_DB


router = APIRouter(prefix="/managers", tags=["Managers"])


@router.post("/", response_model=Manager, status_code=201)
async def create_manager(manager: ManagerCreate):
    """Create a new manager."""
    try:
        created_at = datetime.utcnow().isoformat()

        with get_connection(THRESHOLD_DB) as conn:
            cursor = conn.execute("""
                INSERT INTO managers (name, email, phone, created_at)
                VALUES (?, ?, ?, ?)
            """, (
                manager.name,
                manager.email,
                manager.phone,
                created_at
            ))
            conn.commit()
            manager_id = cursor.lastrowid

        return Manager(
            manager_id=manager_id,
            name=manager.name,
            email=manager.email,
            phone=manager.phone,
            created_at=created_at
        )

    except Exception as e:
        if "UNIQUE constraint failed: email" in str(e):
            raise HTTPException(status_code=400, detail="Email already registered")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/", response_model=List[Manager])
async def list_managers(limit: int = 100):
    """List all managers."""
    with get_connection(THRESHOLD_DB) as conn:
        cursor = conn.execute("SELECT * FROM managers ORDER BY manager_id LIMIT ?", (limit,))
        rows = cursor.fetchall()
        return [dict(row) for row in rows]


@router.get("/{manager_id}", response_model=Manager)
async def get_manager(manager_id: int):
    """Get a specific manager by ID."""
    manager = get_manager_by_id(manager_id)
    if not manager:
        raise HTTPException(status_code=404, detail="Manager not found")
    return manager


@router.put("/{manager_id}", response_model=Manager)
async def update_manager(manager_id: int, update: ManagerUpdate):
    """Update a manager's details."""
    manager = get_manager_by_id(manager_id)
    if not manager:
        raise HTTPException(status_code=404, detail="Manager not found")

    # Build dynamic update
    updates = []
    values = []

    if update.name is not None:
        updates.append("name = ?")
        values.append(update.name)
    if update.email is not None:
        updates.append("email = ?")
        values.append(update.email)
    if update.phone is not None:
        updates.append("phone = ?")
        values.append(update.phone)

    if not updates:
        raise HTTPException(status_code=400, detail="No fields to update")

    values.append(manager_id)

    try:
        with get_connection(THRESHOLD_DB) as conn:
            query = f"UPDATE managers SET {', '.join(updates)} WHERE manager_id = ?"
            conn.execute(query, values)
            conn.commit()
    except Exception as e:
        if "UNIQUE constraint failed: email" in str(e):
            raise HTTPException(status_code=400, detail="Email already registered")
        raise HTTPException(status_code=500, detail=str(e))

    return await get_manager(manager_id)


@router.delete("/{manager_id}")
async def delete_manager(manager_id: int):
    """Delete a manager."""
    manager = get_manager_by_id(manager_id)
    if not manager:
        raise HTTPException(status_code=404, detail="Manager not found")

    # Check if manager has assigned thresholds
    with get_connection(THRESHOLD_DB) as conn:
        cursor = conn.execute(
            "SELECT COUNT(*) as count FROM thresholds WHERE manager_id = ?",
            (manager_id,)
        )
        if cursor.fetchone()["count"] > 0:
            raise HTTPException(
                status_code=400,
                detail="Cannot delete manager with assigned thresholds. Reassign first."
            )

    with get_connection(THRESHOLD_DB) as conn:
        conn.execute("DELETE FROM managers WHERE manager_id = ?", (manager_id,))
        conn.commit()

    return {"message": f"Manager {manager_id} deleted"}


@router.get("/{manager_id}/vehicles")
async def get_manager_vehicles(manager_id: int):
    """Get all vehicles assigned to a manager."""
    manager = get_manager_by_id(manager_id)
    if not manager:
        raise HTTPException(status_code=404, detail="Manager not found")

    with get_connection(THRESHOLD_DB) as conn:
        cursor = conn.execute(
            "SELECT * FROM thresholds WHERE manager_id = ?",
            (manager_id,)
        )
        rows = cursor.fetchall()
        return {"manager_id": manager_id, "vehicles": [dict(row) for row in rows]}