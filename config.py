import os
import sys
from pathlib import Path
from dotenv import load_dotenv

if getattr(sys, "frozen", False):
    BUNDLE_DIR = Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
    # Place user config/secrets beside the .app bundle (never hardcode secrets inside the bundle).
    _exe = Path(sys.executable).resolve()
    _candidates = [_exe.parents[3]]
    if len(_exe.parents) > 4:
        _candidates.append(_exe.parents[4])
    _candidates.append(Path.cwd())
    BASE_DIR = next((p for p in _candidates if (p / ".env").exists()), _exe.parents[3])
else:
    BUNDLE_DIR = Path(__file__).resolve().parent
    BASE_DIR = BUNDLE_DIR

load_dotenv(BASE_DIR / ".env")


class Config:
    """Application configuration loaded strictly from environment variables."""

    SECRET_KEY = os.environ.get("FLASK_SECRET_KEY", "")
    TOKEN_ENCRYPTION_KEY = os.environ.get("TOKEN_ENCRYPTION_KEY", "")
    GOOGLE_CLIENT_SECRETS_FILE = str(
        BASE_DIR / os.environ.get("GOOGLE_CLIENT_SECRETS_FILE", "client_secret.json")
    )
    DATABASE_PATH = str(BASE_DIR / os.environ.get("DATABASE_PATH", "ssm.db"))
    OAUTHLIB_INSECURE_TRANSPORT = os.environ.get("OAUTHLIB_INSECURE_TRANSPORT", "0")
    MAX_CONTENT_LENGTH = int(os.environ.get("MAX_UPLOAD_MB", "500")) * 1024 * 1024
    ML_MODEL_PATH = str(BASE_DIR / "ml_router.joblib")

    # Least-privilege Google OAuth scopes (removed unused gmail.send)
    SCOPES = [
        "openid",
        "https://www.googleapis.com/auth/userinfo.email",
        "https://www.googleapis.com/auth/drive.metadata.readonly",
        "https://www.googleapis.com/auth/drive.file",
    ]

    # Predefined account role categories used by UI chips & ML router
    DEFAULT_ROLES = [
        "PHOTOS ONLY",
        "DOCUMENTS",
        "VIDEOS",
        "COLLEGE",
        "GAMING",
        "EXTRA",
    ]

    @classmethod
    def validate(cls) -> None:
        if not cls.SECRET_KEY:
            raise RuntimeError("FLASK_SECRET_KEY is missing. Copy .env.example to .env and set it.")
        if not cls.TOKEN_ENCRYPTION_KEY:
            raise RuntimeError("TOKEN_ENCRYPTION_KEY is missing. Copy .env.example to .env and set it.")
        if cls.OAUTHLIB_INSECURE_TRANSPORT == "1":
            os.environ["OAUTHLIB_INSECURE_TRANSPORT"] = "1"
