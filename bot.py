"""Single entrypoint. Boots the Telegram clients and the health web server."""

import asyncio
import importlib
import logging
import sys
import threading
import time
from logging.handlers import RotatingFileHandler

# `python bot.py` chala rahe hain to ye module `__main__` hai, `bot` nahi.
# modules `from bot import app` karte hain - alias ke bina bot.py dobara execute hota hai
# aur handlers ek duplicate client par chale jaate hain jo kabhi start hi nahi hota.
sys.modules.setdefault("bot", sys.modules["__main__"])

from flask import Flask, jsonify  # noqa: E402
from pyrogram import idle  # noqa: E402
from pyrogram.types import BotCommand, BotCommandScopeChat  # noqa: E402

import config  # noqa: E402
from clients import STATE, UPLOADER, app, user_client  # noqa: E402
from core import db  # noqa: E402
from modules import ALL_MODULES  # noqa: E402

LOGGER = logging.getLogger("bot")
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
    datefmt="%d-%b-%y %H:%M:%S",
    handlers=[RotatingFileHandler("log.txt", maxBytes=2_000_000, backupCount=3), logging.StreamHandler()],
)

USER_COMMANDS = [
    BotCommand("start", "Home"),
    BotCommand("ping", "Ping"),
    BotCommand("appx", "Custom host"),
    BotCommand("video", "Link se mp4"),
    BotCommand("plans", "Plans"),
    BotCommand("myplan", "Mera plan"),
    BotCommand("howto", "Guide"),
    BotCommand("help", "Help"),
    BotCommand("cancel", "Chalu flow band"),
]

ADMIN_COMMANDS = [
    BotCommand("add_premium", "Premium do"),
    BotCommand("remove_premium", "Premium hatao"),
    BotCommand("chk_premium", "Premium check"),
    BotCommand("broadcast", "Broadcast"),
    BotCommand("stats", "Stats"),
    BotCommand("status", "Status"),
    BotCommand("checkhosts", "Hosts probe"),
    BotCommand("freecheck", "Free probe"),
    BotCommand("settoken", "Token save"),
    BotCommand("deltoken", "Token delete"),
    BotCommand("hosttokens", "Token list"),
    BotCommand("eval", "Eval"),
    BotCommand("sh", "Shell"),
]

web = Flask("txt-extractor")


@web.get("/")
def index():
    return jsonify(status="ok", bot=config.BOT_NAME)


@web.get("/healthz")
def healthz():
    """Hamesha 200 - warna Mongo ka hiccup Render restart loop bana deta hai. Detail body me."""
    if not STATE["ready"]:
        return jsonify(status="starting", db=STATE["db"], connected=False), 200
    healthy = STATE["db"] == "up" and app.is_connected
    return jsonify(
        status="ok" if healthy else "degraded",
        db=STATE["db"],
        connected=app.is_connected,
        uptime=int(time.time() - STATE["started_at"]),
    ), 200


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


async def _set_commands():
    try:
        await app.set_bot_commands(USER_COMMANDS)
    except Exception:
        LOGGER.exception("command menu set nahi hua")

    if not config.SUDO_USERS:
        LOGGER.warning("OWNER_ID/SUDO_USERS khali hai - /eval aur /sh band rahenge")
        return

    for user_id in config.SUDO_USERS:
        try:
            await app.set_bot_commands(ADMIN_COMMANDS, scope=BotCommandScopeChat(chat_id=user_id))
        except Exception:
            LOGGER.warning("admin scope fail: %s", user_id)


async def main():
    for module in ALL_MODULES:
        importlib.import_module(f"modules.{module}")
    STATE["modules"] = len(ALL_MODULES)
    LOGGER.info("loaded %d modules", len(ALL_MODULES))
    LOGGER.info("handlers registered: %d", sum(len(h) for h in app.dispatcher.groups.values()))

    asyncio.create_task(_db_watch())

    if user_client is not None:
        await user_client.start()
        LOGGER.info("session active, upload cap %d MB", config.MAX_UPLOAD_MB)
    else:
        LOGGER.info("no session string, upload cap %d MB", config.MAX_UPLOAD_MB)

    await app.start()
    me = await app.get_me()
    LOGGER.info("running as @%s", me.username)

    await _set_commands()
    STATE["ready"] = True

    await idle()


async def _run():
    try:
        await main()
    except Exception:
        LOGGER.exception("fatal")
        raise
    finally:
        STATE["ready"] = False
        try:
            await app.stop()
        except Exception:
            pass
        if user_client is not None:
            try:
                await user_client.stop()
            except Exception:
                pass
        LOGGER.info("stopped")


if __name__ == "__main__":
    threading.Thread(target=_serve, daemon=True).start()
    try:
        asyncio.run(_run())
    except (KeyboardInterrupt, SystemExit):
        pass
