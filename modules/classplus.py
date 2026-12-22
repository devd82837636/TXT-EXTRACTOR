import asyncio
import json

import helpers
from bot import app
from core import access, texts

API = "https://api.classplusapp.com/v2"
TEMPLATE = helpers.BASE_DIR / "core" / "template.html"

HEADERS = {
    "accept-encoding": "gzip",
    "accept-language": "EN",
    "api-version": "51",
    "app-version": "1.6.0",
    "build-number": "51",
    "connection": "Keep-Alive",
    "content-type": "application/json",
    "device-details": "Xiaomi_Redmi 7_SDK-32",
    "device-id": "c28d3cb16bbdac01",
    "host": "api.classplusapp.com",
    "region": "IN",
    "user-agent": "Mobile-Android",
}


def html_page(target, batch_name: str, rows: list):
    cells = "".join(
        f'<tr><td>{title}</td><td><a href="{url}" target="_blank">{url}</a></td></tr>' for title, url in rows
    )
    body = TEMPLATE.read_text(encoding="utf-8")
    target.write_text(
        body.replace("{{tbody_content}}", cells).replace("{{batch_name}}", batch_name), encoding="utf-8"
    )
    return target


def walk(sess, course_id: str, folder_id: str = "0") -> list:
    payload = sess.get(
        f"{API}/course/content/get", params={"courseId": course_id, "folderId": folder_id}, timeout=30
    ).json()
    rows = []
    for item in (payload.get("data") or {}).get("courseContent") or []:
        if item.get("contentType") == 1:
            resources = item.get("resources") or {}
            if resources.get("videos") or resources.get("files"):
                rows += walk(sess, course_id, str(item.get("id")))
        elif item.get("url"):
            rows.append((item.get("name") or "Untitled", item["url"]))
    return rows


def login(sess, creds: str):
    sess.headers.update(HEADERS)
    if "\n" not in creds:
        sess.headers["x-access-token"] = creds.strip()
        payload = sess.get(f"{API}/users/details", timeout=30).json()
        return str(payload["data"]["responseData"]["user"]["id"]), None

    org_code, phone = [part.strip() for part in creds.split("\n")[:2]]
    org = sess.get(f"{API}/orgs/{org_code}", timeout=30).json()
    org_id = int(org["data"]["orgId"])
    generated = sess.post(
        f"{API}/otp/generate",
        data=json.dumps(
            {
                "countryExt": "91",
                "mobile": phone,
                "viaSms": 1,
                "orgId": org_id,
                "eventType": "login",
                "otpHash": "j7ej6eW5VO",
            }
        ),
        timeout=30,
    ).json()
    return None, (org_id, phone, generated["data"]["sessionId"])


def verify(sess, org_id, phone, session_id, otp):
    payload = sess.post(
        f"{API}/users/verify",
        data=json.dumps(
            {
                "otp": otp,
                "sessionId": session_id,
                "orgId": org_id,
                "fingerprintId": "a3ee05fbde3958184f682839be4fd0f7",
                "countryExt": "91",
                "mobile": phone,
            }
        ),
        timeout=30,
    ).json()
    data = payload["data"]
    sess.headers["x-access-token"] = data["token"]
    return str(data["user"]["id"]), data["token"]


def my_courses(sess, user_id: str) -> list:
    payload = sess.get(
        f"{API}/profiles/users/data", params={"userId": user_id, "tabCategoryId": 3}, timeout=30
    ).json()
    return (payload.get("data") or {}).get("responseData", {}).get("coursesData") or []


async def run(client, message):
    chat_id = message.chat.id
    if not await access.is_premium(message.from_user.id):
        return await message.reply_text(texts.PREMIUM_ONLY)

    async with helpers.chat_lock(chat_id):
        sess = helpers.session()
        try:
            reply = await helpers.ask(
                client, chat_id, "**Send `org code` + newline + `phone`, or just an access token.**"
            )
            if not reply:
                return await message.reply_text(texts.ASK_TIMEOUT)
            creds = (reply.text or "").strip()
            try:
                await reply.delete()
            except Exception:
                pass

            status = await message.reply_text("**Logging in...**")
            user_id, pending = await asyncio.to_thread(login, sess, creds)

            if pending:
                org_id, phone, session_id = pending
                otp_msg = await helpers.ask(client, chat_id, "**Send the OTP.**")
                if not otp_msg:
                    return await status.edit_text(texts.ASK_TIMEOUT)
                otp = (otp_msg.text or "").strip()
                try:
                    await otp_msg.delete()
                except Exception:
                    pass
                user_id, token = await asyncio.to_thread(verify, sess, org_id, phone, session_id, otp)
                await message.reply_text(f"**Token for later use:**\n`{token}`")

            courses = await asyncio.to_thread(my_courses, sess, user_id)
            if not courses:
                return await status.edit_text(texts.NO_COURSES)

            listing = "\n".join(f"{i}. {c.get('name')}" for i, c in enumerate(courses, 1))
            await status.edit_text(f"**Courses**\n\n{listing}")

            pick = await helpers.ask(client, chat_id, "**Send the index number of the course.**")
            if not pick:
                return await message.reply_text(texts.ASK_TIMEOUT)
            index = (pick.text or "").strip()
            if not index.isdigit() or not (1 <= int(index) <= len(courses)):
                return await message.reply_text("**Invalid index.**")
            course = courses[int(index) - 1]

            note = await message.reply_text(texts.WORKING)
            rows = await asyncio.to_thread(walk, sess, str(course["id"]))
            if not rows:
                return await note.edit_text(texts.NO_LINKS)

            base = helpers.safe_name(course.get("name"))
            txt = helpers.out_path(base)
            txt.write_text("\n".join(f"{t}: {u}" for t, u in rows), encoding="utf-8")
            html = html_page(helpers.out_path(base, ".html"), course.get("name") or base, rows)

            caption = texts.CAPTION.format(app="ClassPlus", course=course.get("name"), count=len(rows))
            await client.send_document(chat_id, str(txt), caption=caption)
            await client.send_document(chat_id, str(html), caption=caption)
            for path in (txt, html):
                path.unlink(missing_ok=True)
            await note.edit_text(texts.DONE.format(count=len(rows)))
        except Exception as error:
            await message.reply_text(texts.FAILED.format(error=str(error)[:200]))
        finally:
            sess.close()
