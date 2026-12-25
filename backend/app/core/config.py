from pydantic_settings import BaseSettings
from typing import List, Literal
import os

class Settings(BaseSettings):
    # Database
    database_url: str
    database_url_sync: str
    
    # Security
    secret_key: str
    algorithm: str = "HS256"
    access_token_expire_minutes: int = 30
    session_max_days: int = 7  # Absolute lifetime of a sign-in; refreshing a token never extends it
    
    # CORS
    allowed_origins: List[str]
    
    # Face engine (docs/system/face-verification.md §2-§3). Verification thresholds live in
    # the ``face_verification`` system setting, not here.
    face_recognition_tolerance: float = 0.6  # Legacy cosine threshold (compare_embeddings)
    insightface_det_size: int = 640  # SCRFD input size; 320-480 is faster for webcam selfies
    face_max_concurrency: int = 2  # Face-engine calls running at once (worker threads)
    antispoof_model_dir: str = ""  # MiniFASNet ONNX folder; empty = backend/models/anti_spoof
    # Deprecated and ignored (the mock face mode was removed). Kept only so existing .env
    # files that still set DEVELOPMENT_MODE keep loading (unknown .env keys are an error).
    development_mode: bool = False
    
    # File Storage
    upload_dir: str = "uploads"
    max_file_size: int = 26214400  # 25 MB; keep the web server's limit (frontend/Caddyfile) above it
    
    # Email. Nothing is queued or sent unless this is on and smtp_host is set.
    email_enabled: bool = False
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""  # "Name <address>" or an address; empty = smtp_user
    smtp_security: Literal["starttls", "ssl", "none"] = "starttls"  # ssl usually goes with port 465
    guardian_email_hour: int = 18  # guardians get their summary of the day after this hour (app_timezone)
    # Frontend base URL for building links (used in reset links)
    # If empty, will be constructed from frontend_port.
    frontend_base_url: str = ""
    frontend_port: int = 8080
    
    # Application
    project_name: str = "Cohort"
    version: str = "1.0.0"
    # Debug tools (e.g. /api/__routes) and request logging. Keep off outside development.
    debug: bool = False
    sql_echo: bool = False  # Log every SQL statement (parameter values are always hidden)
    
    # Scheduler
    enable_auto_absent_scheduler: bool = True  # Enable automatic absent marking
    # Whether THIS process runs the background scheduler (env RUN_SCHEDULER). The auto-absent
    # job is additionally guarded by a PostgreSQL advisory lock, so several workers are safe.
    run_scheduler: bool = True

    # Backups (python -m app.cli backup). A relative folder is inside backend/.
    backup_dir: str = "backups"
    backup_keep: int = 14
    backup_hour: int = 2  # run-backups makes the nightly backup after this hour (app_timezone)
    backup_max_age_hours: int = 0  # /api/health fails when the newest backup is older; 0 = not checked
    pg_bin_dir: str = ""  # Folder with pg_dump and pg_restore; empty = PATH, or the newest one installed on Windows

    # Clock: all "today/now" business decisions use this timezone (env APP_TIMEZONE)
    app_timezone: str = "Asia/Kathmandu"

    class Config:
        env_file = ".env"
        case_sensitive = False

# Create settings instance
settings = Settings()

# Derive frontend_base_url dynamically if not explicitly provided
if not settings.frontend_base_url:
    settings.frontend_base_url = f"http://localhost:{settings.frontend_port}"

# Ensure upload directory exists
os.makedirs(settings.upload_dir, exist_ok=True)
