"""
Configuration for Telematics Alert Rule Engine
"""
import os
from pathlib import Path

# Base directory
BASE_DIR = Path(__file__).parent
DATABASES_DIR = BASE_DIR / "databases"

# Database paths (temp.db removed)
THRESHOLD_DB = DATABASES_DIR / "threshold.db"  # Also stores managers
INCOMING_RECENT_DB = DATABASES_DIR / "incoming_recent.db"
INCOMING_OLD_DB = DATABASES_DIR / "incoming_old.db"
NOTIFICATION_DB = DATABASES_DIR / "notification.db"

# Ensure databases directory exists
DATABASES_DIR.mkdir(exist_ok=True)

# SMTP Configuration
SMTP_HOST = os.getenv("SMTP_HOST", "smtp.gmail.com")
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER = os.getenv("SMTP_USER", "your_email@gmail.com")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "your_app_password")
SMTP_FROM = os.getenv("SMTP_FROM", "telematics-alerts@motorq.com")

# Alert settings
NOTIFICATION_COOLDOWN_MINUTES = int(os.getenv("NOTIFICATION_COOLDOWN_MINUTES", "15"))
ARCHIVE_INTERVAL_MINUTES = int(os.getenv("ARCHIVE_INTERVAL_MINUTES", "30"))
FUEL_CHECK_INTERVAL_SECONDS = int(os.getenv("FUEL_CHECK_INTERVAL_SECONDS", "60"))