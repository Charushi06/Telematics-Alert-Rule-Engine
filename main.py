"""
FastAPI main application - Telematics Alert Rule Engine
"""
from fastapi import FastAPI
from contextlib import asynccontextmanager
import asyncio

from database import init_all_databases
from routers import ping, thresholds, notifications, managers, admin
from services.alert_checker import check_fuel_persistence, get_threshold
from services.notification import process_alerts
from services.archiver import archive_old_data
from database import get_connection
from config import FUEL_CHECK_INTERVAL_SECONDS, THRESHOLD_DB
import json


# Background task for fuel persistence checks
async def fuel_checker_task():
    """Background task to check fuel persistence periodically."""
    while True:
        try:
            await asyncio.sleep(FUEL_CHECK_INTERVAL_SECONDS)

            # Get all unique vehicle_ids from thresholds
            with get_connection(THRESHOLD_DB) as conn:
                cursor = conn.execute("SELECT vehicle_id FROM thresholds")
                vehicle_ids = [row["vehicle_id"] for row in cursor.fetchall()]

            # Check fuel for each vehicle
            for vehicle_id in vehicle_ids:
                # Get threshold snapshot for this vehicle
                threshold = get_threshold(vehicle_id)
                threshold_snapshot = json.dumps(threshold) if threshold else ""

                alerts = check_fuel_persistence(vehicle_id)
                if alerts:
                    process_alerts(alerts, threshold_snapshots={vehicle_id: threshold_snapshot})

        except Exception as e:
            print(f"Fuel checker error: {e}")


# Background task for archiving old data
async def archiver_task():
    """Background task to archive old pings periodically."""
    while True:
        try:
            await asyncio.sleep(300)  # Run every 5 minutes
            result = archive_old_data()
            if result["moved"] > 0:
                print(f"Archived {result['moved']} old records")
        except Exception as e:
            print(f"Archiver error: {e}")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize databases and start background tasks."""
    # Initialize all databases
    init_all_databases()

    # Start background tasks
    fuel_task = asyncio.create_task(fuel_checker_task())
    archive_task = asyncio.create_task(archiver_task())

    print("Telematics Alert Rule Engine started")
    yield

    # Cleanup
    fuel_task.cancel()
    archive_task.cancel()
    print("Telematics Alert Rule Engine stopped")


app = FastAPI(
    title="Telematics Alert Rule Engine",
    description="Real-time vehicle monitoring with speed, time, and fuel alerts + manager lifecycle",
    version="1.2.0",
    lifespan=lifespan
)

# Include routers
app.include_router(ping.router)
app.include_router(thresholds.router)
app.include_router(notifications.router)
app.include_router(managers.router)
app.include_router(admin.router)


@app.get("/")
async def root():
    """Health check endpoint."""
    return {"status": "running", "service": "Telematics Alert Rule Engine"}


@app.get("/health")
async def health():
    """Detailed health check."""
    return {
        "status": "healthy",
        "databases": ["threshold (with managers)", "incoming_recent", "incoming_old", "notification"],
        "features": ["speed_alerts", "unauthorized_time", "fuel_persistence", "alert_lifecycle", "threshold_snapshots"]
    }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)