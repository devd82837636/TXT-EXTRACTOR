"""Short-lived extraction cache so repeat requests skip the network."""

import hashlib
import shutil
import time

import helpers

CACHE_DIR = helpers.WORK_DIR / "cache"
CACHE_DIR.mkdir(parents=True, exist_ok=True)


def key(*parts) -> str:
    return hashlib.sha1("|".join(str(p) for p in parts).encode()).hexdigest()[:24]


def get(digest: str, ttl_minutes: int, chat_id: int | None = None):
    """Hit par ek fresh copy deta hai - deliver() original cache file delete nahi karta."""
    if ttl_minutes <= 0:
        return None
    stored = CACHE_DIR / f"{digest}.txt"
    if not stored.exists():
        return None
    if time.time() - stored.stat().st_mtime > ttl_minutes * 60:
        stored.unlink(missing_ok=True)
        return None
    name = f"cachehit_{digest}_{chat_id}.txt" if chat_id is not None else f"cachehit_{digest}.txt"
    target = helpers.WORK_DIR / name
    try:
        shutil.copyfile(stored, target)
    except Exception:
        return None
    return target


def put(digest: str, source):
    target = CACHE_DIR / f"{digest}.txt"
    shutil.copyfile(source, target)
    return target


def purge(max_age_hours: int = 24) -> int:
    cutoff = time.time() - max_age_hours * 3600
    removed = 0
    for path in CACHE_DIR.glob("*.txt"):
        if path.stat().st_mtime < cutoff:
            path.unlink(missing_ok=True)
            removed += 1
    return removed
