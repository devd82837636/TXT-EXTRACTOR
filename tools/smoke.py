"""Handler registration smoke test. Run: python tools/smoke.py"""

import importlib
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

os.environ.setdefault("API_ID", "123456")
os.environ.setdefault("API_HASH", "0123456789abcdef0123456789abcdef")
os.environ.setdefault("BOT_TOKEN", "123456:smoke")
os.environ.setdefault("MONGO_URL", "mongodb://127.0.0.1:27017")
os.environ.setdefault("OWNER_ID", "1")

import bot  # noqa: E402,F401  bot.py ko "bot" naam se register karta hai
from clients import app  # noqa: E402
from modules import ALL_MODULES  # noqa: E402


def main() -> int:
    for name in ALL_MODULES:
        importlib.import_module(f"modules.{name}")

    groups = app.dispatcher.groups
    total = sum(len(handlers) for handlers in groups.values())
    commands = sum(
        1
        for handlers in groups.values()
        for handler in handlers
        if getattr(handler, "filters", None) is not None
    )

    print(f"modules: {len(ALL_MODULES)} | handlers: {total} | filtered: {commands}")

    if total < 10:
        print("FAIL: handlers register nahi hue (duplicate client bug wapas aaya?)")
        return 1
    if "bot" not in sys.modules or sys.modules["bot"] is not bot:
        print("FAIL: sys.modules['bot'] galat module pe point kar raha hai")
        return 1

    print("PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
