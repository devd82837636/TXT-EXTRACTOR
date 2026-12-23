import logging
import time

from pyrogram import filters

import config
import helpers
from clients import app
from core import access, db, keyboards, texts
from core.apps import APPS

from modules import appx, careerwill, classplus, exampur, khan, media_cmd, pw

LOGGER = logging.getLogger("start")
_last: dict = {}


@app.on_message(filters.command("ping"))
async def ping(_, message):
    """DB, force-sub, texts, keyboard - kuch nahi. Sirf registration test."""
    await message.reply_text("pong")


@app.on_message(filters.command("start"))
async def start(client, message):
    try:
        if not message.from_user:
            return
        if not await access.force_sub(client, message):
            return

        now = time.time()
        last = _last.get(message.from_user.id, 0)
        if now - last < config.RATE_LIMIT:
            return await message.reply_text(f"**Slow down, retry in {int(config.RATE_LIMIT - (now - last))}s.**")
        _last[message.from_user.id] = now

        await message.reply_text(
            texts.START.format(mention=message.from_user.mention),
            reply_markup=keyboards.home(),
            disable_web_page_preview=True,
        )

        try:
            await db.save_user(message.from_user.id, message.from_user.first_name or "")
        except Exception:
            LOGGER.exception("save_user fail")
    except Exception as error:
        LOGGER.exception("start fail")
        try:
            await message.reply_text(f"**Error:** `{type(error).__name__}: {str(error)[:200]}`")
        except Exception:
            pass


@app.on_message(filters.command("help"))
async def help_cmd(_, message):
    await message.reply_text(texts.HELP)


@app.on_message(filters.command("howto"))
async def howto(_, message):
    await message.reply_text(texts.HOWTO, disable_web_page_preview=True)


@app.on_message(filters.command("cancel"))
async def cancel(_, message):
    await message.reply_text("**Flow band.** Dobara shuru karne ke liye /start.")


@app.on_message(filters.command("appx"))
async def appx_cmd(client, message):
    if not message.from_user:
        return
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
        return await helpers.safe_edit(
            query.message,
            texts.START.format(mention=query.from_user.mention),
            keyboards.home(),
        )

    if data == "modes_":
        await query.answer()
        return await helpers.safe_edit(query.message, texts.MODES, keyboards.modes())

    if data == "custom_":
        await query.answer()
        return await helpers.safe_edit(query.message, texts.CUSTOM, keyboards.back("modes_"))

    if data.startswith("manual_"):
        page = int(data.split("_")[1] or 0)
        await query.answer()
        return await helpers.safe_edit(
            query.message,
            texts.MANUAL.format(page=page + 1, total=len(keyboards.PAGES)),
            keyboards.manual(page),
        )

    if data == "plans_":
        await query.answer()
        return await helpers.safe_edit(query.message, texts.PLANS, keyboards.back())

    if data == "help_":
        await query.answer()
        return await helpers.safe_edit(query.message, texts.HELP, keyboards.back())

    if data == "howto_":
        await query.answer()
        return await helpers.safe_edit(query.message, texts.HOWTO, keyboards.back())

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
