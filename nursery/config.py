"""Runtime settings, read from environment variables. See .env.example for the full list."""
import os
from dataclasses import dataclass
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent
ROOT = PACKAGE.parent
SNAPSHOT = ROOT / "data" / "directory.json"


@dataclass(frozen=True)
class Settings:
    db: Path
    base_url: str
    require_login: bool
    cookie_secure: bool
    session_days: int
    superadmins: tuple
    corrections_email: str
    smtp: dict

    @property
    def mail_configured(self):
        """True when SMTP_HOST is set, so emails are actually sent."""
        return bool(self.smtp["host"])


def _list(value):
    """Split a comma-separated setting into a sorted tuple of unique, lower-cased values."""
    return tuple(sorted({v.strip().lower() for v in value.split(",") if v.strip()}))


def settings():
    """Read the settings from the environment. Read on every use, so tests and the site build can change them."""
    base = os.environ.get("BASE_URL", "http://localhost:8000").rstrip("/")
    return Settings(
        db=Path(os.environ.get("DATABASE_PATH", ROOT / "data" / "app.sqlite")),
        base_url=base,
        require_login=os.environ.get("REQUIRE_LOGIN", "0") == "1",
        cookie_secure=base.startswith("https"),
        session_days=int(os.environ.get("SESSION_DAYS", "14")),
        superadmins=_list(os.environ.get("SUPERADMIN_EMAILS", "ga324@cornell.edu")),
        corrections_email=os.environ.get("CORRECTIONS_EMAIL", "ga324@cornell.edu").strip(),
        smtp={k: os.environ.get("SMTP_" + k.upper(), "") for k in ("host", "port", "user", "password", "sender")},
    )
