"""Скачивает в avatars/ аватарки канала и всех участников чата: py fetch_avatars.py
Запускать у себя на компьютере, потом закоммитить папку avatars (на Render файлы, скачанные ботом, пропадают)."""
import asyncio
import html
import json
import logging
import os
import re
import sys

import aiohttp
from aiogram import Bot

import bot as app


OG_IMAGE = re.compile(r'<meta\s+property="og:image"\s+content="([^"]+)"', re.I)


async def from_tme(http, username):
    """Аватарка с публичной страницы t.me/юз: нужна, когда Bot API фото не отдаёт. None, если фото нет."""
    try:
        async with http.get(f"https://t.me/{username}", headers={"User-Agent": "Mozilla/5.0"}) as page:
            found = OG_IMAGE.search(await page.text())
        # без фото на странице стоит логотип Telegram, а настоящие фото лежат на CDN telesco.pe
        if not found or "telesco.pe" not in found.group(1):
            return None
        async with http.get(html.unescape(found.group(1))) as image:
            return await image.read() if image.status == 200 else None
    except (aiohttp.ClientError, asyncio.TimeoutError) as error:
        logging.warning("t.me/%s: %s", username, error)
        return None


async def main():
    app.load_env()
    logging.basicConfig(level=logging.INFO)
    token = os.getenv("BOT_TOKEN")
    if not token:
        sys.exit("Нет BOT_TOKEN в .env")
    exclude = [x.strip() for x in os.getenv("EXCLUDE_IDS", "").split(",") if x.strip()]
    data = app.Data(app.BASE / "data", int(os.getenv("YEAR", "2026")), exclude)
    if app.USERNAMES.exists():  # юзы нужны и для подписей в списке, и для t.me
        data.apply_usernames(json.loads(app.USERNAMES.read_text(encoding="utf-8-sig")))
    username = os.getenv("CHANNEL_USERNAME", "").lstrip("@")
    client = Bot(token)
    try:
        results = []  # (ключ файла, фото, участник или None для канала)
        if data.channel:
            chats = [int(f"-100{data.channel['id']}")] + ([f"@{username}"] if username else [])
            results.append(("channel", await app.get_avatar(client, "channel", chat_ids=chats), None))
        for uid, user in data.users.items():
            if user["messages"]:
                results.append((uid[4:], await app.get_avatar(client, uid[4:], user_id=int(uid[4:])), user))
                await asyncio.sleep(0.1)
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as http:
            for i, (key, photo, user) in enumerate(results):
                if not photo and user and user["username"]:
                    photo = await from_tme(http, user["username"])
                    if photo:
                        app.AVATARS.mkdir(exist_ok=True)
                        (app.AVATARS / f"{key}.jpg").write_bytes(photo)
                        print(f"  {key} @{user['username']}: фото взято со страницы t.me")
                        results[i] = (key, photo, user)
                    await asyncio.sleep(0.3)
        missing = sorted((r for r in results if not r[1]), key=lambda r: -(r[2]["messages"] if r[2] else 10 ** 9))
        print(f"\nГотово: {len(results) - len(missing)} из {len(results)} аватарок в папке avatars.")
        if missing:
            print("\nБез фото (по убыванию числа сообщений). Положите файл avatars/<ID>.jpg вручную "
                  "или пусть человек нажмёт /start у бота:")
            for key, _, user in missing:
                who = f"{user['name']} (@{user['username']})" if user and user["username"] else (user["name"] if user else "канал")
                print(f"  {key}  {who}  сообщений: {user['messages'] if user else '-'}")
    finally:
        await client.session.close()


if __name__ == "__main__":
    asyncio.run(main())
