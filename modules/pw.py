import asyncio

import helpers
from bot import app
from core import access, texts

BASE = "https://api.penpencil.co"
ORG = "5eb393ee95fab7468a79d189"

HEADERS = {
    "Content-Type": "application/json",
    "Client-Id": ORG,
    "Client-Type": "WEB",
    "Client-Version": "2.6.12",
    "User-Agent": helpers.UA,
}


def request_otp(sess, phone: str):
    sess.post(
        f"{BASE}/v1/users/get-otp",
        params={"smsType": "0"},
        headers=HEADERS,
        json={"username": phone, "countryCode": "+91", "organizationId": ORG},
        timeout=30,
    )


def fetch_token(sess, phone: str, otp: str) -> str:
    payload = sess.post(
        f"{BASE}/v3/oauth/token",
        headers=HEADERS,
        json={
            "username": phone,
            "otp": otp,
            "client_id": "system-admin",
            "client_secret": "KjPXuAVfC5xbmgreETNMaL7z",
            "grant_type": "password",
            "organizationId": ORG,
            "latitude": 0,
            "longitude": 0,
        },
        timeout=30,
    ).json()
    return payload["data"]["access_token"]


def api_headers(token: str) -> dict:
    return {
        "authorization": f"Bearer {token}",
        "client-id": ORG,
        "client-version": "12.84",
        "client-type": "MOBILE",
        "user-agent": "Android",
        "content-type": "application/json; charset=UTF-8",
    }


def batches(sess, headers: dict) -> list:
    payload = sess.get(
        f"{BASE}/v3/batches/my-batches",
        headers=headers,
        params={"mode": "1", "filter": "false", "limit": "50", "page": "1", "organisationId": ORG},
        timeout=30,
    ).json()
    return payload.get("data") or []


def _pages(sess, headers: dict, url: str, content_type: str, writer, subject: str):
    page = 1
    while page <= 60:
        payload = sess.get(
            url,
            headers=headers,
            params={"page": str(page), "contentType": content_type, "tag": ""},
            timeout=30,
        ).json()
        items = payload.get("data") or []
        if not items:
            return
        for item in items:
            if content_type == "videos" and item.get("url"):
                writer.add(f"{subject} - {item.get('topic', '')}", item["url"], "video", "720p")
            if content_type == "notes":
                for homework in item.get("homeworkIds") or []:
                    attachments = homework.get("attachmentIds") or {}
                    base, key = attachments.get("baseUrl"), attachments.get("key")
                    if base and key:
                        writer.add(item.get("topic", "Notes"), base + key, "pdf")
        page += 1


def collect(sess, headers: dict, batch_id: str):
    detail = sess.get(f"{BASE}/v3/batches/{batch_id}/details", headers=headers, timeout=30).json()
    batch_name = (detail.get("data") or {}).get("name") or batch_id
    writer = helpers.LineWriter(helpers.out_path(f"pw_{batch_name}"))
    for subject in (detail.get("data") or {}).get("subjects") or []:
        subject_id = subject.get("subjectId")
        if not subject_id:
            continue
        url = f"{BASE}/v3/batches/{batch_id}/subject/{subject_id}/contents"
        _pages(sess, headers, url, "videos", writer, subject.get("subject", ""))
        _pages(sess, headers, url, "notes", writer, subject.get("subject", ""))
    return writer, batch_name


async def run(client, message, mobile: bool = True):
    chat_id = message.chat.id
    if not await access.is_premium(message.from_user.id):
        return await message.reply_text(texts.PREMIUM_ONLY)

    async with helpers.chat_lock(chat_id):
        sess = helpers.session()
        try:
            if mobile:
                phone_msg = await helpers.ask(client, chat_id, "**Send your PW mobile number, digits only.**")
                if not phone_msg:
                    return await message.reply_text(texts.ASK_TIMEOUT)
                phone = (phone_msg.text or "").strip()
                try:
                    await phone_msg.delete()
                except Exception:
                    pass
                await asyncio.to_thread(request_otp, sess, phone)
                otp_msg = await helpers.ask(client, chat_id, "**Send the OTP.**")
                if not otp_msg:
                    return await message.reply_text(texts.ASK_TIMEOUT)
                otp = (otp_msg.text or "").strip()
                try:
                    await otp_msg.delete()
                except Exception:
                    pass
                token = await asyncio.to_thread(fetch_token, sess, phone, otp)
                await message.reply_text(f"**Token for later use:**\n`{token}`")
            else:
                token_msg = await helpers.ask(client, chat_id, "**Send your PW access token.**")
                if not token_msg:
                    return await message.reply_text(texts.ASK_TIMEOUT)
                token = (token_msg.text or "").strip()
                try:
                    await token_msg.delete()
                except Exception:
                    pass

            headers = api_headers(token)
            status = await message.reply_text("**Logging in...**")
            found = await asyncio.to_thread(batches, sess, headers)
            if not found:
                return await status.edit_text(texts.NO_COURSES)

            listing = "\n".join(f"`{b.get('_id')}` - **{b.get('name')}**" for b in found)
            await status.edit_text(f"**Batches**\n\n{listing}")

            pick = await helpers.ask(client, chat_id, "**Send the Batch ID.**")
            if not pick:
                return await message.reply_text(texts.ASK_TIMEOUT)
            batch_id = (pick.text or "").strip()
            if batch_id not in {b.get("_id") for b in found}:
                return await message.reply_text("**Unknown Batch ID.**")

            await status.edit_text(texts.WORKING)
            writer, batch_name = await asyncio.to_thread(collect, sess, headers, batch_id)
            if len(writer) == 0:
                return await status.edit_text(texts.NO_LINKS)

            path = await asyncio.to_thread(writer.save)
            await helpers.deliver(
                client,
                chat_id,
                path,
                texts.CAPTION.format(app="Physics Wallah", course=batch_name, count=len(writer)),
            )
            await status.edit_text(texts.DONE.format(count=len(writer)))
        except Exception as error:
            await message.reply_text(texts.FAILED.format(error=str(error)[:200]))
        finally:
            sess.close()
