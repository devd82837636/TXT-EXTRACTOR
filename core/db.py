import datetime

from motor.motor_asyncio import AsyncIOMotorClient

import config

_client = AsyncIOMotorClient(config.MONGO_URL, serverSelectionTimeoutMS=15_000)
_db = _client[config.MONGO_DB]
premium = _db["premium"]
users = _db["users"]


async def ping():
    await _client.admin.command("ping")


async def add_premium(user_id: int, expiry: datetime.datetime):
    await premium.update_one({"_id": user_id}, {"$set": {"expire_date": expiry}}, upsert=True)


async def remove_premium(user_id: int):
    await premium.delete_one({"_id": user_id})


async def get_premium(user_id: int):
    return await premium.find_one({"_id": user_id})


async def count_premium() -> int:
    return await premium.count_documents({})


async def save_user(user_id: int, name: str):
    await users.update_one(
        {"_id": user_id},
        {"$set": {"name": name, "seen": datetime.datetime.now(datetime.timezone.utc)}},
        upsert=True,
    )


async def all_users() -> list:
    return [doc["_id"] async for doc in users.find({}, {"_id": 1})]


async def count_users() -> int:
    return await users.count_documents({})
