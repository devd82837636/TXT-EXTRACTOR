"""Host reachability and free/gated probing, cached so the bot does not hammer APIs."""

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


async def check_many(hosts, force: bool = False) -> list:
    return list(await asyncio.gather(*(check(h, force) for h in hosts)))
