"""
Admin/Debug router for database operations
"""
from fastapi import APIRouter
from database import vacuum_databases, get_connection, NOTIFICATION_DB, INCOMING_RECENT_DB, INCOMING_OLD_DB, THRESHOLD_DB

router = APIRouter(prefix="/admin", tags=["Admin"])


@router.get("/indexes")
async def list_indexes():
    """List all indexes in all databases."""
    dbs = {
        "threshold": THRESHOLD_DB,
        "incoming_recent": INCOMING_RECENT_DB,
        "incoming_old": INCOMING_OLD_DB,
        "notification": NOTIFICATION_DB
    }

    result = {}
    for name, db_path in dbs.items():
        with get_connection(db_path) as conn:
            cursor = conn.execute("""
                SELECT name, tbl_name
                FROM sqlite_master
                WHERE type = 'index'
                AND name NOT LIKE 'sqlite_%'
                ORDER BY name
            """)
            indexes = [{"name": row["name"], "table": row["tbl_name"]} for row in cursor.fetchall()]
            result[name] = indexes

    return result


@router.post("/vacuum")
async def vacuum():
    """Optimize all databases by rebuilding indexes."""
    return vacuum_databases()


@router.get("/stats")
async def db_stats():
    """Get row counts for all tables."""
    dbs = {
        "threshold": THRESHOLD_DB,
        "incoming_recent": INCOMING_RECENT_DB,
        "incoming_old": INCOMING_OLD_DB,
        "notification": NOTIFICATION_DB
    }

    result = {}
    for name, db_path in dbs.items():
        with get_connection(db_path) as conn:
            tables = {}
            cursor = conn.execute("""
                SELECT name FROM sqlite_master
                WHERE type='table'
            """)
            for row in cursor.fetchall():
                table = row["name"]
                count = conn.execute(f"SELECT COUNT(*) as cnt FROM {table}").fetchone()["cnt"]
                tables[table] = count
            result[name] = tables

    return result
