import asyncio

import helpers
from bot import app
from core import access, texts

BASE = "https://elearn.crwilladmin.com/api/v5"
BCOV = "BCpkADawqM1474MvKwYlMRZNBPoqkJY-UWm7zE1U769d5r5kqTjG0v8L-THXuVZtdIQJpfMPB37L_VJQxTKeNeLO2Eac_yMywEgyV9GjFDQ2LTiT4FEiHhKAUvdbx9ku6fGnQKSMB8J5uIDd"

HEADERS = {
    "accept": "application/json",
    "content-type": "application/x-www-form-urlencoded",
    "origin": "https://web.careerwill.com",
    "referer": "https://web.careerwill.com/",
    "user-agent": "okhttp/5.2",
}


def auth(sess, raw: str) -> str:
    if "*" not in raw:
        return raw.strip()
    ident, password = raw.split("*", 1)
    payload = sess.post(
        f"{BASE}/login-other",
        headers=HEADERS,
        data={"email": ident.strip(), "password": password.strip()},
        timeout=30,
    ).json()
    token = (payload.get("data") or {}).get("token")
    if not token:
        raise RuntimeError(payload.get("message") or "login rejected")
    return token


def batches(sess, hdr: dict) -> list:
    payload = sess.get(f"{BASE}/my-batch", headers=hdr, timeout=30).json()
    return (payload.get("data") or {}).get("batchData") or []


def collect(sess, hdr: dict, batch_id: str):
    detail = sess.get(f"{BASE}/batch-detail/{batch_id}", headers=hdr, timeout=30).json()
    batch_name = ((detail.get("data") or {}).get("class_list") or {}).get("batchName") or batch_id
    writer = helpers.LineWriter(helpers.out_path(f"cw_{batch_name}"))

    topics = sess.get(f"{BASE}/batch-topic/{batch_id}?type=class", headers=hdr, timeout=30).json()
    for topic in (topics.get("data") or {}).get("batch_topic") or []:
        topic_id = topic.get("id")
        if not topic_id:
            continue
        payload = sess.get(f"{BASE}/batch-detail/{batch_id}?topicId={topic_id}", headers=hdr, timeout=30).json()
        lessons = ((payload.get("data") or {}).get("class_list") or {}).get("classes") or []
        for lesson in reversed(lessons):
            lesson_id = lesson.get("id")
            if not lesson_id:
                continue
            try:
                url = sess.get(f"{BASE}/class-detail/{lesson_id}", headers=hdr, timeout=30).json()["data"][
                    "class_detail"
                ]["lessonUrl"]
            except Exception:
                continue
            if str(url).startswith(("62", "63")):
                try:
                    token = sess.get(
                        f"{BASE}/livestreamToken?base=web&module=batch&type=brightcove&vid={lesson_id}",
                        headers=hdr,
                        timeout=30,
                    ).json()["data"]["token"]
                    sources = sess.get(
                        f"https://edge.api.brightcove.com/playback/v1/accounts/6206459123001/videos/{url}",
                        headers={"BCOV-POLICY": BCOV},
                        timeout=30,
                    ).json()
                    stream = next(
                        (s.get("src") for s in sources.get("sources", []) if s.get("ext_x_version") == "4"), ""
                    )
                    if stream:
                        writer.add(lesson.get("lessonName"), f"{stream}&bcov_auth={token}", "video", "720p")
                except Exception:
                    continue
            else:
                writer.add(lesson.get("lessonName"), f"https://www.youtube.com/embed/{url}", "video", "720p")
    return writer, batch_name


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

            status = await message.reply_text("**Logging in...**")
            token = await asyncio.to_thread(auth, sess, raw)
            hdr = dict(HEADERS)
            hdr["token"] = token

            found = await asyncio.to_thread(batches, sess, hdr)
            if not found:
                return await status.edit_text(texts.NO_COURSES)

            listing = "\n".join(
                f"`{b.get('id')}` - **{b.get('batchName')}** ({b.get('instructorName', '-')})" for b in found
            )
            await status.edit_text(f"**Batches**\n\n{listing}")

            pick = await helpers.ask(client, chat_id, "**Send the Batch ID.**")
            if not pick:
                return await message.reply_text(texts.ASK_TIMEOUT)
            batch_id = (pick.text or "").strip()

            await status.edit_text(texts.WORKING)
            writer, batch_name = await asyncio.to_thread(collect, sess, hdr, batch_id)
            if len(writer) == 0:
                return await status.edit_text(texts.NO_LINKS)

            path = await asyncio.to_thread(writer.save)
            await helpers.deliver(
                client, chat_id, path, texts.CAPTION.format(app="Careerwill", course=batch_name, count=len(writer))
            )
            await status.edit_text(texts.DONE.format(count=len(writer)))
        except Exception as error:
            await message.reply_text(texts.FAILED.format(error=str(error)[:200]))
        finally:
            sess.close()
