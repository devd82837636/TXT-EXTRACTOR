#!/usr/bin/env python3
"""Writes the full TXT-EXTRACTOR repo, validates it, prepares git. One file, all content inside."""

import argparse
import py_compile
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path("TXT-EXTRACTOR")

FILES = {}

FILES["config.py"] = r'''"""Central configuration. Every value comes from environment variables."""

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
'''

FILES["bot.py"] = r'''"""Single entrypoint. Boots the Telegram clients and the health web server."""

import asyncio
import importlib
import logging
import threading
import time
from logging.handlers import RotatingFileHandler

from flask import Flask, jsonify
from pyrogram import Client, idle

import config
from core import db
from modules import ALL_MODULES

LOGGER = logging.getLogger("bot")
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
    datefmt="%d-%b-%y %H:%M:%S",
    handlers=[RotatingFileHandler("log.txt", maxBytes=2_000_000, backupCount=3), logging.StreamHandler()],
)

STATE = {"started_at": time.time(), "db": "unknown", "modules": 0}

app = Client(
    name="txt-extractor",
    api_id=config.API_ID,
    api_hash=config.API_HASH,
    bot_token=config.BOT_TOKEN,
    sleep_threshold=120,
    workers=config.WORKERS,
    in_memory=True,
)

UPLOADER = app
user_client = None

if config.SESSION_STRING:
    user_client = Client(
        name="txt-extractor-user",
        api_id=config.API_ID,
        api_hash=config.API_HASH,
        session_string=config.SESSION_STRING,
        sleep_threshold=120,
        workers=8,
        in_memory=True,
    )
    UPLOADER = user_client

web = Flask("txt-extractor")


@web.get("/")
def index():
    return jsonify(status="ok", bot=config.BOT_NAME)


@web.get("/healthz")
def healthz():
    if STATE["db"] == "down":
        return jsonify(status="degraded", db="down"), 503
    return jsonify(status="ok", db=STATE["db"], uptime=int(time.time() - STATE["started_at"])), 200


def _serve():
    web.run(host="0.0.0.0", port=config.PORT, threaded=True, use_reloader=False)


async def _db_watch():
    while True:
        try:
            await db.ping()
            STATE["db"] = "up"
        except Exception:
            STATE["db"] = "down"
        await asyncio.sleep(60)


async def main():
    for module in ALL_MODULES:
        importlib.import_module(f"modules.{module}")
    STATE["modules"] = len(ALL_MODULES)
    LOGGER.info("loaded %d modules", len(ALL_MODULES))

    asyncio.create_task(_db_watch())

    if user_client is not None:
        await user_client.start()
        LOGGER.info("session active, upload cap %d MB", config.MAX_UPLOAD_MB)
    else:
        LOGGER.info("no session string, upload cap %d MB", config.MAX_UPLOAD_MB)

    await app.start()
    me = await app.get_me()
    LOGGER.info("running as @%s", me.username)
    await idle()
    await app.stop()
    if user_client is not None:
        await user_client.stop()
    LOGGER.info("stopped")


if __name__ == "__main__":
    threading.Thread(target=_serve, daemon=True).start()
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        pass
'''

FILES["helpers.py"] = r'''"""Shared helpers: HTTP sessions, filenames, link writer, ask prompts."""

import asyncio
import re
import threading
import unicodedata
from pathlib import Path

import requests
from pyrogram import filters
from pyrogram.handlers import CallbackQueryHandler, MessageHandler
from pyrogram.types import InlineKeyboardMarkup
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

import config

BASE_DIR = Path(__file__).resolve().parent
WORK_DIR = BASE_DIR / "downloads"
WORK_DIR.mkdir(parents=True, exist_ok=True)

UA = (
    "Mozilla/5.0 (Linux; Android 13; SM-G991B) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Mobile Safari/537.36"
)

_locks: dict = {}


def chat_lock(chat_id: int) -> asyncio.Lock:
    lock = _locks.get(chat_id)
    if lock is None:
        lock = _locks[chat_id] = asyncio.Lock()
    return lock


def session(headers: dict | None = None) -> requests.Session:
    sess = requests.Session()
    retry = Retry(
        total=3,
        backoff_factor=0.4,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=frozenset(("GET", "POST")),
    )
    adapter = HTTPAdapter(max_retries=retry, pool_maxsize=20)
    sess.mount("https://", adapter)
    sess.mount("http://", adapter)
    sess.headers.update({"User-Agent": UA})
    if headers:
        sess.headers.update(headers)
    return sess


def safe_name(value, fallback: str = "course") -> str:
    text = unicodedata.normalize("NFKD", str(value or "")).encode("ascii", "ignore").decode()
    text = re.sub(r"[^A-Za-z0-9._ -]", "", text).strip().replace(" ", "_")
    text = re.sub(r"_+", "_", text).strip("._")[:80]
    return text or fallback


def out_path(value, suffix: str = ".txt") -> Path:
    return WORK_DIR / f"{safe_name(value)}{suffix}"


def playable(url: str) -> str:
    url = str(url or "").strip()
    if url.endswith(".mpd"):
        return url[:-4] + ".m3u8"
    return url


def is_mp4(url: str) -> bool:
    low = str(url).lower()
    return ".mp4" in low or ".m4v" in low


def is_hls(url: str) -> bool:
    low = str(url).lower()
    return ".m3u8" in low or ".mpd" in low


class LineWriter:
    """Collects every candidate link, keeps the best one for the txt."""

    RANK = {"1080p": 4, "720p": 3, "480p": 2, "360p": 1}

    def __init__(self, path: Path):
        self.path = path
        self._best: dict = {}
        self._all: list = []
        self._lock = threading.Lock()

    def _score(self, url: str, quality: str) -> int:
        score = self.RANK.get(quality, 0)
        if is_mp4(url):
            score += 10
        elif is_hls(url):
            score += 5
        return score

    def add(self, title, url, kind: str = "video", quality: str = ""):
        url = str(url or "").strip()
        if not url:
            return
        clean = str(title or "").strip() or "Untitled"
        with self._lock:
            self._all.append((clean, url, kind, quality))
            key = (clean, kind)
            current = self._best.get(key)
            if current is None or self._score(url, quality) > self._score(current[1], current[2]):
                self._best[key] = (clean, url, quality)

    def extend(self, pairs):
        for title, url in pairs:
            self.add(title, url)

    def items(self) -> list:
        with self._lock:
            return list(self._all)

    def save(self) -> Path:
        with self._lock:
            lines = [f"{title}: {url}" for (title, _k), (_c, url, _q) in self._best.items()]
        body = "\n".join(lines)
        self.path.write_text(body + ("\n" if body else ""), encoding="utf-8")
        return self.path

    def __len__(self) -> int:
        return len(self._all)


def chunk(text: str, size: int = 3800):
    return [text[i : i + size] for i in range(0, len(text), size)] or [""]


async def ask(client, chat_id: int, text: str, timeout: int | None = None, **kwargs):
    limit = timeout or config.ASK_TIMEOUT
    future = asyncio.get_running_loop().create_future()

    async def _handler(_, message):
        if not future.done():
            future.set_result(message)

    handler = MessageHandler(_handler, filters.text & filters.chat(chat_id))
    client.add_handler(handler, group=-50)
    try:
        await client.send_message(chat_id, text, **kwargs)
        return await asyncio.wait_for(future, limit)
    except asyncio.TimeoutError:
        return None
    finally:
        try:
            client.remove_handler(handler, -50)
        except Exception:
            pass


async def ask_photo(client, chat_id: int, text: str, timeout: int | None = None, **kwargs):
    limit = timeout or config.ASK_TIMEOUT
    future = asyncio.get_running_loop().create_future()

    async def _handler(_, message):
        if not future.done():
            future.set_result(message)

    handler = MessageHandler(_handler, (filters.photo | filters.text) & filters.chat(chat_id))
    client.add_handler(handler, group=-50)
    try:
        await client.send_message(chat_id, text, **kwargs)
        return await asyncio.wait_for(future, limit)
    except asyncio.TimeoutError:
        return None
    finally:
        try:
            client.remove_handler(handler, -50)
        except Exception:
            pass


async def ask_choice(client, chat_id: int, text: str, rows, timeout: int | None = None):
    limit = timeout or config.ASK_TIMEOUT
    future = asyncio.get_running_loop().create_future()

    async def _handler(_, query):
        if not future.done():
            future.set_result(query)

    handler = CallbackQueryHandler(_handler, filters.chat(chat_id))
    client.add_handler(handler, group=-51)
    try:
        await client.send_message(chat_id, text, reply_markup=InlineKeyboardMarkup(rows))
        return await asyncio.wait_for(future, limit)
    except asyncio.TimeoutError:
        return None
    finally:
        try:
            client.remove_handler(handler, -51)
        except Exception:
            pass


async def send_log(client, text: str):
    if not config.LOG_CHANNEL:
        return
    try:
        await client.send_message(config.LOG_CHANNEL, text[:4000])
    except Exception:
        pass


async def _send(chat_id: int, path: Path, caption: str) -> bool:
    import bot

    for client in (bot.UPLOADER, bot.app):
        try:
            await client.send_document(chat_id, str(path), caption=caption[:1000])
            return True
        except Exception:
            continue
    return False


def _split_paths(path: Path, limit: int) -> list:
    data = path.read_bytes()
    step = max(int(limit * 0.9), 1024)
    parts = []
    for index, start in enumerate(range(0, len(data), step), 1):
        part = path.with_name(f"{path.stem}.part{index}{path.suffix}")
        part.write_bytes(data[start : start + step])
        parts.append(part)
    return parts


async def deliver(client, chat_id: int, path: Path, caption: str) -> bool:
    """Send the file, splitting when it exceeds the cap, then delete everything."""
    try:
        if path.stat().st_size <= config.MAX_UPLOAD:
            return await _send(chat_id, path, caption)

        parts = _split_paths(path, config.MAX_UPLOAD)
        total = len(parts)
        ok = True
        for index, part in enumerate(parts, 1):
            ok = await _send(chat_id, part, f"{caption}\n\nPart {index}/{total}") and ok
            part.unlink(missing_ok=True)
        return ok
    finally:
        path.unlink(missing_ok=True)


def human_size(num: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if num < 1024 or unit == "GB":
            return f"{num:.1f} {unit}"
        num /= 1024
    return f"{num:.1f} GB"
'''

FILES["core/__init__.py"] = ""

FILES["core/apps.py"] = r'''"""Registry of supported platforms. Add a line here to add a coaching."""

# key -> (display name, api host, engine)  engine: 3 = live-course, 2 = folder, 0 = auto
# "verified" = host confirmed from a live public source; unmarked = carried over, run tools/verify_api.py
APPS: dict = {
    # --- host confirmed, engine unverified (not Appx/ClassX) ---
    "vidyagram": ("Vidyagram", "api.vidyagram.online", 0),
    "selectionway": ("Selection Way", "api.selectionway.com", 0),
    # --- Appx live course based ---
    "rwa": ("Rojgar with Ankit", "rozgarapinew.teachx.in", 3),  # verified
    "exampur": ("Exampur App", "exampurapi.classx.co.in", 3),
    "sscmaker": ("SSC Maker", "sscmakerexampreparationapi.classx.co.in", 3),
    "perfection": ("Perfection Academy", "perfectionacademyapi.appx.co.in", 3),
    "e1coaching": ("E1 Coaching", "e1coachingcenterapi.classx.co.in", 3),
    "samyak": ("Samyak", "samyakapi.classx.co.in", 3),
    "vjeducation": ("VJ Education", "vjeducationapi.appx.co.in", 3),
    "gyanbindu": ("Gyan Bindu", "gyanbinduapi.appx.co.in", 3),
    "dhananjay": ("Dhananjay IAS", "dhananjayiasacademyapi.classx.co.in", 3),
    "thinkssc": ("Think SSC", "thinksscapi.classx.co.in", 3),
    "ashishsingh": ("Ashish Singh Lectures", "ashishsinghlecturesapi.classx.co.in", 3),
    "tutorsadda": ("Tutors Adda", "tutorsaddaapi.classx.co.in", 3),
    "nimisha": ("Nimisha Bansal", "nimishabansalapi.appx.co.in", 3),
    "sachin": ("Sachin Academy", "sachinacademyapi.classx.co.in", 3),
    "acharya": ("Acharya Classes", "acharyaclassesapi.classx.co.in", 3),
    "targetplus": ("Target Plus Coaching", "targetpluscoachingapi.classx.co.in", 3),
    "winners": ("Winners Institute", "winnersinstituteapi.classx.co.in", 3),
    "ocean": ("Ocean Gurukul", "oceangurukulsapi.classx.co.in", 3),
    "mgconcept": ("MG Concept", "mgconceptapi.classx.co.in", 3),
    "yodha": ("Yodha", "yodhaappapi.classx.co.in", 3),
    "notebook": ("Note Book", "notebookapi.classx.co.in", 3),
    "spaceias": ("Space IAS", "spaceiasapi.classx.co.in", 3),
    "rgvikramjeet": ("RG Vikramjeet", "rgvikramjeetapi.akamai.net.in", 3),
    "vidyabihar": ("Vidya Vihar", "vidyabiharapi.teachx.in", 3),
    "nirman": ("Nirman IAS", "nirmaniasapi.classx.co.in", 3),
    "parmar": ("Parmar Academy", "parmaracademyapi.classx.co.in", 3),
    "neospark": ("Neo Spark", "neosparkapi.classx.co.in", 3),
    "mdclasses": ("MD Classes", "mdclassesapi.classx.co.in", 3),
    "nglearners": ("NG Learners", "nglearnersapi.classx.co.in", 3),
    "sscgurukul": ("SSC Gurukul", "ssggurukulapi.appx.co.in", 3),
    "armystudy": ("Army Study Live", "armystudyliveclassesapi.classx.co.in", 3),
    "sankalp": ("Sankalp", "sankalpclassesapi.classx.co.in", 3),
    "targetupsc": ("Target UPSC", "targetupscapi.classx.co.in", 3),
    "gkcafe": ("GK Cafe", "gkcafeapi.classx.co.in", 3),
    "officers": ("Officers Academy", "theofficersacademyapi.classx.co.in", 3),
    "rksir": ("RK Sir Official", "rksirofficialapi.classx.co.in", 3),
    "studymantra": ("Study Mantra", "studymantraapi.classx.co.in", 3),
    "sciencefun": ("Science Fun", "sciencefunapi.classx.co.in", 3),
    "growacademy": ("Grow Academy", "growacademyapi.classx.co.in", 3),
    "goalyaan": ("Goal Yaan", "goalyaanapi.appx.co.in", 3),
    "anilsiriti": ("Anil Sir ITI", "anilsiritiapi.classx.co.in", 3),
    "educationadda": ("Education Adda Plus", "educationaddaplusapi.classx.co.in", 3),
    "achievers": ("Achievers Academy", "achieversacademyapi.classx.co.in", 3),
    "commando": ("Commando Academy", "commandoacademyapi.appx.co.in", 3),
    "neetkakajee": ("Neet Kaka JEE", "neetkakajeeapi.classx.co.in", 3),
    "yesofficer": ("Yes Officer", "yesofficerapi.classx.co.in", 3),
    # --- Appx folder based ---
    "sahilsir": ("Quick Tricks Sahil Sir", "quicktrickssahilsirapi.classx.co.in", 2),
    "uclive": ("UC Live", "ucliveapi.classx.co.in", 2),
    "amansir": ("Aman Sir English", "amansirenglishapi.classx.co.in", 2),
}

DEDICATED = (
    ("ClassPlus", "classplus_"),
    ("Khan GS", "khan_"),
    ("Physics Wallah", "pw_"),
    ("Careerwill", "careerwill_"),
    ("Exampur Login", "exampur_"),
)

PER_PAGE = 8
PAGES = [list(APPS.items())[i : i + PER_PAGE] for i in range(0, len(APPS), PER_PAGE)] or [[]]
'''

FILES["core/texts.py"] = r'''START = """**Hello {mention}**

I extract direct links from online course apps and hand them over as a clean `.txt` file.

Pick a mode below, or use `/appx` to point me at any Appx host."""

FORCE_SUB = """**{mention}**

Join the update channel first, then send `/start` again."""

MODES = """**Choose a mode**

Custom - you supply an API host
Manual - pick a platform from the list"""

CUSTOM = """**Custom mode**

Send any Appx API host, for example `tcsexamzoneapi.classx.co.in`.

Supported engines are detected automatically."""

MANUAL = """**Manual mode - page {page}/{total}**

Pick the platform you want to extract."""

ASK_CREDS = """**Send credentials**

`email*password` - apna account
`userid*token` - token, password share nahi hota

Beech me `*` zaroori hai. `/howto` par poora guide hai."""

ASK_USERID = "**Send the User ID that belongs to that token.**"

ASK_COURSE = "**Send the Course ID from the list above.**"

ASK_TIMEOUT = "**No input received, cancelled. Send `/start` again.**"

BAD_FORMAT = "**Unreadable input.** Send it as `email*password` or `userid*token`."

PREMIUM_ONLY = "**Premium required.** Send `/plans` to see options."

WORKING = "**Working on it, this can take a while.**"

NO_COURSES = "**No courses found on that account.**"

NO_LINKS = "**No links found. The course may be empty or the API host changed.**"

NO_LINKS_NON_APPX = "**No links found.** This host may not speak the Appx API. Try another host."

DONE = "**Done. {count} links extracted.**"

FAILED = "**Failed: `{error}`**"

CAPTION = "**App:** `{app}`\n**Course:** `{course}`\n**Links:** `{count}`"

CACHED = "**Served from cache.** Send again after the cache window for a fresh run."

TIMEOUT = "**Timed out after {seconds}s.** The host is slow, try a smaller batch."

HOST_DOWN = "**`{host}` is not reachable right now.** Try again later or pick another platform."

NO_PURCHASES = (
    "**Is account me koi purchased course nahi mila.**\n\n"
    "Course ID pata hai to seedha bhej do. Warna login karke try karo."
)

NO_COURSE_ID = "**Course ID chahiye. Purchase list khali thi.**"

GUEST_NOTE = "**Guest mode - bina login try kar raha hoon.**"

GUEST_EMPTY = (
    "**Guest mode me links nahi mile - host gated hai.**\n"
    "Login karo, ya `/settoken` se token save karo."
)

STORED_EMPTY = (
    "**Saved token se links nahi mile.** Token expire ho gaya hoga. "
    "`/deltoken <host>` karke dobara try karo, ya login karo."
)

ASK_BATCH = "**Batch ka naam bhejo.** `/skip` se default rahega."

ASK_QUALITY = "**Quality choose karo.**"

ASK_THUMB = "**Thumbnail photo bhejo.** `/skip` se bina thumbnail jaayega."

ASK_FOOTER = "**Footer me kya likhna hai?** Apna naam, channel ya bot ka naam. `/skip` se khaali."

OPTIONS_DONE = "**Set:** `{batch}` | `{quality}` | thumb `{thumb}` | footer `{footer}`"

MEDIA_START = "**Shuru kar raha hoon - videos mp4, PDFs document.**"

MEDIA_DONE = "**Ho gaya.** Bheje: {sent} / {total}. Skip (size cap): {skipped}. Fail: {failed}."

VIDEO_USAGE = "**Usage:** `/video <link>`\n\nTxt me se koi bhi link copy karke bhej do."

VIDEO_WORKING = "**mp4 me convert kar raha hoon.**"

VIDEO_FAILED = "**Convert fail:** `{error}`"

VIDEO_NO_FFMPEG = "**ffmpeg nahi mila.** Docker/VPS par `ffmpeg` install karo."

VIDEO_CAPTION = "**{mb} MB** - mp4, Telegram me play hoga."

PLANS = """**Premium**

Free tier has no daily limit here, premium unlocks every platform without restriction.

Send `/myplan` to check your status."""

HOWTO = """**Kaise login karna hai**

Login optional hai - agar admin ne us platform ka token save kiya hai to seedha chalta hai. Warna apna account dena padega.

**Appx hosts**
`email*password` bhejo.
Ya `userid*token` bhejo (token zyada safe, password share nahi hota).

**ClassPlus**
Pehli line me org code, doosri line me 10 digit phone. Phir OTP aayega. Ya seedha access token bhej do.

**Physics Wallah**
Mobile number bhejo, OTP aayega, phir token milega jo save kar sakte ho. Ya seedha token bhej do.

**Khan GS** - `phone*password`
**Careerwill** - `email*password` ya token
**Exampur** - `email*password`

**Dhyan rakho**
- Beech me `*` zaroori hai, space nahi
- Password me `*` ho to pehle wale `*` par hi split hoga
- Galat password par "login rejected" aata hai
- OTP 5 minute me expire ho jaata hai"""

HELP = """**Commands**

`/start` - menu
`/appx <host>` - custom Appx host
`/howto` - login guide
`/plans` - premium info
`/myplan` - your plan
`/video <link>` - link ko mp4 me convert
`/help` - this list

**Admin**

`/add_premium id 30 day`
`/remove_premium id`
`/chk_premium id`
`/broadcast` (reply)
`/stats`
`/status`
`/eval code`
`/sh command`
`/checkhosts`
`/freecheck host course_id`
`/settoken host user_id token`
`/deltoken host`
`/hosttokens`"""
'''

FILES["core/db.py"] = r'''import datetime

from motor.motor_asyncio import AsyncIOMotorClient

import config

_client = AsyncIOMotorClient(config.MONGO_URL, serverSelectionTimeoutMS=15_000)
_db = _client[config.MONGO_DB]
premium = _db["premium"]
users = _db["users"]


async def ping():
    await _client.admin.command("ping")


async def add_premium(user_id: int, expiry: datetime.datetime):
    await premium.update_one({"_id": user_id}, {"$set": {"expire_date": expiry}}, upsert=True)


async def remove_premium(user_id: int):
    await premium.delete_one({"_id": user_id})


async def get_premium(user_id: int):
    return await premium.find_one({"_id": user_id})


async def count_premium() -> int:
    return await premium.count_documents({})


async def save_user(user_id: int, name: str):
    await users.update_one(
        {"_id": user_id},
        {"$set": {"name": name, "seen": datetime.datetime.now(datetime.timezone.utc)}},
        upsert=True,
    )


async def all_users() -> list:
    return [doc["_id"] async for doc in users.find({}, {"_id": 1})]


async def count_users() -> int:
    return await users.count_documents({})
'''

FILES["core/access.py"] = r'''import datetime

from pyrogram.enums import ChatMemberStatus
from pyrogram.errors import UserNotParticipant
from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup

import config
from core import db, texts


async def joined(client, user_id: int) -> bool:
    if not config.CHANNEL_ID:
        return True
    try:
        member = await client.get_chat_member(config.CHANNEL_ID, user_id)
        return member.status not in (ChatMemberStatus.LEFT, ChatMemberStatus.BANNED)
    except UserNotParticipant:
        return False
    except Exception:
        return True


async def force_sub(client, message) -> bool:
    if await joined(client, message.from_user.id):
        return True
    try:
        link = await client.export_chat_invite_link(config.CHANNEL_ID)
    except Exception:
        link = "https://t.me/"
    await message.reply_text(
        texts.FORCE_SUB.format(mention=message.from_user.mention),
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("Join channel", url=link)]]),
    )
    return False


async def is_premium(user_id: int) -> bool:
    if user_id in config.SUDO_USERS:
        return True
    if not config.PREMIUM_MODE:
        return True
    doc = await db.get_premium(user_id)
    if not doc:
        return False
    expiry = doc.get("expire_date")
    if not isinstance(expiry, datetime.datetime):
        return False
    if expiry.tzinfo is None:
        expiry = expiry.replace(tzinfo=datetime.timezone.utc)
    return expiry > datetime.datetime.now(datetime.timezone.utc)
'''

FILES["core/keyboards.py"] = r'''from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from core.apps import DEDICATED, PAGES


def home():
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton("Modes", callback_data="modes_")],
            *[[InlineKeyboardButton(name, callback_data=data)] for name, data in DEDICATED],
            [
                InlineKeyboardButton("How to login", callback_data="howto_"),
                InlineKeyboardButton("Premium", callback_data="plans_"),
            ],
            [InlineKeyboardButton("Help", callback_data="help_")],
        ]
    )


def modes():
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("Custom", callback_data="custom_"),
                InlineKeyboardButton("Manual", callback_data="manual_0"),
            ],
            [InlineKeyboardButton("Back", callback_data="home_")],
        ]
    )


def manual(page: int):
    page = max(0, min(page, len(PAGES) - 1))
    rows = [
        [
            InlineKeyboardButton(name, callback_data=f"apx:{key}")
            for key, (name, _host, _engine) in PAGES[page][i : i + 2]
        ]
        for i in range(0, len(PAGES[page]), 2)
    ]
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton("<", callback_data=f"manual_{page - 1}"))
    nav.append(InlineKeyboardButton(f"{page + 1}/{len(PAGES)}", callback_data="noop"))
    if page < len(PAGES) - 1:
        nav.append(InlineKeyboardButton(">", callback_data=f"manual_{page + 1}"))
    rows.append(nav)
    rows.append([InlineKeyboardButton("Back", callback_data="modes_")])
    return InlineKeyboardMarkup(rows)


def back(target: str = "home_"):
    return InlineKeyboardMarkup([[InlineKeyboardButton("Back", callback_data=target)]])


def pw_choice():
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("Mobile + OTP", callback_data="pw_mobile_"),
                InlineKeyboardButton("Token", callback_data="pw_token_"),
            ],
            [InlineKeyboardButton("Back", callback_data="home_")],
        ]
    )


def quality():
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("360p", callback_data="q:360p"),
                InlineKeyboardButton("480p", callback_data="q:480p"),
            ],
            [
                InlineKeyboardButton("720p", callback_data="q:720p"),
                InlineKeyboardButton("1080p", callback_data="q:1080p"),
            ],
        ]
    )
'''

FILES["core/health.py"] = r'''"""Host reachability and free/gated probing, cached so the bot does not hammer APIs."""

import asyncio
import socket
import time
from urllib.parse import urlparse

import requests

TTL = 600
PROBE_TIMEOUT = 8
PROBE_PATH = "/get/get_all_purchases?userid=1&item_type=10"
_cache: dict = {}

FREE_HEADERS = {
    "Auth-Key": "appxapi",
    "Client-Service": "Appx",
    "source": "website",
    "User-ID": "0",
}


def hostname(host: str) -> str:
    raw = host if host.startswith(("http://", "https://")) else "https://" + host
    return urlparse(raw).hostname or host


def resolves(host: str) -> bool:
    try:
        socket.gethostbyname(hostname(host))
        return True
    except Exception:
        return False


def probe(host: str) -> dict:
    url = (host if host.startswith(("http://", "https://")) else "https://" + host).rstrip("/")
    started = time.time()
    try:
        response = requests.get(f"{url}{PROBE_PATH}", timeout=PROBE_TIMEOUT, allow_redirects=True)
        return {
            "host": host,
            "ok": response.status_code < 500,
            "code": response.status_code,
            "ms": round((time.time() - started) * 1000),
        }
    except Exception as error:
        return {
            "host": host,
            "ok": False,
            "code": type(error).__name__,
            "ms": round((time.time() - started) * 1000),
        }


def free_probe(host: str, course: str) -> dict:
    url = (host if host.startswith(("http://", "https://")) else "https://" + host).rstrip("/")
    try:
        response = requests.get(
            f"{url}/get/allsubjectfrmlivecourseclass?courseid={course}&start=-1",
            headers=FREE_HEADERS,
            timeout=15,
        )
    except Exception as error:
        return {"host": host, "verdict": "dead", "detail": type(error).__name__}

    if response.status_code in (401, 403):
        return {"host": host, "verdict": "gated", "detail": str(response.status_code)}

    try:
        body = response.json()
    except Exception:
        return {
            "host": host,
            "verdict": "not-appx",
            "detail": response.headers.get("content-type", "")[:24],
        }

    if body.get("data"):
        return {"host": host, "verdict": "open", "detail": f"{len(body['data'])} subjects"}
    return {"host": host, "verdict": "gated", "detail": str(body.get("message", ""))[:48]}


def _fresh(host: str):
    entry = _cache.get(host)
    if entry and time.time() - entry["at"] < TTL:
        return entry["value"]
    return None


async def check(host: str, force: bool = False) -> dict:
    if not force:
        cached = _fresh(host)
        if cached:
            return cached
    value = await asyncio.to_thread(probe, host)
    _cache[host] = {"at": time.time(), "value": value}
    return value


async def check_many(hosts) -> list:
    return list(await asyncio.gather(*(check(h) for h in hosts)))
'''

FILES["core/cache.py"] = r'''"""Short-lived extraction cache so repeat requests skip the network."""

import hashlib
import shutil
import time

import helpers

CACHE_DIR = helpers.WORK_DIR / "cache"
CACHE_DIR.mkdir(parents=True, exist_ok=True)


def key(*parts) -> str:
    return hashlib.sha1("|".join(str(p) for p in parts).encode()).hexdigest()[:24]


def get(digest: str, ttl_minutes: int):
    if ttl_minutes <= 0:
        return None
    path = CACHE_DIR / f"{digest}.txt"
    if not path.exists():
        return None
    if time.time() - path.stat().st_mtime > ttl_minutes * 60:
        path.unlink(missing_ok=True)
        return None
    return path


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
'''

FILES["core/hosts.py"] = r'''"""Per-host token store so users do not need their own account twice."""

import time

from core import db

_collection = db._db["host_tokens"]


async def get(api: str):
    return await _collection.find_one({"_id": api})


async def set_token(api: str, user_id: str, token: str, note: str = ""):
    await _collection.update_one(
        {"_id": api},
        {"$set": {"user_id": str(user_id), "token": token, "note": note, "at": time.time()}},
        upsert=True,
    )


async def delete(api: str) -> bool:
    result = await _collection.delete_one({"_id": api})
    return bool(result.deleted_count)


async def all_hosts() -> list:
    return [doc async for doc in _collection.find({})]
'''

FILES["core/media.py"] = r'''"""HLS / mp4 -> playable mp4 via ffmpeg, plus PDF fetch and upload pipeline."""

import asyncio
import shutil
import subprocess

import requests

import helpers


class MediaError(RuntimeError):
    pass


def ffmpeg() -> str:
    return shutil.which("ffmpeg") or "ffmpeg"


def to_mp4(url: str, target, timeout: int = 1800):
    url = helpers.playable(url)
    command = [
        ffmpeg(),
        "-y",
        "-loglevel",
        "error",
        "-protocol_whitelist",
        "file,http,https,tcp,tls,crypto",
        "-user_agent",
        helpers.UA,
        "-i",
        url,
        "-c",
        "copy",
        "-bsf:a",
        "aac_adtstoasc",
        "-movflags",
        "+faststart",
        str(target),
    ]
    try:
        result = subprocess.run(command, capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise MediaError("ffmpeg timed out")

    if result.returncode != 0 or not target.exists() or target.stat().st_size == 0:
        tail = (result.stderr or b"").decode("utf-8", "ignore").strip().splitlines()[-3:]
        raise MediaError(" / ".join(tail) or "ffmpeg failed")
    return target


def fetch(url: str, target, timeout: int = 300):
    with requests.get(url, stream=True, timeout=timeout, headers={"User-Agent": helpers.UA}) as response:
        response.raise_for_status()
        with open(target, "wb") as handle:
            for block in response.iter_content(65536):
                handle.write(block)
    return target


def resolve(items: list, quality: str) -> list:
    """Group by title+kind and pick the requested quality, falling back sensibly."""
    groups: dict = {}
    for title, url, kind, q in items:
        groups.setdefault((title, kind), []).append((url, q))

    output = []
    for (title, kind), candidates in groups.items():
        chosen = next((u for u, q in candidates if q == quality and helpers.is_mp4(u)), None)
        if chosen is None:
            chosen = next((u for u, q in candidates if q == quality), None)
        if chosen is None:
            chosen = next((u for u, _q in candidates if helpers.is_mp4(u)), None)
        if chosen is None:
            chosen = next((u for u, _q in candidates if helpers.is_hls(u)), None)
        if chosen is None and candidates:
            chosen = candidates[0][0]
        if chosen:
            output.append((title, helpers.playable(chosen), kind))
    return output


def _select(items: list, video_limit: int, pdf_limit: int) -> list:
    videos = [item for item in items if item[2] == "video"]
    pdfs = [item for item in items if item[2] == "pdf"]
    keep = {id(i) for i in (videos if video_limit <= 0 else videos[:video_limit])}
    keep |= {id(i) for i in (pdfs if pdf_limit <= 0 else pdfs[:pdf_limit])}
    return [item for item in items if id(item) in keep]


async def push_all(
    client,
    chat_id: int,
    items: list,
    status,
    video_limit: int,
    pdf_limit: int,
    cap_mb: int,
    timeout: int,
    quality: str = "720p",
    thumb: str | None = None,
    footer: str = "",
    batch: str = "",
) -> dict:
    resolved = resolve(items, quality)
    chosen = _select(resolved, video_limit, pdf_limit)
    total = len(chosen)
    sent = skipped = failed = 0
    counters = {"video": 0, "pdf": 0}

    for index, (title, url, kind) in enumerate(chosen, 1):
        counters[kind] += 1
        label = "Video" if kind == "video" else "PDF"
        try:
            await status.edit_text(f"**{label} {counters[kind]}** - {index}/{total}\n\n{title[:120]}")
        except Exception:
            pass

        suffix = ".mp4" if kind == "video" else ".pdf"
        target = helpers.out_path(f"f_{index}", suffix)

        try:
            if kind == "video":
                await asyncio.to_thread(to_mp4, url, target, timeout)
            else:
                await asyncio.to_thread(fetch, url, target, timeout)
        except Exception:
            failed += 1
            target.unlink(missing_ok=True)
            continue

        size_mb = target.stat().st_size // (1024 * 1024)
        if size_mb > cap_mb:
            skipped += 1
            target.unlink(missing_ok=True)
            continue

        parts = [f"**{batch}**" if batch else "", title[:800], footer]
        caption = "\n\n".join(part for part in parts if part).strip() or title[:900]

        try:
            if kind == "video":
                await client.send_video(
                    chat_id, str(target), caption=caption, supports_streaming=True, thumb=thumb
                )
            else:
                await client.send_document(
                    chat_id, str(target), caption=caption, file_name=f"{helpers.safe_name(title)}.pdf"
                )
            sent += 1
        except Exception:
            failed += 1
        finally:
            target.unlink(missing_ok=True)

    return {"sent": sent, "skipped": skipped, "failed": failed, "total": total}
'''

FILES["core/template.html"] = r'''<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{{batch_name}}</title>
<style>
  :root { color-scheme: light dark; }
  body { font-family: system-ui, sans-serif; margin: 0; padding: 1.5rem; background: #0f1115; color: #e8eaee; }
  h1 { font-size: 1.1rem; margin: 0 0 1rem; word-break: break-word; }
  table { width: 100%; border-collapse: collapse; font-size: .85rem; }
  td { padding: .5rem .4rem; border-bottom: 1px solid #262a33; vertical-align: top; }
  td:first-child { width: 45%; font-weight: 600; }
  a { color: #6cb6ff; word-break: break-all; text-decoration: none; }
  a:hover { text-decoration: underline; }
</style>
</head>
<body>
<h1>{{batch_name}}</h1>
<table><tbody>{{tbody_content}}</tbody></table>
</body>
</html>
'''

FILES["modules/__init__.py"] = r'''import glob
from os.path import basename, dirname, isfile


def _discover():
    files = glob.glob(dirname(__file__) + "/*.py")
    return sorted(
        basename(f)[:-3]
        for f in files
        if isfile(f) and not f.endswith("__init__.py") and not basename(f).startswith("_")
    )


ALL_MODULES = _discover()
__all__ = ALL_MODULES + ["ALL_MODULES"]
'''

FILES["modules/start.py"] = r'''import time

from pyrogram import filters

import config
from bot import app
from core import access, db, keyboards, texts
from core.apps import APPS

from modules import appx, careerwill, classplus, exampur, khan, media_cmd, pw

_last: dict = {}


@app.on_message(filters.command("start"))
async def start(client, message):
    if not await access.force_sub(client, message):
        return

    now = time.time()
    last = _last.get(message.from_user.id, 0)
    if now - last < config.RATE_LIMIT:
        return await message.reply_text(f"**Slow down, retry in {int(config.RATE_LIMIT - (now - last))}s.**")
    _last[message.from_user.id] = now

    await db.save_user(message.from_user.id, message.from_user.first_name or "")
    await message.reply_text(
        texts.START.format(mention=message.from_user.mention),
        reply_markup=keyboards.home(),
        disable_web_page_preview=True,
    )


@app.on_message(filters.command("help"))
async def help_cmd(_, message):
    await message.reply_text(texts.HELP)


@app.on_message(filters.command("howto"))
async def howto(_, message):
    await message.reply_text(texts.HOWTO, disable_web_page_preview=True)


@app.on_message(filters.command("appx"))
async def appx_cmd(client, message):
    if not await access.force_sub(client, message):
        return
    parts = message.text.split(maxsplit=1)
    if len(parts) == 2:
        return await appx.run(client, message, parts[1].strip(), "Custom", 0)
    await message.reply_text(texts.CUSTOM, reply_markup=keyboards.back("modes_"))


@app.on_callback_query()
async def callbacks(client, query):
    data = query.data or ""

    if data == "noop":
        return await query.answer()

    if data == "home_":
        await query.answer()
        return await query.message.edit_text(
            texts.START.format(mention=query.from_user.mention),
            reply_markup=keyboards.home(),
            disable_web_page_preview=True,
        )

    if data == "modes_":
        await query.answer()
        return await query.message.edit_text(texts.MODES, reply_markup=keyboards.modes())

    if data == "custom_":
        await query.answer()
        return await query.message.edit_text(texts.CUSTOM, reply_markup=keyboards.back("modes_"))

    if data.startswith("manual_"):
        page = int(data.split("_")[1] or 0)
        await query.answer()
        return await query.message.edit_text(
            texts.MANUAL.format(page=page + 1, total=len(keyboards.PAGES)),
            reply_markup=keyboards.manual(page),
        )

    if data == "plans_":
        await query.answer()
        return await query.message.edit_text(texts.PLANS, reply_markup=keyboards.back())

    if data == "help_":
        await query.answer()
        return await query.message.edit_text(texts.HELP, reply_markup=keyboards.back())

    if data == "howto_":
        await query.answer()
        return await query.message.edit_text(texts.HOWTO, reply_markup=keyboards.back())

    if data.startswith("apx:"):
        key = data.split(":", 1)[1]
        entry = APPS.get(key)
        if not entry:
            return await query.answer("Unknown platform", show_alert=True)
        name, host, engine = entry
        await query.answer()
        return await appx.run(client, query.message, host, name, engine)

    if data == "classplus_":
        await query.answer()
        return await classplus.run(client, query.message)

    if data == "khan_":
        await query.answer()
        return await khan.run(client, query.message)

    if data == "careerwill_":
        await query.answer()
        return await careerwill.run(client, query.message)

    if data == "exampur_":
        await query.answer()
        return await exampur.run(client, query.message)

    if data == "pw_":
        await query.answer()
        return await query.message.reply_text("**Pick a login method**", reply_markup=keyboards.pw_choice())

    if data == "pw_mobile_":
        await query.answer()
        return await pw.run(client, query.message, mobile=True)

    if data == "pw_token_":
        await query.answer()
        return await pw.run(client, query.message, mobile=False)

    if data == "close_data":
        await query.answer()
        try:
            await query.message.delete()
            await query.message.reply_to_message.delete()
        except Exception:
            pass
'''

FILES["modules/appx.py"] = r'''"""Generic Appx engine (v2 folder API + v3 live course API)."""

import asyncio
import json
from base64 import b64decode
from pathlib import Path

from Crypto.Cipher import AES
from Crypto.Util.Padding import unpad

import config
import helpers
from bot import app
from core import access, cache, health, hosts, keyboards, media, texts

_KEY = b"638udh3829162018"
_IV = b"fedcba9876543210"

LOGIN_HEADERS = {
    "Auth-Key": "appxapi",
    "User-Id": "-2",
    "Authorization": "",
    "User_app_category": "",
    "Language": "en",
    "Content-Type": "application/x-www-form-urlencoded",
    "Accept-Encoding": "gzip, deflate",
    "User-Agent": "okhttp/4.9.1",
}


class HostDown(RuntimeError):
    pass


def decrypt(value: str) -> str:
    if not value:
        return ""
    try:
        raw = b64decode(str(value).split(":")[0])
        if not raw:
            return ""
        return unpad(AES.new(_KEY, AES.MODE_CBC, _IV).decrypt(raw), 16).decode("utf-8", "ignore")
    except Exception:
        return ""


def normalise(host: str) -> str:
    host = (host or "").strip().rstrip("/")
    if not host:
        raise ValueError("empty api host")
    if not host.startswith(("http://", "https://")):
        host = "https://" + host
    return host


def preflight(api: str):
    if not health.resolves(api):
        raise HostDown(f"{api} does not resolve")
    result = health.probe(api)
    if not result["ok"]:
        raise HostDown(f"{api} unreachable ({result['code']})")


def auth_headers(user_id: str, token: str) -> dict:
    return {
        "Client-Service": "Appx",
        "source": "website",
        "Auth-Key": "appxapi",
        "Authorization": token,
        "User-ID": str(user_id),
    }


def anon_headers() -> dict:
    return {"Auth-Key": "appxapi", "Client-Service": "Appx", "source": "website", "User-ID": "0"}


def _json(response):
    try:
        return response.json()
    except Exception:
        from bs4 import BeautifulSoup

        return json.loads(str(BeautifulSoup(response.text, "html.parser")))


def login(sess, api: str, ident: str, password: str):
    response = sess.post(
        f"{api}/post/userLogin",
        data={"email": ident, "password": password},
        headers=LOGIN_HEADERS,
        timeout=30,
    )
    payload = _json(response)
    data = payload.get("data") or {}
    user_id, token = data.get("userid"), data.get("token")
    if not user_id or not token:
        raise RuntimeError(payload.get("message") or "login rejected")
    return str(user_id), str(token)


def courses(sess, api: str, user_id: str, headers: dict) -> list:
    for url in (
        f"{api}/get/get_all_purchases?userid={user_id}&item_type=10",
        f"{api}/get/mycourseweb?userid={user_id}",
    ):
        try:
            payload = _json(sess.get(url, headers=headers, timeout=30))
        except Exception:
            continue
        found = []
        for item in payload.get("data") or []:
            if isinstance(item.get("coursedt"), list):
                found += [(str(c.get("id")), c.get("course_name")) for c in item["coursedt"] if c.get("id")]
            elif item.get("id") and item.get("course_name"):
                found.append((str(item["id"]), item.get("course_name")))
        if found:
            return found
    return []


def _push(writer, item: dict):
    title = item.get("Title") or item.get("title")

    if item.get("material_type") == "PDF":
        link = decrypt(item.get("pdf_link", ""))
        if link:
            writer.add(title, link, "pdf")
        return

    if item.get("ytFlag") == 1 or item.get("ytflag") == 1:
        link = decrypt(item.get("file_link", ""))
        if link:
            writer.add(title, link, "video", "720p")
        return

    for link in item.get("download_links") or item.get("encrypted_links") or []:
        if isinstance(link, dict) and link.get("path"):
            url = decrypt(link["path"])
            if url:
                writer.add(title, url, "video", str(link.get("quality", "")))

    for key in ("pdf_link", "pdf_link2"):
        link = decrypt(item.get(key, ""))
        if link:
            writer.add(title, link, "pdf")


def extract_v3(sess, api: str, course_id: str, headers: dict, writer):
    payload = _json(
        sess.get(f"{api}/get/allsubjectfrmlivecourseclass?courseid={course_id}&start=-1", headers=headers, timeout=30)
    )
    for subject in payload.get("data") or []:
        subject_id = subject.get("subjectid")
        if not subject_id:
            continue
        topics = _json(
            sess.get(
                f"{api}/get/alltopicfrmlivecourseclass?courseid={course_id}&subjectid={subject_id}&start=-1",
                headers=headers,
                timeout=30,
            )
        )
        for topic in topics.get("data") or []:
            topic_id = topic.get("topicid")
            if not topic_id:
                continue
            for concept in (1, 2):
                url = (
                    f"{api}/get/livecourseclassbycoursesubtopconceptapiv3"
                    f"?courseid={course_id}&subjectid={subject_id}&topicid={topic_id}&conceptid={concept}&start=-1"
                )
                try:
                    items = _json(sess.get(url, headers=headers, timeout=30))
                except Exception:
                    continue
                for item in items.get("data") or []:
                    _push(writer, item)


def _detail(sess, api: str, course_id: str, video_id, headers: dict, writer):
    try:
        payload = _json(
            sess.get(
                f"{api}/get/fetchVideoDetailsById?course_id={course_id}&folder_wise_course=1"
                f"&ytflag=0&video_id={video_id}",
                headers=headers,
                timeout=30,
            )
        )
    except Exception:
        return
    data = payload.get("data") or {}
    title = data.get("Title")

    if data.get("download_link"):
        link = decrypt(data["download_link"])
        if link:
            writer.add(title, link, "video", "720p")

    for entry in data.get("encrypted_links") or []:
        if isinstance(entry, dict) and entry.get("path"):
            url = decrypt(entry["path"])
            if url:
                writer.add(title, url, "video", str(entry.get("quality", "")))

    for key in ("pdf_link", "pdf_link2"):
        link = decrypt(data.get(key, ""))
        if link:
            writer.add(title, link, "pdf")


def extract_v2(sess, api: str, course_id: str, headers: dict, writer, parent: str = "-1", depth: int = 0):
    if depth > 12:
        return
    try:
        payload = _json(
            sess.get(
                f"{api}/get/folder_contentsv2?course_id={course_id}&parent_id={parent}",
                headers=headers,
                timeout=30,
            )
        )
    except Exception:
        return
    for item in payload.get("data") or []:
        if item.get("material_type") == "FOLDER":
            extract_v2(sess, api, course_id, headers, writer, str(item.get("id")), depth + 1)
        else:
            _detail(sess, api, course_id, item.get("id"), headers, writer)


def _engine(sess, api, course_id, headers, engine, writer):
    if engine in (2, 0):
        extract_v2(sess, api, course_id, headers, writer)
    if len(writer) == 0 and engine in (3, 0):
        extract_v3(sess, api, course_id, headers, writer)
    if len(writer) == 0 and engine == 3:
        extract_v2(sess, api, course_id, headers, writer)


def build(sess, api: str, course_id: str, headers: dict, engine: int):
    writer = helpers.LineWriter(helpers.out_path(f"appx_{course_id}"))
    _engine(sess, api, course_id, headers, engine, writer)
    return writer


async def _collect_creds(client, chat_id):
    reply = await helpers.ask(client, chat_id, texts.ASK_CREDS)
    if not reply:
        return None
    raw = (reply.text or "").strip()
    try:
        await reply.delete()
    except Exception:
        pass
    if "*" in raw:
        left, right = raw.split("*", 1)
        left, right = left.strip(), right.strip()
        if left.isdigit() and len(right) > 12:
            return "token", left, right
        return "login", left, right
    if len(raw) > 20 and "@" not in raw and " " not in raw:
        return "token", None, raw
    return "bad", None, None


async def ask_options(client, message, default_name: str) -> dict:
    chat_id = message.chat.id
    options = {"batch": default_name, "quality": "720p", "thumb": None, "footer": ""}

    reply = await helpers.ask_photo(client, chat_id, texts.ASK_BATCH)
    if reply:
        if reply.text and not reply.text.startswith("/"):
            options["batch"] = reply.text.strip()[:60]
        try:
            await reply.delete()
        except Exception:
            pass

    choice = await helpers.ask_choice(client, chat_id, texts.ASK_QUALITY, keyboards.quality().inline_keyboard)
    if choice:
        options["quality"] = (choice.data or "q:720p").split(":", 1)[1]
        try:
            await choice.answer()
        except Exception:
            pass
        try:
            await choice.message.delete()
        except Exception:
            pass

    photo = await helpers.ask_photo(client, chat_id, texts.ASK_THUMB)
    if photo:
        if photo.photo:
            target = helpers.out_path("thumb", ".jpg")
            try:
                await photo.download(str(target))
                options["thumb"] = str(target)
            except Exception:
                pass
        try:
            await photo.delete()
        except Exception:
            pass

    foot = await helpers.ask_photo(client, chat_id, texts.ASK_FOOTER)
    if foot:
        if foot.text and not foot.text.startswith("/"):
            options["footer"] = foot.text.strip()[:120]
        try:
            await foot.delete()
        except Exception:
            pass

    return options


async def run(client, message, host: str, name: str, engine: int = 3):
    chat_id = message.chat.id
    if not await access.is_premium(message.from_user.id):
        return await message.reply_text(texts.PREMIUM_ONLY)

    async with helpers.chat_lock(chat_id):
        sess = helpers.session()
        try:
            api = normalise(host)
            preflight(api)

            headers = None
            user_id = None
            source = None
            stored = await hosts.get(api)
            stored_allowed = message.from_user.id in config.SUDO_USERS or config.FREE_FOR_ALL

            if stored and stored_allowed:
                headers = auth_headers(stored["user_id"], stored["token"])
                user_id = stored["user_id"]
                source = "stored"
            elif config.GUEST_MODE and message.from_user.id in config.SUDO_USERS:
                headers = anon_headers()
                user_id = "0"
                source = "guest"

            status = await message.reply_text(texts.GUEST_NOTE if source == "guest" else "**Connecting...**")

            if source is None:
                creds = await _collect_creds(client, chat_id)
                if not creds:
                    return await status.edit_text(texts.ASK_TIMEOUT)
                mode, ident, value = creds
                if mode == "bad":
                    return await status.edit_text(texts.BAD_FORMAT)
                if mode == "login":
                    user_id, token = await asyncio.to_thread(login, sess, api, ident, value)
                else:
                    token = value
                    user_id = ident
                    if not user_id:
                        got = await helpers.ask(client, chat_id, texts.ASK_USERID)
                        if not got:
                            return await status.edit_text(texts.ASK_TIMEOUT)
                        user_id = (got.text or "").strip()
                        try:
                            await got.delete()
                        except Exception:
                            pass
                headers = auth_headers(user_id, token)
                source = "login"
                if config.AUTO_TOKEN:
                    try:
                        await hosts.set_token(api, user_id, token, f"auto:{message.from_user.id}")
                    except Exception:
                        pass

            found = []
            if source != "guest":
                found = await asyncio.to_thread(courses, sess, api, user_id, headers)

            if found:
                listing = "\n".join(f"`{cid}` - **{cname}**" for cid, cname in found)
                for part in helpers.chunk(listing, 3500):
                    await message.reply_text(part)
            else:
                await status.edit_text(texts.NO_PURCHASES if source != "guest" else texts.NO_COURSE_ID)

            pick = await helpers.ask(client, chat_id, texts.ASK_COURSE)
            if not pick:
                return await message.reply_text(texts.ASK_TIMEOUT)
            course_id = (pick.text or "").strip()
            try:
                await pick.delete()
            except Exception:
                pass

            course_name = next((n for i, n in found if i == course_id), course_id)
            digest = cache.key(message.from_user.id, api, course_id)
            cached = cache.get(digest, config.CACHE_TTL)
            if cached:
                await helpers.deliver(
                    client, chat_id, cached, texts.CAPTION.format(app=name, course=course_name, count=0)
                )
                return await status.edit_text(texts.CACHED)

            await status.edit_text(texts.WORKING)
            try:
                writer = await asyncio.wait_for(
                    asyncio.to_thread(build, sess, api, course_id, headers, engine),
                    config.EXTRACT_TIMEOUT,
                )
            except asyncio.TimeoutError:
                return await status.edit_text(texts.TIMEOUT.format(seconds=config.EXTRACT_TIMEOUT))

            if len(writer) == 0:
                if source == "guest":
                    return await status.edit_text(texts.GUEST_EMPTY)
                if source == "stored":
                    return await status.edit_text(texts.STORED_EMPTY)
                if engine == 0:
                    return await status.edit_text(texts.NO_LINKS_NON_APPX)
                return await status.edit_text(texts.NO_LINKS)

            if config.PREVIEW_COUNT:
                preview = "\n".join(f"{t}: {u}" for t, u, _k, _q in writer.items()[: config.PREVIEW_COUNT])
                await message.reply_text(f"**Preview**\n\n{preview}", disable_web_page_preview=True)

            path = await asyncio.to_thread(writer.save)
            cache.put(digest, path)
            await helpers.deliver(
                client, chat_id, path, texts.CAPTION.format(app=name, course=course_name, count=len(writer))
            )
            await helpers.send_log(client, f"{name} | {course_name} | {len(writer)} links | {source}")

            items = writer.items()
            if config.MEDIA_MODE and items:
                options = await ask_options(client, message, course_name)
                await status.edit_text(
                    texts.OPTIONS_DONE.format(
                        batch=options["batch"],
                        quality=options["quality"],
                        thumb="yes" if options["thumb"] else "no",
                        footer=options["footer"] or "-",
                    )
                )
                stats = await media.push_all(
                    client,
                    chat_id,
                    items,
                    status,
                    config.MEDIA_LIMIT,
                    config.PDF_LIMIT,
                    config.MEDIA_MAX_MB,
                    config.MEDIA_TIMEOUT,
                    quality=options["quality"],
                    thumb=options["thumb"],
                    footer=options["footer"],
                    batch=options["batch"],
                )
                if options["thumb"]:
                    Path(options["thumb"]).unlink(missing_ok=True)
                await status.edit_text(texts.MEDIA_DONE.format(**stats))
            else:
                await status.edit_text(texts.DONE.format(count=len(writer)))
        except HostDown as error:
            await message.reply_text(texts.HOST_DOWN.format(host=error))
        except Exception as error:
            await message.reply_text(texts.FAILED.format(error=str(error)[:200]))
        finally:
            sess.close()
'''

FILES["modules/media_cmd.py"] = r'''import asyncio
import shutil

from pyrogram import filters

import config
import helpers
from bot import app
from core import access, media, texts


@app.on_message(filters.command("video"))
async def video_cmd(client, message):
    if not await access.is_premium(message.from_user.id):
        return await message.reply_text(texts.PREMIUM_ONLY)

    parts = message.text.split(maxsplit=1)
    if len(parts) < 2:
        return await message.reply_text(texts.VIDEO_USAGE)

    if not shutil.which("ffmpeg"):
        return await message.reply_text(texts.VIDEO_NO_FFMPEG)

    url = helpers.playable(parts[1].strip())
    status = await message.reply_text(texts.VIDEO_WORKING)
    target = helpers.out_path(f"video_{message.id}", ".mp4")

    try:
        await asyncio.to_thread(media.to_mp4, url, target, config.MEDIA_TIMEOUT)
    except media.MediaError as error:
        return await status.edit_text(texts.VIDEO_FAILED.format(error=str(error)[:200]))

    size = target.stat().st_size
    if size > config.MAX_UPLOAD:
        await message.reply_text(
            f"**{size // 1024 // 1024} MB hai, cap {config.MAX_UPLOAD_MB} MB.** Session string daalo."
        )

    try:
        await client.send_video(
            message.chat.id,
            str(target),
            caption=texts.VIDEO_CAPTION.format(mb=size // 1024 // 1024),
            supports_streaming=True,
        )
    except Exception as error:
        await message.reply_text(texts.VIDEO_FAILED.format(error=str(error)[:200]))
    finally:
        target.unlink(missing_ok=True)
        try:
            await status.delete()
        except Exception:
            pass
'''

FILES["modules/classplus.py"] = r'''import asyncio
import json

import helpers
from bot import app
from core import access, texts

API = "https://api.classplusapp.com/v2"
TEMPLATE = helpers.BASE_DIR / "core" / "template.html"

HEADERS = {
    "accept-encoding": "gzip",
    "accept-language": "EN",
    "api-version": "51",
    "app-version": "1.6.0",
    "build-number": "51",
    "connection": "Keep-Alive",
    "content-type": "application/json",
    "device-details": "Xiaomi_Redmi 7_SDK-32",
    "device-id": "c28d3cb16bbdac01",
    "host": "api.classplusapp.com",
    "region": "IN",
    "user-agent": "Mobile-Android",
}


def html_page(target, batch_name: str, rows: list):
    cells = "".join(
        f'<tr><td>{title}</td><td><a href="{url}" target="_blank">{url}</a></td></tr>' for title, url in rows
    )
    body = TEMPLATE.read_text(encoding="utf-8")
    target.write_text(
        body.replace("{{tbody_content}}", cells).replace("{{batch_name}}", batch_name), encoding="utf-8"
    )
    return target


def walk(sess, course_id: str, folder_id: str = "0") -> list:
    payload = sess.get(
        f"{API}/course/content/get", params={"courseId": course_id, "folderId": folder_id}, timeout=30
    ).json()
    rows = []
    for item in (payload.get("data") or {}).get("courseContent") or []:
        if item.get("contentType") == 1:
            resources = item.get("resources") or {}
            if resources.get("videos") or resources.get("files"):
                rows += walk(sess, course_id, str(item.get("id")))
        elif item.get("url"):
            rows.append((item.get("name") or "Untitled", item["url"]))
    return rows


def login(sess, creds: str):
    sess.headers.update(HEADERS)
    if "\n" not in creds:
        sess.headers["x-access-token"] = creds.strip()
        payload = sess.get(f"{API}/users/details", timeout=30).json()
        return str(payload["data"]["responseData"]["user"]["id"]), None

    org_code, phone = [part.strip() for part in creds.split("\n")[:2]]
    org = sess.get(f"{API}/orgs/{org_code}", timeout=30).json()
    org_id = int(org["data"]["orgId"])
    generated = sess.post(
        f"{API}/otp/generate",
        data=json.dumps(
            {
                "countryExt": "91",
                "mobile": phone,
                "viaSms": 1,
                "orgId": org_id,
                "eventType": "login",
                "otpHash": "j7ej6eW5VO",
            }
        ),
        timeout=30,
    ).json()
    return None, (org_id, phone, generated["data"]["sessionId"])


def verify(sess, org_id, phone, session_id, otp):
    payload = sess.post(
        f"{API}/users/verify",
        data=json.dumps(
            {
                "otp": otp,
                "sessionId": session_id,
                "orgId": org_id,
                "fingerprintId": "a3ee05fbde3958184f682839be4fd0f7",
                "countryExt": "91",
                "mobile": phone,
            }
        ),
        timeout=30,
    ).json()
    data = payload["data"]
    sess.headers["x-access-token"] = data["token"]
    return str(data["user"]["id"]), data["token"]


def my_courses(sess, user_id: str) -> list:
    payload = sess.get(
        f"{API}/profiles/users/data", params={"userId": user_id, "tabCategoryId": 3}, timeout=30
    ).json()
    return (payload.get("data") or {}).get("responseData", {}).get("coursesData") or []


async def run(client, message):
    chat_id = message.chat.id
    if not await access.is_premium(message.from_user.id):
        return await message.reply_text(texts.PREMIUM_ONLY)

    async with helpers.chat_lock(chat_id):
        sess = helpers.session()
        try:
            reply = await helpers.ask(
                client, chat_id, "**Send `org code` + newline + `phone`, or just an access token.**"
            )
            if not reply:
                return await message.reply_text(texts.ASK_TIMEOUT)
            creds = (reply.text or "").strip()
            try:
                await reply.delete()
            except Exception:
                pass

            status = await message.reply_text("**Logging in...**")
            user_id, pending = await asyncio.to_thread(login, sess, creds)

            if pending:
                org_id, phone, session_id = pending
                otp_msg = await helpers.ask(client, chat_id, "**Send the OTP.**")
                if not otp_msg:
                    return await status.edit_text(texts.ASK_TIMEOUT)
                otp = (otp_msg.text or "").strip()
                try:
                    await otp_msg.delete()
                except Exception:
                    pass
                user_id, token = await asyncio.to_thread(verify, sess, org_id, phone, session_id, otp)
                await message.reply_text(f"**Token for later use:**\n`{token}`")

            courses = await asyncio.to_thread(my_courses, sess, user_id)
            if not courses:
                return await status.edit_text(texts.NO_COURSES)

            listing = "\n".join(f"{i}. {c.get('name')}" for i, c in enumerate(courses, 1))
            await status.edit_text(f"**Courses**\n\n{listing}")

            pick = await helpers.ask(client, chat_id, "**Send the index number of the course.**")
            if not pick:
                return await message.reply_text(texts.ASK_TIMEOUT)
            index = (pick.text or "").strip()
            if not index.isdigit() or not (1 <= int(index) <= len(courses)):
                return await message.reply_text("**Invalid index.**")
            course = courses[int(index) - 1]

            note = await message.reply_text(texts.WORKING)
            rows = await asyncio.to_thread(walk, sess, str(course["id"]))
            if not rows:
                return await note.edit_text(texts.NO_LINKS)

            base = helpers.safe_name(course.get("name"))
            txt = helpers.out_path(base)
            txt.write_text("\n".join(f"{t}: {u}" for t, u in rows), encoding="utf-8")
            html = html_page(helpers.out_path(base, ".html"), course.get("name") or base, rows)

            caption = texts.CAPTION.format(app="ClassPlus", course=course.get("name"), count=len(rows))
            await client.send_document(chat_id, str(txt), caption=caption)
            await client.send_document(chat_id, str(html), caption=caption)
            for path in (txt, html):
                path.unlink(missing_ok=True)
            await note.edit_text(texts.DONE.format(count=len(rows)))
        except Exception as error:
            await message.reply_text(texts.FAILED.format(error=str(error)[:200]))
        finally:
            sess.close()
'''

FILES["modules/pw.py"] = r'''import asyncio

import helpers
from bot import app
from core import access, texts

BASE = "https://api.penpencil.co"
ORG = "5eb393ee95fab7468a79d189"

HEADERS = {
    "Content-Type": "application/json",
    "Client-Id": ORG,
    "Client-Type": "WEB",
    "Client-Version": "2.6.12",
    "User-Agent": helpers.UA,
}


def request_otp(sess, phone: str):
    sess.post(
        f"{BASE}/v1/users/get-otp",
        params={"smsType": "0"},
        headers=HEADERS,
        json={"username": phone, "countryCode": "+91", "organizationId": ORG},
        timeout=30,
    )


def fetch_token(sess, phone: str, otp: str) -> str:
    payload = sess.post(
        f"{BASE}/v3/oauth/token",
        headers=HEADERS,
        json={
            "username": phone,
            "otp": otp,
            "client_id": "system-admin",
            "client_secret": "KjPXuAVfC5xbmgreETNMaL7z",
            "grant_type": "password",
            "organizationId": ORG,
            "latitude": 0,
            "longitude": 0,
        },
        timeout=30,
    ).json()
    return payload["data"]["access_token"]


def api_headers(token: str) -> dict:
    return {
        "authorization": f"Bearer {token}",
        "client-id": ORG,
        "client-version": "12.84",
        "client-type": "MOBILE",
        "user-agent": "Android",
        "content-type": "application/json; charset=UTF-8",
    }


def batches(sess, headers: dict) -> list:
    payload = sess.get(
        f"{BASE}/v3/batches/my-batches",
        headers=headers,
        params={"mode": "1", "filter": "false", "limit": "50", "page": "1", "organisationId": ORG},
        timeout=30,
    ).json()
    return payload.get("data") or []


def _pages(sess, headers: dict, url: str, content_type: str, writer, subject: str):
    page = 1
    while page <= 60:
        payload = sess.get(
            url,
            headers=headers,
            params={"page": str(page), "contentType": content_type, "tag": ""},
            timeout=30,
        ).json()
        items = payload.get("data") or []
        if not items:
            return
        for item in items:
            if content_type == "videos" and item.get("url"):
                writer.add(f"{subject} - {item.get('topic', '')}", item["url"], "video", "720p")
            if content_type == "notes":
                for homework in item.get("homeworkIds") or []:
                    attachments = homework.get("attachmentIds") or {}
                    base, key = attachments.get("baseUrl"), attachments.get("key")
                    if base and key:
                        writer.add(item.get("topic", "Notes"), base + key, "pdf")
        page += 1


def collect(sess, headers: dict, batch_id: str):
    detail = sess.get(f"{BASE}/v3/batches/{batch_id}/details", headers=headers, timeout=30).json()
    batch_name = (detail.get("data") or {}).get("name") or batch_id
    writer = helpers.LineWriter(helpers.out_path(f"pw_{batch_name}"))
    for subject in (detail.get("data") or {}).get("subjects") or []:
        subject_id = subject.get("subjectId")
        if not subject_id:
            continue
        url = f"{BASE}/v3/batches/{batch_id}/subject/{subject_id}/contents"
        _pages(sess, headers, url, "videos", writer, subject.get("subject", ""))
        _pages(sess, headers, url, "notes", writer, subject.get("subject", ""))
    return writer, batch_name


async def run(client, message, mobile: bool = True):
    chat_id = message.chat.id
    if not await access.is_premium(message.from_user.id):
        return await message.reply_text(texts.PREMIUM_ONLY)

    async with helpers.chat_lock(chat_id):
        sess = helpers.session()
        try:
            if mobile:
                phone_msg = await helpers.ask(client, chat_id, "**Send your PW mobile number, digits only.**")
                if not phone_msg:
                    return await message.reply_text(texts.ASK_TIMEOUT)
                phone = (phone_msg.text or "").strip()
                try:
                    await phone_msg.delete()
                except Exception:
                    pass
                await asyncio.to_thread(request_otp, sess, phone)
                otp_msg = await helpers.ask(client, chat_id, "**Send the OTP.**")
                if not otp_msg:
                    return await message.reply_text(texts.ASK_TIMEOUT)
                otp = (otp_msg.text or "").strip()
                try:
                    await otp_msg.delete()
                except Exception:
                    pass
                token = await asyncio.to_thread(fetch_token, sess, phone, otp)
                await message.reply_text(f"**Token for later use:**\n`{token}`")
            else:
                token_msg = await helpers.ask(client, chat_id, "**Send your PW access token.**")
                if not token_msg:
                    return await message.reply_text(texts.ASK_TIMEOUT)
                token = (token_msg.text or "").strip()
                try:
                    await token_msg.delete()
                except Exception:
                    pass

            headers = api_headers(token)
            status = await message.reply_text("**Logging in...**")
            found = await asyncio.to_thread(batches, sess, headers)
            if not found:
                return await status.edit_text(texts.NO_COURSES)

            listing = "\n".join(f"`{b.get('_id')}` - **{b.get('name')}**" for b in found)
            await status.edit_text(f"**Batches**\n\n{listing}")

            pick = await helpers.ask(client, chat_id, "**Send the Batch ID.**")
            if not pick:
                return await message.reply_text(texts.ASK_TIMEOUT)
            batch_id = (pick.text or "").strip()
            if batch_id not in {b.get("_id") for b in found}:
                return await message.reply_text("**Unknown Batch ID.**")

            await status.edit_text(texts.WORKING)
            writer, batch_name = await asyncio.to_thread(collect, sess, headers, batch_id)
            if len(writer) == 0:
                return await status.edit_text(texts.NO_LINKS)

            path = await asyncio.to_thread(writer.save)
            await helpers.deliver(
                client,
                chat_id,
                path,
                texts.CAPTION.format(app="Physics Wallah", course=batch_name, count=len(writer)),
            )
            await status.edit_text(texts.DONE.format(count=len(writer)))
        except Exception as error:
            await message.reply_text(texts.FAILED.format(error=str(error)[:200]))
        finally:
            sess.close()
'''

FILES["modules/khan.py"] = r'''import asyncio

import helpers
from bot import app
from core import access, texts

BASE = "https://khanglobalstudies.com"


def login(sess, ident: str, password: str) -> str:
    payload = sess.post(
        f"{BASE}/api/login-with-password",
        data={"phone": ident, "password": password},
        headers={"content-type": "application/x-www-form-urlencoded", "user-agent": "okhttp/3.9.1"},
        timeout=30,
    ).json()
    token = payload.get("token")
    if not token:
        raise RuntimeError(payload.get("message") or "login rejected")
    return token


def headers(token: str) -> dict:
    return {"authorization": f"Bearer {token}", "user-agent": "okhttp/3.9.1"}


def courses(sess, hdr: dict) -> list:
    payload = sess.get(f"{BASE}/api/user/v2/courses", headers=hdr, timeout=30).json()
    return [(str(c["id"]), c.get("title")) for c in payload if c.get("id")]


def collect(sess, hdr: dict, course_id: str) -> helpers.LineWriter:
    writer = helpers.LineWriter(helpers.out_path(f"khan_{course_id}"))
    lessons = sess.get(f"{BASE}/api/user/courses/{course_id}/v2-lessons", headers=hdr, timeout=30).json()
    for lesson in lessons or []:
        lesson_id = lesson.get("id")
        if not lesson_id:
            continue
        try:
            detail = sess.get(f"{BASE}/api/lessons/{lesson_id}", headers=hdr, timeout=30).json()
        except Exception:
            continue
        for video in detail.get("videos") or []:
            if video.get("video_url"):
                writer.add(video.get("name"), video["video_url"], "video", "720p")
    return writer


async def run(client, message):
    chat_id = message.chat.id
    if not await access.is_premium(message.from_user.id):
        return await message.reply_text(texts.PREMIUM_ONLY)

    async with helpers.chat_lock(chat_id):
        sess = helpers.session()
        try:
            creds_msg = await helpers.ask(client, chat_id, texts.ASK_CREDS)
            if not creds_msg:
                return await message.reply_text(texts.ASK_TIMEOUT)
            raw = (creds_msg.text or "").strip()
            try:
                await creds_msg.delete()
            except Exception:
                pass
            if "*" not in raw:
                return await message.reply_text(texts.BAD_FORMAT)
            ident, password = raw.split("*", 1)

            status = await message.reply_text("**Logging in...**")
            token = await asyncio.to_thread(login, sess, ident.strip(), password.strip())
            hdr = headers(token)

            found = await asyncio.to_thread(courses, sess, hdr)
            if not found:
                return await status.edit_text(texts.NO_COURSES)

            listing = "\n".join(f"`{cid}` - **{cname}**" for cid, cname in found)
            await status.edit_text(f"**Batches**\n\n{listing}")

            pick = await helpers.ask(client, chat_id, "**Send the Batch ID.**")
            if not pick:
                return await message.reply_text(texts.ASK_TIMEOUT)
            course_id = (pick.text or "").strip()
            course_name = next((n for i, n in found if i == course_id), course_id)

            await status.edit_text(texts.WORKING)
            writer = await asyncio.to_thread(collect, sess, hdr, course_id)
            if len(writer) == 0:
                return await status.edit_text(texts.NO_LINKS)

            path = await asyncio.to_thread(writer.save)
            await helpers.deliver(
                client, chat_id, path, texts.CAPTION.format(app="Khan GS", course=course_name, count=len(writer))
            )
            await helpers.send_log(client, f"Khan GS | {course_name} | {len(writer)} links")
            await status.edit_text(texts.DONE.format(count=len(writer)))
        except Exception as error:
            await message.reply_text(texts.FAILED.format(error=str(error)[:200]))
        finally:
            sess.close()
'''

FILES["modules/careerwill.py"] = r'''import asyncio

import helpers
from bot import app
from core import access, texts

BASE = "https://elearn.crwilladmin.com/api/v5"
BCOV = "BCpkADawqM1474MvKwYlMRZNBPoqkJY-UWm7zE1U769d5r5kqTjG0v8L-THXuVZtdIQJpfMPB37L_VJQxTKeNeLO2Eac_yMywEgyV9GjFDQ2LTiT4FEiHhKAUvdbx9ku6fGnQKSMB8J5uIDd"

HEADERS = {
    "accept": "application/json",
    "content-type": "application/x-www-form-urlencoded",
    "origin": "https://web.careerwill.com",
    "referer": "https://web.careerwill.com/",
    "user-agent": "okhttp/5.2",
}


def auth(sess, raw: str) -> str:
    if "*" not in raw:
        return raw.strip()
    ident, password = raw.split("*", 1)
    payload = sess.post(
        f"{BASE}/login-other",
        headers=HEADERS,
        data={"email": ident.strip(), "password": password.strip()},
        timeout=30,
    ).json()
    token = (payload.get("data") or {}).get("token")
    if not token:
        raise RuntimeError(payload.get("message") or "login rejected")
    return token


def batches(sess, hdr: dict) -> list:
    payload = sess.get(f"{BASE}/my-batch", headers=hdr, timeout=30).json()
    return (payload.get("data") or {}).get("batchData") or []


def collect(sess, hdr: dict, batch_id: str):
    detail = sess.get(f"{BASE}/batch-detail/{batch_id}", headers=hdr, timeout=30).json()
    batch_name = ((detail.get("data") or {}).get("class_list") or {}).get("batchName") or batch_id
    writer = helpers.LineWriter(helpers.out_path(f"cw_{batch_name}"))

    topics = sess.get(f"{BASE}/batch-topic/{batch_id}?type=class", headers=hdr, timeout=30).json()
    for topic in (topics.get("data") or {}).get("batch_topic") or []:
        topic_id = topic.get("id")
        if not topic_id:
            continue
        payload = sess.get(f"{BASE}/batch-detail/{batch_id}?topicId={topic_id}", headers=hdr, timeout=30).json()
        lessons = ((payload.get("data") or {}).get("class_list") or {}).get("classes") or []
        for lesson in reversed(lessons):
            lesson_id = lesson.get("id")
            if not lesson_id:
                continue
            try:
                url = sess.get(f"{BASE}/class-detail/{lesson_id}", headers=hdr, timeout=30).json()["data"][
                    "class_detail"
                ]["lessonUrl"]
            except Exception:
                continue
            if str(url).startswith(("62", "63")):
                try:
                    token = sess.get(
                        f"{BASE}/livestreamToken?base=web&module=batch&type=brightcove&vid={lesson_id}",
                        headers=hdr,
                        timeout=30,
                    ).json()["data"]["token"]
                    sources = sess.get(
                        f"https://edge.api.brightcove.com/playback/v1/accounts/6206459123001/videos/{url}",
                        headers={"BCOV-POLICY": BCOV},
                        timeout=30,
                    ).json()
                    stream = next(
                        (s.get("src") for s in sources.get("sources", []) if s.get("ext_x_version") == "4"), ""
                    )
                    if stream:
                        writer.add(lesson.get("lessonName"), f"{stream}&bcov_auth={token}", "video", "720p")
                except Exception:
                    continue
            else:
                writer.add(lesson.get("lessonName"), f"https://www.youtube.com/embed/{url}", "video", "720p")
    return writer, batch_name


async def run(client, message):
    chat_id = message.chat.id
    if not await access.is_premium(message.from_user.id):
        return await message.reply_text(texts.PREMIUM_ONLY)

    async with helpers.chat_lock(chat_id):
        sess = helpers.session()
        try:
            creds = await helpers.ask(client, chat_id, texts.ASK_CREDS)
            if not creds:
                return await message.reply_text(texts.ASK_TIMEOUT)
            raw = (creds.text or "").strip()
            try:
                await creds.delete()
            except Exception:
                pass

            status = await message.reply_text("**Logging in...**")
            token = await asyncio.to_thread(auth, sess, raw)
            hdr = dict(HEADERS)
            hdr["token"] = token

            found = await asyncio.to_thread(batches, sess, hdr)
            if not found:
                return await status.edit_text(texts.NO_COURSES)

            listing = "\n".join(
                f"`{b.get('id')}` - **{b.get('batchName')}** ({b.get('instructorName', '-')})" for b in found
            )
            await status.edit_text(f"**Batches**\n\n{listing}")

            pick = await helpers.ask(client, chat_id, "**Send the Batch ID.**")
            if not pick:
                return await message.reply_text(texts.ASK_TIMEOUT)
            batch_id = (pick.text or "").strip()

            await status.edit_text(texts.WORKING)
            writer, batch_name = await asyncio.to_thread(collect, sess, hdr, batch_id)
            if len(writer) == 0:
                return await status.edit_text(texts.NO_LINKS)

            path = await asyncio.to_thread(writer.save)
            await helpers.deliver(
                client, chat_id, path, texts.CAPTION.format(app="Careerwill", course=batch_name, count=len(writer))
            )
            await status.edit_text(texts.DONE.format(count=len(writer)))
        except Exception as error:
            await message.reply_text(texts.FAILED.format(error=str(error)[:200]))
        finally:
            sess.close()
'''

FILES["modules/exampur.py"] = r'''import asyncio

import helpers
from bot import app
from core import access, texts

BASE = "https://auth.exampurcache.xyz"


def auth(sess, ident: str, password: str) -> str:
    payload = sess.post(
        f"{BASE}/auth/login",
        json={"phone_ext": "91", "phone": ident, "email": ident, "password": password},
        headers={
            "appauthtoken": "no_token",
            "user-agent": "Dart/2.15(dart:io)",
            "content-type": "application/json; charset=UTF-8",
        },
        timeout=30,
    ).json()
    token = (payload.get("data") or {}).get("authToken")
    if not token:
        raise RuntimeError(payload.get("message") or "login rejected")
    return token


def hdr(token: str) -> dict:
    return {"appauthtoken": token, "user-agent": "Dart/2.15(dart:io)"}


def batches(sess, headers: dict) -> list:
    payload = sess.get(f"{BASE}/mycourses", headers=headers, timeout=30).json()
    return [(str(b["_id"]), b.get("title")) for b in payload.get("data") or [] if b.get("_id")]


def collect(sess, headers: dict, batch_id: str) -> helpers.LineWriter:
    writer = helpers.LineWriter(helpers.out_path(f"exampur_{batch_id}"))
    subjects = sess.get(f"{BASE}/course_subject/{batch_id}", headers=headers, timeout=30).json().get("data") or []
    for subject in subjects:
        subject_id = subject.get("_id")
        if not subject_id:
            continue
        chapters = (
            sess.get(f"{BASE}/course_material/chapter/{subject_id}/{batch_id}", headers=headers, timeout=30)
            .json()
            .get("data")
            or []
        )
        for chapter in chapters:
            materials = (
                sess.get(
                    f"{BASE}/course_material/material/{subject_id}/{batch_id}/{chapter}",
                    headers=headers,
                    timeout=30,
                )
                .json()
                .get("data")
                or []
            )
            for item in materials:
                writer.add(item.get("title"), item.get("video_link"), "video", "720p")
    return writer


async def run(client, message):
    chat_id = message.chat.id
    if not await access.is_premium(message.from_user.id):
        return await message.reply_text(texts.PREMIUM_ONLY)

    async with helpers.chat_lock(chat_id):
        sess = helpers.session()
        try:
            creds = await helpers.ask(client, chat_id, texts.ASK_CREDS)
            if not creds:
                return await message.reply_text(texts.ASK_TIMEOUT)
            raw = (creds.text or "").strip()
            try:
                await creds.delete()
            except Exception:
                pass
            if "*" not in raw:
                return await message.reply_text(texts.BAD_FORMAT)
            ident, password = raw.split("*", 1)

            status = await message.reply_text("**Logging in...**")
            token = await asyncio.to_thread(auth, sess, ident.strip(), password.strip())
            headers = hdr(token)

            found = await asyncio.to_thread(batches, sess, headers)
            if not found:
                return await status.edit_text(texts.NO_COURSES)

            listing = "\n".join(f"`{bid}` - **{name}**" for bid, name in found)
            await status.edit_text(f"**Batches**\n\n{listing}")

            pick = await helpers.ask(client, chat_id, "**Send the Batch ID.**")
            if not pick:
                return await message.reply_text(texts.ASK_TIMEOUT)
            batch_id = (pick.text or "").strip()
            batch_name = next((n for i, n in found if i == batch_id), batch_id)

            await status.edit_text(texts.WORKING)
            writer = await asyncio.to_thread(collect, sess, headers, batch_id)
            if len(writer) == 0:
                return await status.edit_text(texts.NO_LINKS)

            path = await asyncio.to_thread(writer.save)
            await helpers.deliver(
                client, chat_id, path, texts.CAPTION.format(app="Exampur", course=batch_name, count=len(writer))
            )
            await status.edit_text(texts.DONE.format(count=len(writer)))
        except Exception as error:
            await message.reply_text(texts.FAILED.format(error=str(error)[:200]))
        finally:
            sess.close()
'''

FILES["modules/plans.py"] = r'''import datetime

import pytz
from pyrogram import filters

import config
from bot import app
from core import db, texts

IST = pytz.timezone("Asia/Kolkata")
UNITS = {
    "s": 1,
    "sec": 1,
    "min": 60,
    "hour": 3600,
    "day": 86400,
    "week": 604800,
    "month": 2592000,
    "year": 31536000,
}


def to_seconds(value: str, unit: str) -> int:
    try:
        amount = int(value)
    except ValueError:
        return 0
    return amount * UNITS.get(unit.lower().rstrip("s"), 0)


def stamp(moment: datetime.datetime) -> str:
    return moment.astimezone(IST).strftime("%d-%m-%Y %I:%M:%S %p IST")


def aware(moment: datetime.datetime) -> datetime.datetime:
    return moment if moment.tzinfo else moment.replace(tzinfo=datetime.timezone.utc)


@app.on_message(filters.command("plans"))
async def plans(_, message):
    await message.reply_text(texts.PLANS)


@app.on_message(filters.command("myplan"))
async def myplan(_, message):
    doc = await db.get_premium(message.from_user.id)
    expiry = doc.get("expire_date") if doc else None
    if not expiry:
        return await message.reply_text("**No active plan.** Send `/plans`.")
    expiry = aware(expiry)
    left = expiry - datetime.datetime.now(datetime.timezone.utc)
    if left.total_seconds() <= 0:
        return await message.reply_text("**Plan expired.** Send `/plans`.")
    days, rest = divmod(int(left.total_seconds()), 86400)
    hours = rest // 3600
    await message.reply_text(f"**Premium active**\n\nLeft: `{days}d {hours}h`\nExpires: `{stamp(expiry)}`")


@app.on_message(filters.command("add_premium") & filters.user(config.SUDO_USERS))
async def add_premium(client, message):
    parts = message.text.split()
    if len(parts) < 4:
        return await message.reply_text("**Usage:** `/add_premium user_id 30 day`")
    try:
        user_id = int(parts[1])
    except ValueError:
        return await message.reply_text("**user_id must be numeric.**")

    seconds = to_seconds(parts[2], parts[3])
    if seconds <= 0:
        return await message.reply_text("**Bad duration.** Try `30 day`, `12 hour`, `1 month`.")

    expiry = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=seconds)
    await db.add_premium(user_id, expiry)
    await message.reply_text(f"**Added for** `{user_id}` **until** `{stamp(expiry)}`")

    try:
        await client.send_message(user_id, f"**Premium activated**\n\nExpires: `{stamp(expiry)}`")
    except Exception:
        pass

    if config.PREMIUM_LOGS:
        try:
            await client.send_message(config.PREMIUM_LOGS, f"#premium `{user_id}` `{stamp(expiry)}`")
        except Exception:
            pass


@app.on_message(filters.command("remove_premium") & filters.user(config.SUDO_USERS))
async def remove_premium(_, message):
    parts = message.text.split()
    if len(parts) < 2:
        return await message.reply_text("**Usage:** `/remove_premium user_id`")
    try:
        user_id = int(parts[1])
    except ValueError:
        return await message.reply_text("**user_id must be numeric.**")
    if not await db.get_premium(user_id):
        return await message.reply_text("**That user has no plan.**")
    await db.remove_premium(user_id)
    await message.reply_text(f"**Removed** `{user_id}`")


@app.on_message(filters.command("chk_premium") & filters.user(config.SUDO_USERS))
async def chk_premium(_, message):
    parts = message.text.split()
    if len(parts) < 2:
        return await message.reply_text("**Usage:** `/chk_premium user_id`")
    try:
        user_id = int(parts[1])
    except ValueError:
        return await message.reply_text("**user_id must be numeric.**")
    doc = await db.get_premium(user_id)
    if not doc or not doc.get("expire_date"):
        return await message.reply_text("**No plan.**")
    expiry = aware(doc["expire_date"])
    state = "active" if expiry > datetime.datetime.now(datetime.timezone.utc) else "expired"
    await message.reply_text(f"`{user_id}` - **{state}** until `{stamp(expiry)}`")
'''

FILES["modules/admin.py"] = r'''import asyncio
import os
import subprocess
import sys
import time
import traceback
from io import StringIO

from pyrogram import filters

import config
from bot import app
from core import db


async def execute(code: str, client, message):
    scope = {"client": client, "message": message}
    source = "async def __run():\n" + "".join(f"    {line}\n" for line in code.splitlines() or [""])
    exec(source, scope)
    return await scope["__run"]()


@app.on_message(filters.command(["eval", "x"]) & filters.user(config.SUDO_USERS))
async def eval_cmd(client, message):
    if len(message.command) < 2:
        return await message.reply_text("**Nothing to run.**")
    code = message.text.split(maxsplit=1)[1]

    out, err = StringIO(), StringIO()
    old_out, old_err = sys.stdout, sys.stderr
    sys.stdout, sys.stderr = out, err
    started = time.time()
    failure = None
    try:
        await execute(code, client, message)
    except Exception:
        failure = traceback.format_exc()
    finally:
        sys.stdout, sys.stderr = old_out, old_err

    body = failure or err.getvalue() or out.getvalue() or "success"
    elapsed = round(time.time() - started, 3)
    text = f"**Result** `{elapsed}s`\n<pre>{body[:3500]}</pre>"

    if len(text) > 4000:
        path = os.path.join(os.getcwd(), "eval_output.txt")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(body)
        await message.reply_document(path, caption=f"**Result** `{elapsed}s`")
        os.remove(path)
    else:
        await message.reply_text(text)


@app.on_message(filters.command("sh") & filters.user(config.SUDO_USERS))
async def sh_cmd(_, message):
    if len(message.command) < 2:
        return await message.reply_text("**Usage:** `/sh git pull`")
    command = message.text.split(maxsplit=1)[1]
    try:
        result = subprocess.run(command, shell=True, capture_output=True, text=True, timeout=300)
    except subprocess.TimeoutExpired:
        return await message.reply_text("**Timed out after 300s.**")
    body = (result.stdout + result.stderr).strip() or "no output"
    if len(body) > 4000:
        path = os.path.join(os.getcwd(), "shell_output.txt")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(body)
        await message.reply_document(path)
        os.remove(path)
    else:
        await message.reply_text(f"**Output**\n<pre>{body}</pre>")


@app.on_message(filters.command("stats") & filters.user(config.SUDO_USERS))
async def stats(_, message):
    await message.reply_text(f"**Users:** `{await db.count_users()}`\n**Premium:** `{await db.count_premium()}`")


@app.on_message(filters.command("status") & filters.user(config.SUDO_USERS))
async def status(_, message):
    from bot import STATE
    from core import cache

    await message.reply_text(
        f"**Uptime:** `{int(time.time() - STATE['started_at'])}s`\n"
        f"**DB:** `{STATE['db']}`\n"
        f"**Modules:** `{STATE['modules']}`\n"
        f"**Upload cap:** `{config.MAX_UPLOAD_MB} MB`\n"
        f"**Cache purged:** `{cache.purge()}`"
    )


@app.on_message(filters.command("checkhosts") & filters.user(config.SUDO_USERS))
async def checkhosts(_, message):
    from core import health
    from core.apps import APPS

    note = await message.reply_text(f"**Probing {len(APPS)} hosts...**")
    results = await health.check_many([host for _n, host, _e in APPS.values()], force=True)
    dead = [r["host"] for r in results if not r["ok"]]
    if not dead:
        return await note.edit_text(f"**All {len(results)} hosts reachable.**")
    await note.edit_text("**Down:**\n" + "\n".join(f"`{h}`" for h in dead[:60]))


@app.on_message(filters.command("freecheck") & filters.user(config.SUDO_USERS))
async def freecheck(_, message):
    parts = message.text.split()
    if len(parts) < 3:
        return await message.reply_text("**Usage:** `/freecheck <host> <course_id>`")
    from core import health

    host, course = parts[1], parts[2]
    result = await asyncio.to_thread(health.free_probe, host, course)
    verdict = result["verdict"]
    if verdict == "open":
        return await message.reply_text(f"**OPEN** - `{host}` bina login content de raha hai ({result['detail']}).")
    if verdict == "gated":
        return await message.reply_text(f"**GATED** - `{host}` token maangta hai ({result['detail']}). `/settoken` karo.")
    await message.reply_text(f"**{verdict.upper()}** - `{host}` ({result['detail']})")


@app.on_message(filters.command("settoken") & filters.user(config.SUDO_USERS))
async def settoken(_, message):
    parts = message.text.split()
    if len(parts) < 4:
        return await message.reply_text("**Usage:** `/settoken <host> <user_id> <token>`")
    from core import hosts

    host = parts[1].strip().rstrip("/")
    await hosts.set_token(host, parts[2], parts[3], " ".join(parts[4:]))
    await message.reply_text(f"**Token saved for** `{host}`")


@app.on_message(filters.command("deltoken") & filters.user(config.SUDO_USERS))
async def deltoken(_, message):
    parts = message.text.split()
    if len(parts) < 2:
        return await message.reply_text("**Usage:** `/deltoken <host>`")
    from core import hosts

    removed = await hosts.delete(parts[1].strip().rstrip("/"))
    await message.reply_text("**Removed.**" if removed else "**No token stored for that host.**")


@app.on_message(filters.command("hosttokens") & filters.user(config.SUDO_USERS))
async def hosttokens(_, message):
    from core import hosts

    docs = await hosts.all_hosts()
    if not docs:
        return await message.reply_text("**No stored tokens.**")
    await message.reply_text("\n".join(f"`{d['_id']}` - user `{d['user_id']}`" for d in docs[:60]))


@app.on_message(filters.command("broadcast") & filters.user(config.SUDO_USERS))
async def broadcast(client, message):
    source = message.reply_to_message or message
    sent = failed = 0
    note = await message.reply_text("**Broadcasting...**")
    for user_id in await db.all_users():
        try:
            await source.copy(user_id)
            sent += 1
        except Exception:
            failed += 1
    await note.edit_text(f"**Sent:** `{sent}`\n**Failed:** `{failed}`")
'''

FILES["modules/errors.py"] = r'''import logging

from bot import app

LOGGER = logging.getLogger("errors")


@app.on_callback_query(group=10)
async def unknown_callback(_, query):
    if not query.data:
        return
    LOGGER.info("unhandled callback: %s", query.data)
    await query.answer()
'''

FILES["tools/check_hosts.py"] = r'''#!/usr/bin/env python3
"""Probe every registered host. Exit code 1 if any host is down."""

import argparse
import concurrent.futures
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.apps import APPS  # noqa: E402
from core.health import probe, resolves  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", help="comma separated keys")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--workers", type=int, default=16)
    args = parser.parse_args()

    keys = [k.strip() for k in args.only.split(",")] if args.only else list(APPS)
    rows = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(probe, APPS[k][1]): k for k in keys if k in APPS}
        for future in concurrent.futures.as_completed(futures):
            key = futures[future]
            result = future.result()
            result["key"] = key
            result["name"] = APPS[key][0]
            result["dns"] = resolves(APPS[key][1])
            rows.append(result)

    rows.sort(key=lambda r: (r["ok"], r["key"]))
    dead = [r for r in rows if not r["ok"]]

    if args.json:
        print(json.dumps(rows, indent=2))
    else:
        for row in rows:
            mark = "OK  " if row["ok"] else "FAIL"
            print(f"{mark} {str(row['code']):<22} {row['ms']:>6}ms  dns={row['dns']!s:<5} {row['key']:<16} {row['name']}")
        print(f"\n{len(rows) - len(dead)}/{len(rows)} reachable")

    return 1 if dead else 0


if __name__ == "__main__":
    raise SystemExit(main())
'''

FILES["tools/verify_api.py"] = r'''#!/usr/bin/env python3
"""Classify hosts as appx / not-appx / dead, then optionally prune the registry."""

import argparse
import concurrent.futures
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import requests  # noqa: E402
from core.apps import APPS  # noqa: E402
from core.health import probe, resolves  # noqa: E402

LOGIN = {
    "Auth-Key": "appxapi",
    "User-Id": "-2",
    "Authorization": "",
    "User_app_category": "",
    "Language": "en",
    "Content-Type": "application/x-www-form-urlencoded",
    "Accept-Encoding": "gzip, deflate",
    "User-Agent": "okhttp/4.9.1",
}

USABLE = {"appx"}


def url_for(host: str) -> str:
    return (host if host.startswith(("http://", "https://")) else "https://" + host).rstrip("/")


def classify(host: str) -> dict:
    verdict, detail = "dead", ""
    if not resolves(host):
        return {"host": host, "verdict": "no-dns", "detail": ""}

    result = probe(host)
    if not result["ok"]:
        return {"host": host, "verdict": "dead", "detail": str(result["code"])}

    try:
        response = requests.post(
            f"{url_for(host)}/post/userLogin",
            data={"email": "probe@example.com", "password": "probe1234"},
            headers=LOGIN,
            timeout=15,
        )
        kind = response.headers.get("content-type", "")
        if "json" not in kind:
            verdict, detail = "not-appx", kind.split(";")[0]
        else:
            body = response.json()
            keys = set(body) if isinstance(body, dict) else set()
            if keys & {"data", "status", "message"}:
                verdict = "appx"
            else:
                verdict, detail = "not-appx", "json without known keys"
    except json.JSONDecodeError:
        verdict, detail = "not-appx", "bad json"
    except Exception as error:
        verdict, detail = "not-appx", type(error).__name__

    return {"host": host, "verdict": verdict, "detail": detail}


def prune(bad_keys: set) -> int:
    target = ROOT / "core" / "apps.py"
    lines = target.read_text(encoding="utf-8").splitlines()
    kept = []
    removed = 0
    for line in lines:
        stripped = line.strip()
        if stripped.startswith('"') and ":" in stripped:
            key = stripped.split('"')[1]
            if key in bad_keys:
                removed += 1
                continue
        kept.append(line)
    target.write_text("\n".join(kept) + "\n", encoding="utf-8")
    return removed


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", help="comma separated keys")
    parser.add_argument("--prune", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    keys = [k.strip() for k in args.only.split(",")] if args.only else list(APPS)
    rows = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        futures = {pool.submit(classify, APPS[k][1]): k for k in keys if k in APPS}
        for future in concurrent.futures.as_completed(futures):
            key = futures[future]
            row = future.result()
            row["key"] = key
            row["name"] = APPS[key][0]
            rows.append(row)

    rows.sort(key=lambda r: (r["verdict"] != "appx", r["key"]))
    bad = {r["key"] for r in rows if r["verdict"] not in USABLE}

    if args.json:
        print(json.dumps(rows, indent=2))
    else:
        for row in rows:
            mark = "PASS" if row["verdict"] == "appx" else "DROP"
            print(f"{mark} {row['verdict']:<9} {row['key']:<16} {row['name']:<26} {row['detail']}")
        print(f"\n{len(rows) - len(bad)}/{len(rows)} usable")

    if args.prune and bad:
        print(f"pruned {prune(bad)} entries from core/apps.py")

    return 0 if not bad else 1


if __name__ == "__main__":
    raise SystemExit(main())
'''

FILES["tools/free_probe.py"] = r'''#!/usr/bin/env python3
"""List hosts that serve content without auth. Usage: python tools/free_probe.py --course 1234"""

import argparse
import concurrent.futures
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.apps import APPS  # noqa: E402
from core.health import free_probe  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--course", required=True)
    parser.add_argument("--only")
    args = parser.parse_args()

    keys = [k.strip() for k in args.only.split(",")] if args.only else list(APPS)
    rows = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        futures = {pool.submit(free_probe, APPS[k][1], args.course): k for k in keys if k in APPS}
        for future in concurrent.futures.as_completed(futures):
            key = futures[future]
            row = future.result()
            row["key"] = key
            rows.append(row)

    rows.sort(key=lambda r: (r["verdict"] != "open", r["key"]))
    for row in rows:
        print(f"{row['verdict']:<9} {row['key']:<16} {row['host']:<42} {row['detail']}")
    print(f"\nopen: {sum(1 for r in rows if r['verdict'] == 'open')}/{len(rows)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''

FILES["requirements.txt"] = r'''pyrofork>=2.3.50
tgcrypto>=1.2.5
cryptg>=0.4.0
aiohttp>=3.9.5
aiofiles>=23.2.1
requests>=2.32.3
cloudscraper>=1.2.71
pycryptodome>=3.20.0
beautifulsoup4>=4.12.3
motor>=3.4.0
dnspython>=2.6.1
python-dotenv>=1.0.1
Flask>=3.0.3
pytz>=2024.1
'''

FILES["Dockerfile"] = r'''FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends git ffmpeg aria2 ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --upgrade pip && pip install -r requirements.txt

COPY . .

EXPOSE 8080
CMD ["python", "bot.py"]
'''

FILES["render.yaml"] = r'''services:
  - type: web
    name: txt-extractor
    runtime: python
    plan: free
    region: singapore
    buildCommand: pip install --upgrade pip && pip install -r requirements.txt
    startCommand: python bot.py
    healthCheckPath: /healthz
    autoDeploy: true
    envVars:
      - key: PYTHON_VERSION
        value: 3.11.9
      - key: API_ID
        sync: false
      - key: API_HASH
        sync: false
      - key: BOT_TOKEN
        sync: false
      - key: SESSION_STRING
        sync: false
      - key: OWNER_ID
        sync: false
      - key: SUDO_USERS
        sync: false
      - key: MONGO_URL
        sync: false
      - key: MONGO_DB
        value: txt_extractor
      - key: CHANNEL_ID
        sync: false
      - key: LOG_CHANNEL
        sync: false
      - key: PREMIUM_LOGS
        sync: false
      - key: PREMIUM_MODE
        value: "0"
      - key: GUEST_MODE
        value: "1"
      - key: AUTO_TOKEN
        value: "1"
      - key: FREE_FOR_ALL
        value: "0"
      - key: MEDIA_MODE
        value: "1"
      - key: MEDIA_LIMIT
        value: "10"
      - key: PDF_LIMIT
        value: "0"
      - key: MAX_UPLOAD_MB
        value: "50"
      - key: MEDIA_MAX_MB
        value: "50"
      - key: WORKERS
        value: "60"
      - key: EXTRACT_TIMEOUT
        value: "900"
      - key: RATE_LIMIT
        value: "15"
      - key: CACHE_TTL
        value: "30"
      - key: PREVIEW_COUNT
        value: "8"
'''

FILES["Procfile"] = "web: python bot.py\n"

FILES["start.sh"] = r'''#!/usr/bin/env bash
set -euo pipefail
pip install --upgrade pip
pip install -r requirements.txt
exec python bot.py
'''

FILES["runtime.txt"] = "python-3.11.9\n"

FILES["app.json"] = r'''{
  "name": "TXT Extractor",
  "description": "Telegram bot that extracts course links from Appx, ClassPlus, Khan GS, PW and more, then sends videos as mp4 and PDFs as documents.",
  "repository": "https://github.com/Popeye68/TXT-EXTRACTOR",
  "buildpacks": [{ "url": "heroku/python" }],
  "env": {
    "API_ID": { "required": true },
    "API_HASH": { "required": true },
    "BOT_TOKEN": { "required": true },
    "OWNER_ID": { "required": true },
    "SUDO_USERS": { "required": false },
    "SESSION_STRING": { "required": false },
    "MONGO_URL": { "required": true },
    "MONGO_DB": { "required": false, "value": "txt_extractor" },
    "CHANNEL_ID": { "required": false },
    "LOG_CHANNEL": { "required": false },
    "PREMIUM_MODE": { "required": false, "value": "0" },
    "GUEST_MODE": { "required": false, "value": "1" }
  }
}
'''

FILES[".env.example"] = r'''API_ID=123456
API_HASH=your_api_hash
BOT_TOKEN=123456:your_bot_token

# optional, 50 MB -> 2048 MB upload cap
SESSION_STRING=

OWNER_ID=123456789
SUDO_USERS=123456789

MONGO_URL=mongodb+srv://user:pass@cluster0.xxxxx.mongodb.net/?retryWrites=true&w=majority
MONGO_DB=txt_extractor

CHANNEL_ID=-1001234567890
LOG_CHANNEL=-1001234567890
PREMIUM_LOGS=-1001234567890

PREMIUM_MODE=0
GUEST_MODE=1
AUTO_TOKEN=1
FREE_FOR_ALL=0

MEDIA_MODE=1
MEDIA_TIMEOUT=1800
MEDIA_LIMIT=10
PDF_LIMIT=0

WORKERS=60
PORT=8080
ASK_TIMEOUT=300
EXTRACT_TIMEOUT=900
RATE_LIMIT=15
CACHE_TTL=30
PREVIEW_COUNT=8

# 50 without session, 2048 with session
MAX_UPLOAD_MB=50
MEDIA_MAX_MB=50
'''

FILES[".gitignore"] = r'''__pycache__/
*.pyc
.env
*.session
*.session-journal
log.txt
downloads/
venv/
.venv/
eval_output.txt
shell_output.txt
TXT-EXTRACTOR.zip
'''

FILES[".github/workflows/ci.yml"] = r'''name: check

on:
  push:
  schedule:
    - cron: "0 4 * * *"
  workflow_dispatch:

jobs:
  compile:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.11"
      - run: python -m compileall -q bot.py config.py helpers.py core modules tools

  hosts:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.11"
      - run: pip install requests
      - run: python tools/check_hosts.py
        continue-on-error: true
'''

FILES["README.md"] = r'''# TXT Extractor

Telegram bot that logs into online course apps, returns every link of a batch as a `.txt`, then sends videos as playable mp4 and PDFs as documents.

55+ Appx hosts, ClassPlus, Khan GS, Physics Wallah, Careerwill, Exampur.

## Features

- Appx engine v2 (folder) and v3 (live course), two-way automatic fallback
- Custom mode `/appx <host>`
- ClassPlus org code + OTP or token, PW mobile + OTP or token, Khan GS, Careerwill, Exampur
- Auto token capture: kisi user ke login se host admin ke liye khul jaata hai
- Video pipeline: HLS/mp4 -> mp4 via ffmpeg, `supports_streaming`, Telegram me playable
- PDF pipeline: direct download as document
- Per-extraction options: batch name, quality 360/480/720/1080, thumbnail, footer
- De-duplicated output, sanitised filenames, auto cleanup
- Premium on MongoDB, force-sub, admin audit logs
- Cache, hard timeouts, per-chat locks, rate limiting
- Health endpoint with DB watchdog
- Verification tooling: `check_hosts`, `verify_api`, `free_probe`

## Layout
## Environment variables

| Key | Required | Default | Notes |
|---|---|---|---|
| API_ID | yes | - | my.telegram.org |
| API_HASH | yes | - | my.telegram.org |
| BOT_TOKEN | yes | - | @BotFather |
| SESSION_STRING | no | - | 2 GB uploads |
| OWNER_ID | recommended | 0 | auto sudo |
| SUDO_USERS | no | - | space separated |
| MONGO_URL | yes | - | Atlas SRV |
| MONGO_DB | no | txt_extractor | database |
| CHANNEL_ID | no | 0 | force-sub |
| LOG_CHANNEL | no | same | extraction log |
| PREMIUM_LOGS | no | same | premium audit |
| PREMIUM_MODE | no | 0 | 1 = paid only |
| GUEST_MODE | no | 1 | admin bina login |
| AUTO_TOKEN | no | 1 | login token auto save |
| FREE_FOR_ALL | no | 0 | 1 = token sabke liye |
| MEDIA_MODE | no | 1 | video/pdf pipeline |
| MEDIA_TIMEOUT | no | 1800 | per media cap |
| MEDIA_LIMIT | no | 10 | videos, 0 = all |
| PDF_LIMIT | no | 0 | pdfs, 0 = all |
| MAX_UPLOAD_MB | no | 50 | 2048 with session |
| MEDIA_MAX_MB | no | 50 | per file cap |
| WORKERS | no | 60 | pyrogram workers |
| PORT | no | 8080 | host injects |
| ASK_TIMEOUT | no | 300 | input wait |
| EXTRACT_TIMEOUT | no | 900 | extraction cap |
| RATE_LIMIT | no | 15 | /start cooldown |
| CACHE_TTL | no | 30 | cache minutes |
| PREVIEW_COUNT | no | 8 | preview links |

## Deploy on Render

1. Fork the repo.
2. MongoDB Atlas free M0, db user, Network Access `0.0.0.0/0`, copy SRV.
3. Render -> New -> Blueprint -> pick fork. `render.yaml` auto-detected.
4. Fill every `sync: false` variable.
5. Deploy, `/healthz` green.
6. UptimeRobot HTTP monitor on `https://<service>.onrender.com/healthz`, 5 min. 503 = MongoDB down.

Free plan: 512 MB RAM, ephemeral disk, `MEDIA_LIMIT=10` rakho.

## Docker

```bash
git clone https://github.com/<you>/TXT-EXTRACTOR && cd TXT-EXTRACTOR
cp .env.example .env && nano .env
docker build -t txt-extractor .
docker run -d --restart unless-stopped --env-file .env -p 8080:8080 txt-extractor
```

## VPS

```bash
sudo apt update && sudo apt install -y git python3-pip ffmpeg aria2
git clone https://github.com/<you>/TXT-EXTRACTOR && cd TXT-EXTRACTOR
pip3 install -r requirements.txt
cp .env.example .env && nano .env
python3 bot.py
```

### systemd

```ini
[Unit]
Description=TXT Extractor
After=network.target

[Service]
WorkingDirectory=/root/TXT-EXTRACTOR
EnvironmentFile=/root/TXT-EXTRACTOR/.env
ExecStart=/usr/bin/python3 bot.py
Restart=always

[Install]
WantedBy=multi-user.target
```

## Heroku

```bash
heroku create
heroku stack:set container
heroku config:set API_ID=... API_HASH=... BOT_TOKEN=... OWNER_ID=... MONGO_URL=...
git push heroku main
heroku ps:scale web=1
```

## Koyeb / Railway

Repo connect, env vars, start `python bot.py`, health `/healthz`.

## Commands

**User:** `/start`, `/appx <host>`, `/howto`, `/plans`, `/myplan`, `/video <link>`, `/help`

**Admin:** `/add_premium`, `/remove_premium`, `/chk_premium`, `/broadcast`, `/stats`, `/status`, `/eval`, `/sh`, `/checkhosts`, `/freecheck`, `/settoken`, `/deltoken`, `/hosttokens`

## Flow

1. Platform choose.
2. Login (ya saved token / admin guest).
3. Course ID.
4. `.txt` link extraction.
5. Batch name -> quality -> thumbnail -> footer.
6. Videos mp4 me, PDFs document me, chapter order.
7. Upload limits.

| Setup | Cap |
|---|---:|
| sirf bot token | 50 MB |
| SESSION_STRING | 2048 MB |

## Session

```bash
pip install pyrofork
python - <<'PY'
from pyrogram import Client
api_id = int(input("api_id: "))
api_hash = input("api_hash: ")
with Client("gen", api_id=api_id, api_hash=api_hash, in_memory=True) as c:
    c.send_message("me", "ok")
    print(c.export_session_string())
PY
```

Alt account behtar hai.

## Verification gate

```bash
python tools/verify_api.py --only <key>  # PASS
python tools/verify_api.py               # usable == total
```

`--prune` se failing keys hatao. Asli account se `/appx <host>` -> 5+ links.

## Free check

`python tools/free_probe.py --course 1234` ya `/freecheck <host> <course_id>`. `open = guest`, `gated = token`.

## Adding a platform

`core/apps.py` me ek line:

```python
"mycoaching": ("My Coaching", "mycoachingapi.classx.co.in", 3),
```

## Troubleshooting

| Symptom | Wajah |
|---|---|
| ConfigError: `MONGO_URL` | variable missing |
| host is not reachable | host down |
| No courses found | galat creds |
| No links found | batch khali ya API badla |
| Video Fail | link expire / 403 |
| Video Skip | `MEDIA_MAX_MB` se bada |

## Notes

- Files `downloads/` me, send hote hi delete.
- Session in-memory, restart par re-auth.
- Cache hit par videos nahi jaate.
- `verified` sirf confirmed host par.
'''


def write_files() -> None:
    if ROOT.exists():
        shutil.rmtree(ROOT)
    for name, body in FILES.items():
        target = ROOT / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(body, encoding="utf-8")
    (ROOT / "start.sh").chmod(0o755)
    print(f"wrote {len(FILES)} files")


def validate() -> None:
    failures = []
    for name in FILES:
        if not name.endswith(".py"):
            continue
        try:
            py_compile.compile(str(ROOT / name), doraise=True)
        except py_compile.PyCompileError as error:
            failures.append(f"{name}: {error}")
    if failures:
        print("\n".join(failures))
        sys.exit(1)
    print("all python files compile")


def git(args) -> None:
    subprocess.run(["git", *args], cwd=ROOT, check=False)


def zip_repo() -> Path:
    target = Path("TXT-EXTRACTOR.zip")
    if target.exists():
        target.unlink()
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(ROOT.rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts:
                archive.write(path, path.relative_to(ROOT.parent))
    return target


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--zip", action="store_true", help="zip instead of git")
    parser.add_argument("--push", metavar="URL", help="git remote url, then push")
    args = parser.parse_args()
    write_files()
    validate()

    if args.zip:
        print(f"created {zip_repo()}")
        return 0

    git(["init", "-q"])
    git(["add", "."])
    git(["commit", "-q", "-m", "initial commit"])

    if args.push:
        git(["branch", "-M", "main"])
        git(["remote", "add", "origin", args.push])
        git(["push", "-u", "origin", "main"])
        print("pushed")
    else:
        print("git repo ready in TXT-EXTRACTOR/")
        print("next:")
        print("  cd TXT-EXTRACTOR")
        print("  git branch -M main")
        print("  git remote add origin https://github.com/<you>/TXT-EXTRACTOR.git")
        print("  git push -u origin main")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
