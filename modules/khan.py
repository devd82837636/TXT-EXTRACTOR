import asyncio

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
