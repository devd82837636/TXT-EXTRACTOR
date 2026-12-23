import asyncio
import shutil

from pyrogram import filters

import config
import helpers
from clients import app
from core import access, media, texts


@app.on_message(filters.command("video"))
async def video_cmd(client, message):
    if not message.from_user:
        return
    if not await access.is_premium(message.from_user.id):
        return await message.reply_text(texts.PREMIUM_ONLY)

    parts = message.text.split(maxsplit=1)
    if len(parts) < 2:
        return await message.reply_text(texts.VIDEO_USAGE)

    if not shutil.which("ffmpeg"):
        return await message.reply_text(texts.VIDEO_NO_FFMPEG)

    url = helpers.playable(parts[1].strip())
    status = await message.reply_text(texts.VIDEO_WORKING)
    target = helpers.out_path(f"video_{message.id}", ".mp4", message.chat.id)

    try:
        await asyncio.to_thread(media.to_mp4, url, target, config.MEDIA_TIMEOUT)
    except media.MediaError as error:
        return await helpers.safe_edit(status, texts.VIDEO_FAILED.format(error=str(error)[:200]))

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
