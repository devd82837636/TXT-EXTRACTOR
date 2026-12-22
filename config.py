"""Central configuration. Every value comes from environment variables."""

import os
import re
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent

try:
    from dotenv import load_dotenv

    load_dotenv(BASE_DIR / ".env")
except Exception:
    pass


class ConfigError(SystemExit):
    """Raised when a required environment variable is missing or malformed."""


def _raw(name: str) -> str:
    return (os.environ.get(name) or "").strip()


def _str(name: str, default: str = "") -> str:
    return _raw(name) or default


def _int(name: str, default=None, required: bool = False):
    raw = _raw(name)
    if not raw:
        if required:
            raise ConfigError(f"[config] '{name}' is required but not set")
        return default
    try:
        return int(raw)
    except ValueError:
        raise ConfigError(f"[config] '{name}' must be a whole number, got {raw!r}")


def _flag(name: str, default: str = "0") -> bool:
    return _str(name, default).lower() in ("1", "true", "yes", "on")


def _id_list(name: str):
    return [int(x) for x in re.findall(r"-?\d+", _raw(name))]


API_ID = _int("API_ID", required=True)
API_HASH = _str("API_HASH")
BOT_TOKEN = _str("BOT_TOKEN")
SESSION_STRING = _str("SESSION_STRING")

OWNER_ID = _int("OWNER_ID", 0)
SUDO_USERS = sorted({OWNER_ID, *_id_list("SUDO_USERS")} - {0})

MONGO_URL = _str("MONGO_URL")
MONGO_DB = _str("MONGO_DB", "txt_extractor")

CHANNEL_ID = _int("CHANNEL_ID", 0)
LOG_CHANNEL = _int("LOG_CHANNEL", CHANNEL_ID)
PREMIUM_LOGS = _int("PREMIUM_LOGS", LOG_CHANNEL)

PORT = _int("PORT", 8080)
WORKERS = _int("WORKERS", 60)
ASK_TIMEOUT = _int("ASK_TIMEOUT", 300)
EXTRACT_TIMEOUT = _int("EXTRACT_TIMEOUT", 900)
RATE_LIMIT = _int("RATE_LIMIT", 15)
CACHE_TTL = _int("CACHE_TTL", 30)
PREVIEW_COUNT = _int("PREVIEW_COUNT", 8)

PREMIUM_MODE = _flag("PREMIUM_MODE", "0")
GUEST_MODE = _flag("GUEST_MODE", "1")
AUTO_TOKEN = _flag("AUTO_TOKEN", "1")
FREE_FOR_ALL = _flag("FREE_FOR_ALL", "0")

MEDIA_MODE = _flag("MEDIA_MODE", "1")
MEDIA_TIMEOUT = _int("MEDIA_TIMEOUT", 1800)
MEDIA_LIMIT = _int("MEDIA_LIMIT", 10)
PDF_LIMIT = _int("PDF_LIMIT", 0)

MAX_UPLOAD_MB = _int("MAX_UPLOAD_MB", 2048 if SESSION_STRING else 50)
MAX_UPLOAD = MAX_UPLOAD_MB * 1024 * 1024
MEDIA_MAX_MB = _int("MEDIA_MAX_MB", MAX_UPLOAD_MB)

BOT_NAME = _str("BOT_NAME", "TXT Extractor")

for _key in ("API_HASH", "BOT_TOKEN", "MONGO_URL"):
    if not globals()[_key]:
        raise ConfigError(f"[config] '{_key}' is required but not set")
