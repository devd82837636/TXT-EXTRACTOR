import logging

from bot import app

LOGGER = logging.getLogger("errors")


@app.on_callback_query(group=10)
async def unknown_callback(_, query):
    if not query.data:
        return
    LOGGER.info("unhandled callback: %s", query.data)
    await query.answer()
