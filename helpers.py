"""Shared helpers: HTTP sessions, filenames, link writer, ask prompts."""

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


def sudo_filter():
    """SUDO_USERS khali ho to filters.user([]) kisi se match nahi karta - usse bachao."""
    if not config.SUDO_USERS:
        return filters.all
    return filters.user(config.SUDO_USERS)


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


def out_path(value, suffix: str = ".txt", chat_id: int | None = None) -> Path:
    """chat_id do to naam per-chat unique ho jaata hai (parallel chats clash na karein)."""
    stem = safe_name(value)
    if chat_id is not None:
        stem = f"{stem}_{chat_id}"
    return WORK_DIR / f"{stem}{suffix}"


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


def _command_of(message) -> str:
    value = (message.text or "").strip()
    if not value.startswith("/"):
        return ""
    return value.split()[0].lstrip("/").split("@")[0].lower()


async def ask(client, chat_id: int, text: str, timeout: int | None = None, **kwargs):
    """Text ka intezaar. Command message ko neeche propagate hone deta hai, baaki consume karta hai."""
    limit = timeout or config.ASK_TIMEOUT
    future = asyncio.get_running_loop().create_future()

    async def _handler(_, message):
        command = _command_of(message)
        if command:
            if command in ("cancel", "start") and not future.done():
                future.set_result(None)
            return
        message.stop_propagation()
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
        command = _command_of(message)
        if command:
            if command in ("cancel", "start") and not future.done():
                future.set_result(None)
            return
        message.stop_propagation()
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
        query.stop_propagation()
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


async def safe_edit(message, text: str, markup=None):
    """Purane message par edit fail ho sakta hai - flow na toote."""
    try:
        await message.edit_text(text, reply_markup=markup, disable_web_page_preview=True)
        return True
    except Exception:
        return False


async def send_log(client, text: str):
    if not config.LOG_CHANNEL:
        return
    try:
        await client.send_message(config.LOG_CHANNEL, text[:4000])
    except Exception:
        pass


async def _send(chat_id: int, path: Path, caption: str) -> bool:
    import clients

    for client in (clients.UPLOADER, clients.app):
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
    except Exception:
        return False
    finally:
        path.unlink(missing_ok=True)


def human_size(num: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if num < 1024 or unit == "GB":
            return f"{num:.1f} {unit}"
        num /= 1024
    return f"{num:.1f} GB"
