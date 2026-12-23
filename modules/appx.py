"""Generic Appx engine (v2 folder API + v3 live course API)."""

import asyncio
import json
from base64 import b64decode
from pathlib import Path

from Crypto.Cipher import AES
from Crypto.Util.Padding import unpad

import config
import helpers
from clients import app
from core import access, cache, health, hosts, keyboards, media, texts

_KEY = b"638udh3829162018"
_IV = b"fedcba9876543210"

CANCEL_NOTE = "**Cancel ho gaya ya time out.** /start se dobara."

LOGIN_HEADERS = {
    "Auth-Key": "appxapi",
    "User-Id": "-2",
    "Authorization": "",
    "User_app_category": "",
    "Language": "en",
    "Content-Type": "application/x-www-form-urlencoded",
    "Accept-Encoding": "gzip, deflate",
    "User-Agent": "okhttp/4.9.1",
}


class HostDown(RuntimeError):
    pass


def decrypt(value: str) -> str:
    if not value:
        return ""
    try:
        raw = b64decode(str(value).split(":")[0])
        if not raw:
            return ""
        return unpad(AES.new(_KEY, AES.MODE_CBC, _IV).decrypt(raw), 16).decode("utf-8", "ignore")
    except Exception:
        return ""


def normalise(host: str) -> str:
    host = (host or "").strip().rstrip("/")
    if not host:
        raise ValueError("empty api host")
    if not host.startswith(("http://", "https://")):
        host = "https://" + host
    return host


def preflight(api: str):
    if not health.resolves(api):
        raise HostDown(f"{api} does not resolve")
    result = health.probe(api)
    if not result["ok"]:
        raise HostDown(f"{api} unreachable ({result['code']})")


def auth_headers(user_id: str, token: str) -> dict:
    return {
        "Client-Service": "Appx",
        "source": "website",
        "Auth-Key": "appxapi",
        "Authorization": token,
        "User-ID": str(user_id),
    }


def anon_headers() -> dict:
    return {"Auth-Key": "appxapi", "Client-Service": "Appx", "source": "website", "User-ID": "0"}


def _json(response):
    try:
        return response.json()
    except Exception:
        from bs4 import BeautifulSoup

        return json.loads(str(BeautifulSoup(response.text, "html.parser")))


def login(sess, api: str, ident: str, password: str):
    response = sess.post(
        f"{api}/post/userLogin",
        data={"email": ident, "password": password},
        headers=LOGIN_HEADERS,
        timeout=30,
    )
    payload = _json(response)
    data = payload.get("data") or {}
    user_id, token = data.get("userid"), data.get("token")
    if not user_id or not token:
        raise RuntimeError(payload.get("message") or "login rejected")
    return str(user_id), str(token)


def courses(sess, api: str, user_id: str, headers: dict) -> list:
    for url in (
        f"{api}/get/get_all_purchases?userid={user_id}&item_type=10",
        f"{api}/get/mycourseweb?userid={user_id}",
    ):
        try:
            payload = _json(sess.get(url, headers=headers, timeout=30))
        except Exception:
            continue
        found = []
        for item in payload.get("data") or []:
            if isinstance(item.get("coursedt"), list):
                found += [(str(c.get("id")), c.get("course_name")) for c in item["coursedt"] if c.get("id")]
            elif item.get("id") and item.get("course_name"):
                found.append((str(item["id"]), item.get("course_name")))
        if found:
            return found
    return []


def _push(writer, item: dict):
    title = item.get("Title") or item.get("title")

    if item.get("material_type") == "PDF":
        link = decrypt(item.get("pdf_link", ""))
        if link:
            writer.add(title, link, "pdf")
        return

    if item.get("ytFlag") == 1 or item.get("ytflag") == 1:
        link = decrypt(item.get("file_link", ""))
        if link:
            writer.add(title, link, "video", "720p")
        return

    for link in item.get("download_links") or item.get("encrypted_links") or []:
        if isinstance(link, dict) and link.get("path"):
            url = decrypt(link["path"])
            if url:
                writer.add(title, url, "video", str(link.get("quality", "")))

    for key in ("pdf_link", "pdf_link2"):
        link = decrypt(item.get(key, ""))
        if link:
            writer.add(title, link, "pdf")


def extract_v3(sess, api: str, course_id: str, headers: dict, writer):
    payload = _json(
        sess.get(f"{api}/get/allsubjectfrmlivecourseclass?courseid={course_id}&start=-1", headers=headers, timeout=30)
    )
    for subject in payload.get("data") or []:
        subject_id = subject.get("subjectid")
        if not subject_id:
            continue
        topics = _json(
            sess.get(
                f"{api}/get/alltopicfrmlivecourseclass?courseid={course_id}&subjectid={subject_id}&start=-1",
                headers=headers,
                timeout=30,
            )
        )
        for topic in topics.get("data") or []:
            topic_id = topic.get("topicid")
            if not topic_id:
                continue
            for concept in (1, 2):
                url = (
                    f"{api}/get/livecourseclassbycoursesubtopconceptapiv3"
                    f"?courseid={course_id}&subjectid={subject_id}&topicid={topic_id}&conceptid={concept}&start=-1"
                )
                try:
                    items = _json(sess.get(url, headers=headers, timeout=30))
                except Exception:
                    continue
                for item in items.get("data") or []:
                    _push(writer, item)


def _detail(sess, api: str, course_id: str, video_id, headers: dict, writer):
    try:
        payload = _json(
            sess.get(
                f"{api}/get/fetchVideoDetailsById?course_id={course_id}&folder_wise_course=1"
                f"&ytflag=0&video_id={video_id}",
                headers=headers,
                timeout=30,
            )
        )
    except Exception:
        return
    data = payload.get("data") or {}
    title = data.get("Title")

    if data.get("download_link"):
        link = decrypt(data["download_link"])
        if link:
            writer.add(title, link, "video", "720p")

    for entry in data.get("encrypted_links") or []:
        if isinstance(entry, dict) and entry.get("path"):
            url = decrypt(entry["path"])
            if url:
                writer.add(title, url, "video", str(entry.get("quality", "")))

    for key in ("pdf_link", "pdf_link2"):
        link = decrypt(data.get(key, ""))
        if link:
            writer.add(title, link, "pdf")


def extract_v2(sess, api: str, course_id: str, headers: dict, writer, parent: str = "-1", depth: int = 0):
    if depth > 12:
        return
    try:
        payload = _json(
            sess.get(
                f"{api}/get/folder_contentsv2?course_id={course_id}&parent_id={parent}",
                headers=headers,
                timeout=30,
            )
        )
    except Exception:
        return
    for item in payload.get("data") or []:
        if item.get("material_type") == "FOLDER":
            extract_v2(sess, api, course_id, headers, writer, str(item.get("id")), depth + 1)
        else:
            _detail(sess, api, course_id, item.get("id"), headers, writer)


def _engine(sess, api, course_id, headers, engine, writer):
    if engine in (2, 0):
        extract_v2(sess, api, course_id, headers, writer)
    if len(writer) == 0 and engine in (3, 0):
        extract_v3(sess, api, course_id, headers, writer)
    if len(writer) == 0 and engine == 3:
        extract_v2(sess, api, course_id, headers, writer)


def build(sess, api: str, course_id: str, headers: dict, engine: int, chat_id: int | None = None):
    writer = helpers.LineWriter(helpers.out_path(f"appx_{course_id}", ".txt", chat_id))
    _engine(sess, api, course_id, headers, engine, writer)
    return writer


async def _collect_creds(client, chat_id):
    reply = await helpers.ask(client, chat_id, texts.ASK_CREDS)
    if not reply:
        return None
    raw = (reply.text or "").strip()
    try:
        await reply.delete()
    except Exception:
        pass
    if "*" in raw:
        left, right = raw.split("*", 1)
        left, right = left.strip(), right.strip()
        if left.isdigit() and len(right) > 12:
            return "token", left, right
        return "login", left, right
    if len(raw) > 20 and "@" not in raw and " " not in raw:
        return "token", None, raw
    return "bad", None, None


async def ask_options(client, message, default_name: str) -> dict:
    chat_id = message.chat.id
    options = {"batch": default_name, "quality": "720p", "thumb": None, "footer": ""}

    reply = await helpers.ask_photo(client, chat_id, texts.ASK_BATCH)
    if reply:
        if reply.text and not reply.text.startswith("/"):
            options["batch"] = reply.text.strip()[:60]
        try:
            await reply.delete()
        except Exception:
            pass

    choice = await helpers.ask_choice(client, chat_id, texts.ASK_QUALITY, keyboards.quality().inline_keyboard)
    if choice:
        options["quality"] = (choice.data or "q:720p").split(":", 1)[1]
        try:
            await choice.answer()
        except Exception:
            pass
        try:
            await choice.message.delete()
        except Exception:
            pass

    photo = await helpers.ask_photo(client, chat_id, texts.ASK_THUMB)
    if photo:
        if photo.photo:
            target = helpers.out_path("thumb", ".jpg", chat_id)
            try:
                await photo.download(str(target))
                options["thumb"] = str(target)
            except Exception:
                pass
        try:
            await photo.delete()
        except Exception:
            pass

    foot = await helpers.ask_photo(client, chat_id, texts.ASK_FOOTER)
    if foot:
        if foot.text and not foot.text.startswith("/"):
            options["footer"] = foot.text.strip()[:120]
        try:
            await foot.delete()
        except Exception:
            pass

    return options


async def run(client, message, host: str, name: str, engine: int = 3):
    chat_id = message.chat.id
    if not message.from_user:
        return
    if not await access.is_premium(message.from_user.id):
        return await message.reply_text(texts.PREMIUM_ONLY)

    async with helpers.chat_lock(chat_id):
        sess = helpers.session()
        try:
            api = normalise(host)
            preflight(api)

            headers = None
            user_id = None
            source = None
            stored = await hosts.get(api)
            stored_allowed = message.from_user.id in config.SUDO_USERS or config.FREE_FOR_ALL

            if stored and stored_allowed:
                headers = auth_headers(stored["user_id"], stored["token"])
                user_id = stored["user_id"]
                source = "stored"
            elif config.GUEST_MODE and message.from_user.id in config.SUDO_USERS:
                headers = anon_headers()
                user_id = "0"
                source = "guest"

            status = await message.reply_text(texts.GUEST_NOTE if source == "guest" else "**Connecting...**")

            if source is None:
                creds = await _collect_creds(client, chat_id)
                if not creds:
                    return await helpers.safe_edit(status, CANCEL_NOTE)
                mode, ident, value = creds
                if mode == "bad":
                    return await helpers.safe_edit(status, texts.BAD_FORMAT)
                if mode == "login":
                    user_id, token = await asyncio.to_thread(login, sess, api, ident, value)
                else:
                    token = value
                    user_id = ident
                    if not user_id:
                        got = await helpers.ask(client, chat_id, texts.ASK_USERID)
                        if not got:
                            return await helpers.safe_edit(status, CANCEL_NOTE)
                        user_id = (got.text or "").strip()
                        try:
                            await got.delete()
                        except Exception:
                            pass
                headers = auth_headers(user_id, token)
                source = "login"
                if config.AUTO_TOKEN:
                    try:
                        await hosts.set_token(api, user_id, token, f"auto:{message.from_user.id}")
                    except Exception:
                        pass

            found = []
            if source != "guest":
                found = await asyncio.to_thread(courses, sess, api, user_id, headers)

            if found:
                listing = "\n".join(f"`{cid}` - **{cname}**" for cid, cname in found)
                for part in helpers.chunk(listing, 3500):
                    await message.reply_text(part)
            else:
                await helpers.safe_edit(status, texts.NO_PURCHASES if source != "guest" else texts.NO_COURSE_ID)

            pick = await helpers.ask(client, chat_id, texts.ASK_COURSE)
            if not pick:
                return await message.reply_text(CANCEL_NOTE)
            course_id = (pick.text or "").strip()
            try:
                await pick.delete()
            except Exception:
                pass

            course_name = next((n for i, n in found if i == course_id), course_id)
            digest = cache.key(message.from_user.id, api, course_id)
            cached = cache.get(digest, config.CACHE_TTL, chat_id)
            if cached:
                caption = texts.CAPTION.format(app=name, course=course_name, count=0)
                if await helpers.deliver(client, chat_id, cached, caption):
                    return await helpers.safe_edit(status, texts.CACHED)

            await helpers.safe_edit(status, texts.WORKING)
            try:
                writer = await asyncio.wait_for(
                    asyncio.to_thread(build, sess, api, course_id, headers, engine, chat_id),
                    config.EXTRACT_TIMEOUT,
                )
            except asyncio.TimeoutError:
                return await helpers.safe_edit(status, texts.TIMEOUT.format(seconds=config.EXTRACT_TIMEOUT))

            if len(writer) == 0:
                if source == "guest":
                    return await helpers.safe_edit(status, texts.GUEST_EMPTY)
                if source == "stored":
                    return await helpers.safe_edit(status, texts.STORED_EMPTY)
                if engine == 0:
                    return await helpers.safe_edit(status, texts.NO_LINKS_NON_APPX)
                return await helpers.safe_edit(status, texts.NO_LINKS)

            if config.PREVIEW_COUNT:
                preview = "\n".join(f"{t}: {u}" for t, u, _k, _q in writer.items()[: config.PREVIEW_COUNT])
                await message.reply_text(f"**Preview**\n\n{preview}", disable_web_page_preview=True)

            path = await asyncio.to_thread(writer.save)
            cache.put(digest, path)
            caption = texts.CAPTION.format(app=name, course=course_name, count=len(writer))
            if not await helpers.deliver(client, chat_id, path, caption):
                return await message.reply_text(
                    texts.FAILED.format(error="txt upload fail - session string ya client check karo")
                )
            await helpers.send_log(client, f"{name} | {course_name} | {len(writer)} links | {source}")

            items = writer.items()
            if config.MEDIA_MODE and items:
                options = await ask_options(client, message, course_name)
                await helpers.safe_edit(
                    status,
                    texts.OPTIONS_DONE.format(
                        batch=options["batch"],
                        quality=options["quality"],
                        thumb="yes" if options["thumb"] else "no",
                        footer=options["footer"] or "-",
                    ),
                )
                stats = await media.push_all(
                    client,
                    chat_id,
                    items,
                    status,
                    config.MEDIA_LIMIT,
                    config.PDF_LIMIT,
                    config.MEDIA_MAX_MB,
                    config.MEDIA_TIMEOUT,
                    quality=options["quality"],
                    thumb=options["thumb"],
                    footer=options["footer"],
                    batch=options["batch"],
                )
                if options["thumb"]:
                    Path(options["thumb"]).unlink(missing_ok=True)
                await helpers.safe_edit(status, texts.MEDIA_DONE.format(**stats))
            else:
                await helpers.safe_edit(status, texts.DONE.format(count=len(writer)))
        except HostDown as error:
            await message.reply_text(texts.HOST_DOWN.format(host=error))
        except Exception as error:
            await message.reply_text(texts.FAILED.format(error=str(error)[:200]))
        finally:
            sess.close()
