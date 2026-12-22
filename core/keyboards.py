from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from core.apps import DEDICATED, PAGES


def home():
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton("Modes", callback_data="modes_")],
            *[[InlineKeyboardButton(name, callback_data=data)] for name, data in DEDICATED],
            [
                InlineKeyboardButton("How to login", callback_data="howto_"),
                InlineKeyboardButton("Premium", callback_data="plans_"),
            ],
            [InlineKeyboardButton("Help", callback_data="help_")],
        ]
    )


def modes():
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("Custom", callback_data="custom_"),
                InlineKeyboardButton("Manual", callback_data="manual_0"),
            ],
            [InlineKeyboardButton("Back", callback_data="home_")],
        ]
    )


def manual(page: int):
    page = max(0, min(page, len(PAGES) - 1))
    rows = [
        [
            InlineKeyboardButton(name, callback_data=f"apx:{key}")
            for key, (name, _host, _engine) in PAGES[page][i : i + 2]
        ]
        for i in range(0, len(PAGES[page]), 2)
    ]
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton("<", callback_data=f"manual_{page - 1}"))
    nav.append(InlineKeyboardButton(f"{page + 1}/{len(PAGES)}", callback_data="noop"))
    if page < len(PAGES) - 1:
        nav.append(InlineKeyboardButton(">", callback_data=f"manual_{page + 1}"))
    rows.append(nav)
    rows.append([InlineKeyboardButton("Back", callback_data="modes_")])
    return InlineKeyboardMarkup(rows)


def back(target: str = "home_"):
    return InlineKeyboardMarkup([[InlineKeyboardButton("Back", callback_data=target)]])


def pw_choice():
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("Mobile + OTP", callback_data="pw_mobile_"),
                InlineKeyboardButton("Token", callback_data="pw_token_"),
            ],
            [InlineKeyboardButton("Back", callback_data="home_")],
        ]
    )


def quality():
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("360p", callback_data="q:360p"),
                InlineKeyboardButton("480p", callback_data="q:480p"),
            ],
            [
                InlineKeyboardButton("720p", callback_data="q:720p"),
                InlineKeyboardButton("1080p", callback_data="q:1080p"),
            ],
        ]
    )
