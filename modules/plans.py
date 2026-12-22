import datetime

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
