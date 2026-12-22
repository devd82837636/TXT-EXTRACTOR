"""HLS / mp4 -> playable mp4 via ffmpeg, plus PDF fetch and upload pipeline."""

import asyncio
import shutil
import subprocess

import requests

import helpers


class MediaError(RuntimeError):
    pass


def ffmpeg() -> str:
    return shutil.which("ffmpeg") or "ffmpeg"


def to_mp4(url: str, target, timeout: int = 1800):
    url = helpers.playable(url)
    command = [
        ffmpeg(),
        "-y",
        "-loglevel",
        "error",
        "-protocol_whitelist",
        "file,http,https,tcp,tls,crypto",
        "-user_agent",
        helpers.UA,
        "-i",
        url,
        "-c",
        "copy",
        "-bsf:a",
        "aac_adtstoasc",
        "-movflags",
        "+faststart",
        str(target),
    ]
    try:
        result = subprocess.run(command, capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise MediaError("ffmpeg timed out")

    if result.returncode != 0 or not target.exists() or target.stat().st_size == 0:
        tail = (result.stderr or b"").decode("utf-8", "ignore").strip().splitlines()[-3:]
        raise MediaError(" / ".join(tail) or "ffmpeg failed")
    return target


def fetch(url: str, target, timeout: int = 300):
    with requests.get(url, stream=True, timeout=timeout, headers={"User-Agent": helpers.UA}) as response:
        response.raise_for_status()
        with open(target, "wb") as handle:
            for block in response.iter_content(65536):
                handle.write(block)
    return target


def resolve(items: list, quality: str) -> list:
    """Group by title+kind and pick the requested quality, falling back sensibly."""
    groups: dict = {}
    for title, url, kind, q in items:
        groups.setdefault((title, kind), []).append((url, q))

    output = []
    for (title, kind), candidates in groups.items():
        chosen = next((u for u, q in candidates if q == quality and helpers.is_mp4(u)), None)
        if chosen is None:
            chosen = next((u for u, q in candidates if q == quality), None)
        if chosen is None:
            chosen = next((u for u, _q in candidates if helpers.is_mp4(u)), None)
        if chosen is None:
            chosen = next((u for u, _q in candidates if helpers.is_hls(u)), None)
        if chosen is None and candidates:
            chosen = candidates[0][0]
        if chosen:
            output.append((title, helpers.playable(chosen), kind))
    return output


def _select(items: list, video_limit: int, pdf_limit: int) -> list:
    videos = [item for item in items if item[2] == "video"]
    pdfs = [item for item in items if item[2] == "pdf"]
    keep = {id(i) for i in (videos if video_limit <= 0 else videos[:video_limit])}
    keep |= {id(i) for i in (pdfs if pdf_limit <= 0 else pdfs[:pdf_limit])}
    return [item for item in items if id(item) in keep]


async def push_all(
    client,
    chat_id: int,
    items: list,
    status,
    video_limit: int,
    pdf_limit: int,
    cap_mb: int,
    timeout: int,
    quality: str = "720p",
    thumb: str | None = None,
    footer: str = "",
    batch: str = "",
) -> dict:
    resolved = resolve(items, quality)
    chosen = _select(resolved, video_limit, pdf_limit)
    total = len(chosen)
    sent = skipped = failed = 0
    counters = {"video": 0, "pdf": 0}

    for index, (title, url, kind) in enumerate(chosen, 1):
        counters[kind] += 1
        label = "Video" if kind == "video" else "PDF"
        try:
            await status.edit_text(f"**{label} {counters[kind]}** - {index}/{total}\n\n{title[:120]}")
        except Exception:
            pass

        suffix = ".mp4" if kind == "video" else ".pdf"
        target = helpers.out_path(f"f_{index}", suffix)

        try:
            if kind == "video":
                await asyncio.to_thread(to_mp4, url, target, timeout)
            else:
                await asyncio.to_thread(fetch, url, target, timeout)
        except Exception:
            failed += 1
            target.unlink(missing_ok=True)
            continue

        size_mb = target.stat().st_size // (1024 * 1024)
        if size_mb > cap_mb:
            skipped += 1
            target.unlink(missing_ok=True)
            continue

        parts = [f"**{batch}**" if batch else "", title[:800], footer]
        caption = "\n\n".join(part for part in parts if part).strip() or title[:900]

        try:
            if kind == "video":
                await client.send_video(
                    chat_id, str(target), caption=caption, supports_streaming=True, thumb=thumb
                )
            else:
                await client.send_document(
                    chat_id, str(target), caption=caption, file_name=f"{helpers.safe_name(title)}.pdf"
                )
            sent += 1
        except Exception:
            failed += 1
        finally:
            target.unlink(missing_ok=True)

    return {"sent": sent, "skipped": skipped, "failed": failed, "total": total}
