import asyncio
import os
import subprocess
import sys
import time
import traceback
from io import StringIO

from pyrogram import filters

import config
from clients import app
from core import access, db


async def execute(code: str, client, message):
    scope = {"client": client, "message": message}
    source = "async def __run():\n" + "".join(f"    {line}\n" for line in code.splitlines() or [""])
    exec(source, scope)
    return await scope["__run"]()


@app.on_message(filters.command(["eval", "x"]) & access.danger_filter())
async def eval_cmd(client, message):
    if len(message.command) < 2:
        return await message.reply_text("**Nothing to run.**")
    code = message.text.split(maxsplit=1)[1]

    out, err = StringIO(), StringIO()
    old_out, old_err = sys.stdout, sys.stderr
    sys.stdout, sys.stderr = out, err
    started = time.time()
    failure = None
    try:
        await execute(code, client, message)
    except Exception:
        failure = traceback.format_exc()
    finally:
        sys.stdout, sys.stderr = old_out, old_err

    body = failure or err.getvalue() or out.getvalue() or "success"
    elapsed = round(time.time() - started, 3)
    text = f"**Result** `{elapsed}s`\n<pre>{body[:3500]}</pre>"

    if len(text) > 4000:
        path = os.path.join(os.getcwd(), "eval_output.txt")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(body)
        await message.reply_document(path, caption=f"**Result** `{elapsed}s`")
        os.remove(path)
    else:
        await message.reply_text(text)


@app.on_message(filters.command("sh") & access.danger_filter())
async def sh_cmd(_, message):
    if len(message.command) < 2:
        return await message.reply_text("**Usage:** `/sh git pull`")
    command = message.text.split(maxsplit=1)[1]
    try:
        result = await asyncio.to_thread(
            subprocess.run, command, capture_output=True, text=True, timeout=300, shell=True
        )
    except subprocess.TimeoutExpired:
        return await message.reply_text("**Timed out after 300s.**")
    body = (result.stdout + result.stderr).strip() or "no output"
    if len(body) > 4000:
        path = os.path.join(os.getcwd(), "shell_output.txt")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(body)
        await message.reply_document(path)
        os.remove(path)
    else:
        await message.reply_text(f"**Output**\n<pre>{body}</pre>")


@app.on_message(filters.command("stats") & access.sudo_filter())
async def stats(_, message):
    await message.reply_text(
        f"**Users:** `{await db.count_users()}`\n**Premium:** `{await db.count_premium()}`"
    )


@app.on_message(filters.command("status") & access.sudo_filter())
async def status(_, message):
    from clients import STATE
    from core import cache

    await message.reply_text(
        f"**Uptime:** `{int(time.time() - STATE['started_at'])}s`\n"
        f"**DB:** `{STATE['db']}`\n"
        f"**Modules:** `{STATE['modules']}`\n"
        f"**Upload cap:** `{config.MAX_UPLOAD_MB} MB`\n"
        f"**Cache purged:** `{cache.purge()}`"
    )


@app.on_message(filters.command("checkhosts") & access.sudo_filter())
async def checkhosts(_, message):
    from core import health
    from core.apps import APPS

    note = await message.reply_text(f"**Probing {len(APPS)} hosts...**")
    results = await health.check_many([host for _n, host, _e in APPS.values()], force=True)
    dead = [r["host"] for r in results if not r["ok"]]
    if not dead:
        return await note.edit_text(f"**All {len(results)} hosts reachable.**")
    await note.edit_text("**Down:**\n" + "\n".join(f"`{h}`" for h in dead[:60]))


@app.on_message(filters.command("freecheck") & access.sudo_filter())
async def freecheck(_, message):
    parts = message.text.split()
    if len(parts) < 3:
        return await message.reply_text("**Usage:** `/freecheck <host> <course_id>`")
    from core import health

    host, course = parts[1], parts[2]
    result = await asyncio.to_thread(health.free_probe, host, course)
    verdict = result["verdict"]
    if verdict == "open":
        return await message.reply_text(f"**OPEN** - `{host}` bina login content de raha hai ({result['detail']}).")
    if verdict == "gated":
        return await message.reply_text(f"**GATED** - `{host}` token maangta hai ({result['detail']}). `/settoken` karo.")
    await message.reply_text(f"**{verdict.upper()}** - `{host}` ({result['detail']})")


@app.on_message(filters.command("settoken") & access.sudo_filter())
async def settoken(_, message):
    parts = message.text.split()
    if len(parts) < 4:
        return await message.reply_text("**Usage:** `/settoken <host> <user_id> <token>`")
    from core import hosts

    host = parts[1].strip().rstrip("/")
    await hosts.set_token(host, parts[2], parts[3], " ".join(parts[4:]))
    await message.reply_text(f"**Token saved for** `{host}`")


@app.on_message(filters.command("deltoken") & access.sudo_filter())
async def deltoken(_, message):
    parts = message.text.split()
    if len(parts) < 2:
        return await message.reply_text("**Usage:** `/deltoken <host>`")
    from core import hosts

    removed = await hosts.delete(parts[1].strip().rstrip("/"))
    await message.reply_text("**Removed.**" if removed else "**No token stored for that host.**")


@app.on_message(filters.command("hosttokens") & access.sudo_filter())
async def hosttokens(_, message):
    from core import hosts

    docs = await hosts.all_hosts()
    if not docs:
        return await message.reply_text("**No stored tokens.**")
    await message.reply_text("\n".join(f"`{d['_id']}` - user `{d['user_id']}`" for d in docs[:60]))


@app.on_message(filters.command("broadcast") & access.sudo_filter())
async def broadcast(client, message):
    source = message.reply_to_message or message
    sent = failed = 0
    note = await message.reply_text("**Broadcasting...**")
    for user_id in await db.all_users():
        try:
            await source.copy(user_id)
            sent += 1
        except Exception:
            failed += 1
        await asyncio.sleep(0.05)
    await note.edit_text(f"**Sent:** `{sent}`\n**Failed:** `{failed}`")
