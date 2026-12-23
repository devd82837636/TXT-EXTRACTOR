import datetime

from pyrogram import filters
from pyrogram.enums import ChatMemberStatus
from pyrogram.errors import UserNotParticipant
from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup

import config
from core import db, texts


def sudo_filter():
    """SUDO_USERS khali hone par filters.user([]) kisi se match nahi karta."""
    if not config.SUDO_USERS:
        return filters.all
    return filters.user(config.SUDO_USERS)


def danger_filter():
    """eval/sh ke liye - SUDO_USERS khali ho to sabke liye band rahe."""
    if not config.SUDO_USERS:
        return filters.create(lambda _, __, m: False)
    return filters.user(config.SUDO_USERS)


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
