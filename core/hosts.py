"""Per-host token store so users do not need their own account twice."""

import time

from core import db

_collection = db._db["host_tokens"]


async def get(api: str):
    return await _collection.find_one({"_id": api})


async def set_token(api: str, user_id: str, token: str, note: str = ""):
    await _collection.update_one(
        {"_id": api},
        {"$set": {"user_id": str(user_id), "token": token, "note": note, "at": time.time()}},
        upsert=True,
    )


async def delete(api: str) -> bool:
    result = await _collection.delete_one({"_id": api})
    return bool(result.deleted_count)


async def all_hosts() -> list:
    return [doc async for doc in _collection.find({})]
