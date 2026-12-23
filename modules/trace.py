import logging

from clients import app

LOGGER = logging.getLogger("trace")
LOGGER.info("trace module loaded")


@app.on_message(group=99)
async def trace(_, message):
    try:
        LOGGER.info(
            "UPDATE chat=%s type=%s from=%s text=%r",
            message.chat.id,
            getattr(message.chat, "type", None),
            message.from_user.id if message.from_user else None,
            (message.text or "")[:80],
        )
    except Exception:
        LOGGER.exception("trace fail")
