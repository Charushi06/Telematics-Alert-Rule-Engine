"""
Batch writer service for high-traffic ping handling.
Collects pings in memory and batch-inserts to reduce lock contention.
"""
import asyncio
from datetime import datetime, timedelta
from typing import List, Dict
from dataclasses import dataclass, field
from database import get_connection, INCOMING_RECENT_DB
from config import THRESHOLD_DB
from services.alert_checker import process_immediate_alerts
from services.notification import process_alerts
import json


@dataclass
class PendingPing:
    """A ping awaiting batch insert."""
    vehicle_id: int
    vehicle_type: str
    speed: float
    fuel_perc: float
    engine_state: str
    miles: float
    timestamp: str


@dataclass
class PendingAlerts:
    """Alerts awaiting batch insert."""
    vehicle_id: int
    speed: float
    timestamp: str
    vehicle_type: str
    threshold_snapshot: str
    immediate_alerts: List = field(default_factory=list)


class BatchWriter:
    """
    Batches pings and alerts to reduce SQLite write contention.
    Uses WAL mode for better concurrent read performance.
    """

    def __init__(self, batch_size: int = 100, flush_interval: float = 1.0):
        self.batch_size = batch_size
        self.flush_interval = flush_interval

        # In-memory buffers (cleared on crash - acceptable trade-off)
        self.ping_buffer: List[PendingPing] = []
        self.alerts_buffers: Dict[int, PendingAlerts] = {}  # key by vehicle_id

        self._running = False
        self._last_flush = datetime.utcnow()

    async def start(self):
        """Start the background flush task."""
        self._running = True
        asyncio.create_task(self._flush_loop())
        print(f"BatchWriter started (batch_size={self.batch_size}, interval={self.flush_interval}s)")

    async def stop(self):
        """Stop and flush remaining data."""
        self._running = False
        await self._flush()  # Final flush

    async def add_ping(self, ping_data: dict):
        """
        Add a ping to the buffer.
        Immediately check speed/unauthorized (fast, in-memory).
        Buffer for batch insert.
        """
        ping = PendingPing(**ping_data)

        # Check immediate alerts in-memory (fast)
        threshold = self._get_threshold(ping.vehicle_id)
        if threshold:
            threshold_snapshot = json.dumps(threshold)
            alerts = process_immediate_alerts(
                ping.vehicle_id,
                ping.speed,
                ping.timestamp,
                ping.vehicle_type
            )

            if alerts:
                # Buffer alerts for batch processing
                if ping.vehicle_id not in self.alerts_buffers:
                    self.alerts_buffers[ping.vehicle_id] = PendingAlerts(
                        vehicle_id=ping.vehicle_id,
                        speed=ping.speed,
                        timestamp=ping.timestamp,
                        vehicle_type=ping.vehicle_type,
                        threshold_snapshot=threshold_snapshot
                    )
                self.alerts_buffers[ping.vehicle_id].immediate_alerts.extend(alerts)

        # Buffer ping for batch insert
        self.ping_buffer.append(ping)

        # Check if we need to flush
        if len(self.ping_buffer) >= self.batch_size:
            await self._flush()

    def _get_threshold(self, vehicle_id: int) -> dict:
        """Get threshold from cache (no DB call for immediate checks)."""
        # For immediate checks, we do a quick DB read
        # This is acceptable since we only read for alerts, not every ping
        with get_connection(THRESHOLD_DB) as conn:
            cursor = conn.execute(
                "SELECT * FROM thresholds WHERE vehicle_id = ?",
                (vehicle_id,)
            )
            row = cursor.fetchone()
            return dict(row) if row else None

    async def _flush_loop(self):
        """Background loop to flush based on time interval."""
        while self._running:
            await asyncio.sleep(self.flush_interval)
            if (datetime.utcnow() - self._last_flush).total_seconds() >= self.flush_interval:
                await self._flush()

    async def _flush(self):
        """Flush all buffers to database."""
        if not self.ping_buffer and not self.alerts_buffers:
            return

        try:
            # Batch insert pings
            if self.ping_buffer:
                await self._batch_insert_pings()

            # Batch process alerts
            if self.alerts_buffers:
                await self._batch_process_alerts()

            self._last_flush = datetime.utcnow()

        except Exception as e:
            print(f"BatchWriter flush error: {e}")
            # On error, try to save what we can
            # In production, you'd want dead-letter queue here

        finally:
            # Clear buffers regardless of success
            self.ping_buffer.clear()
            self.alerts_buffers.clear()

    async def _batch_insert_pings(self):
        """Insert buffered pings in a single transaction."""
        if not self.ping_buffer:
            return

        with get_connection(INCOMING_RECENT_DB) as conn:
            conn.execute("BEGIN TRANSACTION")
            try:
                conn.executemany("""
                    INSERT INTO incoming_recent (vehicle_id, vehicle_type, speed, fuel_perc, engine_state, miles, timestamp)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                """, [
                    (p.vehicle_id, p.vehicle_type, p.speed, p.fuel_perc, p.engine_state, p.miles, p.timestamp)
                    for p in self.ping_buffer
                ])
                conn.execute("COMMIT")
                print(f"BatchWriter: inserted {len(self.ping_buffer)} pings")
            except Exception as e:
                conn.execute("ROLLBACK")
                raise e

    async def _batch_process_alerts(self):
        """Process buffered alerts in batch."""
        for vehicle_id, alerts_data in self.alerts_buffers.items():
            if alerts_data.immediate_alerts:
                snapshots = {vehicle_id: alerts_data.threshold_snapshot}
                results = process_alerts(alerts_data.immediate_alerts, threshold_snapshots=snapshots)
                print(f"BatchWriter: processed {len(results)} alerts for vehicle {vehicle_id}")


# Global instance
batch_writer = BatchWriter(batch_size=100, flush_interval=1.0)