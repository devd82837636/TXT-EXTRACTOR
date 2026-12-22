import asyncio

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
