"""Single entrypoint. Boots the Telegram clients and the health web server."""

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
