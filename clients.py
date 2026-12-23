"""Ek hi jagah clients + shared runtime state. bot.py aur modules dono yahan se import karte hain."""

import time

from pyrogram import Client

import config

STATE = {"started_at": time.time(), "db": "unknown", "modules": 0, "ready": False}

app = Client(
    name="txt-extractor",
    api_id=config.API_ID,
    api_hash=config.API_HASH,
    bot_token=config.BOT_TOKEN,
    sleep_threshold=120,
    workers=config.WORKERS,
    in_memory=True,
)

user_client = None
UPLOADER = app

if config.SESSION_STRING:
    user_client = Client(
        name="txt-extractor-user",
        api_id=config.API_ID,
        api_hash=config.API_HASH,
        session_string=config.SESSION_STRING,
        sleep_threshold=120,
        workers=8,
        in_memory=True,
    )
    UPLOADER = user_client
