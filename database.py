"""
Database utilities for Telematics Alert Rule Engine
"""
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from config import (
    THRESHOLD_DB,
    INCOMING_RECENT_DB,
    INCOMING_OLD_DB,
    NOTIFICATION_DB,
)


@contextmanager
def get_connection(db_path):
    """Context manager for database connections with foreign keys and WAL mode."""
    conn = sqlite3.connect(db_path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    # Enable foreign key enforcement
    conn.execute("PRAGMA foreign_keys = ON")
    # Enable WAL mode for better concurrent read performance
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA synchronous = NORMAL")  # Faster than FULL, still safe with WAL
    try:
        yield conn
    finally:
        conn.close()


def init_managers_db():
    """Initialize managers table (stored in threshold.db for simplicity)."""
    with get_connection(THRESHOLD_DB) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS managers (
                manager_id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE,
                phone TEXT,
                created_at TEXT NOT NULL
            )
        """)
        conn.commit()


def init_thresholds_db():
    """Initialize threshold.db with schema."""
    with get_connection(THRESHOLD_DB) as conn:
        # Check if thresholds table exists
        cursor = conn.execute("""
            SELECT name FROM sqlite_master WHERE type='table' AND name='thresholds'
        """)
        if not cursor.fetchone():
            conn.execute("""
                CREATE TABLE thresholds (
                    vehicle_id INTEGER PRIMARY KEY,
                    vehicle_type TEXT NOT NULL,
                    max_speed REAL NOT NULL,
                    min_fuel_perc REAL NOT NULL,
                    time_min_fuel INTEGER NOT NULL,
                    authorized_time TEXT NOT NULL,
                    manager_id INTEGER NOT NULL,
                    timestamp TEXT NOT NULL,
                    FOREIGN KEY (manager_id) REFERENCES managers(manager_id)
                )
            """)
            conn.commit()

        # Add index on manager_id for fast lookups
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_thresholds_manager_id
            ON thresholds(manager_id)
        """)
        conn.commit()


def init_incoming_recent_db():
    """Initialize incoming_recent.db with schema and indexes."""
    with get_connection(INCOMING_RECENT_DB) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS incoming_recent (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                vehicle_id INTEGER NOT NULL,
                vehicle_type TEXT NOT NULL,
                speed REAL NOT NULL,
                fuel_perc REAL NOT NULL,
                engine_state TEXT NOT NULL,
                miles REAL NOT NULL,
                timestamp TEXT NOT NULL
            )
        """)
        conn.commit()

        # Indexes for high-traffic queries
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_recent_vehicle_id
            ON incoming_recent(vehicle_id)
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_recent_timestamp
            ON incoming_recent(timestamp)
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_recent_vehicle_timestamp
            ON incoming_recent(vehicle_id, timestamp)
        """)
        conn.commit()


def init_incoming_old_db():
    """Initialize incoming_old.db with schema and indexes."""
    with get_connection(INCOMING_OLD_DB) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS incoming_old (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                vehicle_id INTEGER NOT NULL,
                vehicle_type TEXT NOT NULL,
                speed REAL NOT NULL,
                fuel_perc REAL NOT NULL,
                engine_state TEXT NOT NULL,
                miles REAL NOT NULL,
                timestamp TEXT NOT NULL
            )
        """)
        conn.commit()

        # Indexes for archival queries
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_old_vehicle_id
            ON incoming_old(vehicle_id)
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_old_timestamp
            ON incoming_old(timestamp)
        """)
        conn.commit()


def init_notification_db():
    """Initialize notification.db with schema and indexes."""
    with get_connection(NOTIFICATION_DB) as conn:
        # Check if we need to add new columns for alert lifecycle
        cursor = conn.execute("PRAGMA table_info(notifications)")
        columns = [col[1] for col in cursor.fetchall()]

        if not columns:
            conn.execute("""
                CREATE TABLE notifications (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    manager_id INTEGER NOT NULL,
                    vehicle_id INTEGER NOT NULL,
                    timestamp TEXT NOT NULL,
                    status TEXT NOT NULL,
                    vehicle_type TEXT NOT NULL,
                    alert_type TEXT DEFAULT '',
                    details TEXT DEFAULT '',
                    threshold_snapshot TEXT DEFAULT '',
                    acknowledged_by INTEGER,
                    acknowledged_at TEXT,
                    resolved_by INTEGER,
                    resolved_at TEXT,
                    resolution_notes TEXT
                )
            """)
        else:
            # Add missing columns if upgrading
            missing_cols = {
                'alert_type': 'TEXT DEFAULT ""',
                'details': 'TEXT DEFAULT ""',
                'threshold_snapshot': 'TEXT DEFAULT ""',
                'acknowledged_by': 'INTEGER',
                'acknowledged_at': 'TEXT',
                'resolved_by': 'INTEGER',
                'resolved_at': 'TEXT',
                'resolution_notes': 'TEXT'
            }
            for col, col_type in missing_cols.items():
                if col not in columns:
                    conn.execute(f"ALTER TABLE notifications ADD COLUMN {col} {col_type}")
        conn.commit()

        # Indexes for notification queries
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_notif_vehicle_id
            ON notifications(vehicle_id)
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_notif_manager_id
            ON notifications(manager_id)
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_notif_timestamp
            ON notifications(timestamp)
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_notif_status
            ON notifications(status)
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_notif_vehicle_status
            ON notifications(vehicle_id, status)
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_notif_vehicle_alert_type
            ON notifications(vehicle_id, alert_type)
        """)
        conn.commit()


def init_all_databases():
    """Initialize all databases."""
    init_managers_db()
    init_thresholds_db()
    init_incoming_recent_db()
    init_incoming_old_db()
    init_notification_db()


def get_manager_by_id(manager_id: int) -> dict:
    """Get manager by ID."""
    with get_connection(THRESHOLD_DB) as conn:
        cursor = conn.execute(
            "SELECT * FROM managers WHERE manager_id = ?",
            (manager_id,)
        )
        row = cursor.fetchone()
        return dict(row) if row else None


def get_threshold_snapshot(vehicle_id: int) -> dict:
    """Get current threshold config as a snapshot dict for storing with notification."""
    with get_connection(THRESHOLD_DB) as conn:
        cursor = conn.execute(
            "SELECT * FROM thresholds WHERE vehicle_id = ?",
            (vehicle_id,)
        )
        row = cursor.fetchone()
        return dict(row) if row else None


def vacuum_databases():
    """Optimize all databases by rebuilding indexes."""
    dbs = [THRESHOLD_DB, INCOMING_RECENT_DB, INCOMING_OLD_DB, NOTIFICATION_DB]
    for db in dbs:
        with get_connection(db) as conn:
            conn.execute("VACUUM")
    return {"vacuumed": len(dbs)}