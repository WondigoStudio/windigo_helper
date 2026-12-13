"""Бот «Итоги года»: python bot.py"""
import asyncio
import json
import logging
import os
import sys
from pathlib import Path

from aiohttp import web
from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest, TelegramRetryAfter
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import (BotCommand, BufferedInputFile, CallbackQuery, InlineKeyboardButton,
                           InlineKeyboardMarkup, InputMediaPhoto, Message)

import cards
import stats
import texts

BASE = Path(__file__).parent
USERNAMES = BASE / "usernames.json"
AVATARS = BASE / "avatars"
NO_AVATAR = set()  # кого уже спрашивали без успеха, до перезапуска не повторяем
TOPS = {"posts": "📝 Топ по постам", "reactions": "❤️ Топ по реакциям", "messages": "💬 Топ по сообщениям"}
SECTIONS = {"overview": "Обзор", "activity": "Активность", "reactions": "Реакции",
            "topics": "Темы", "top": "Топ постов"}


def load_env():
    env = BASE / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8-sig").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                key, value = line.split("=", 1)
                os.environ.setdefault(key.strip(), value.strip().strip('"'))


class Data:
    """Всё считается при запуске."""

    def __init__(self, folder, year, exclude=()):
        self.year, self.exclude = year, set(exclude)
        channel, self.chat = stats.load_exports(folder, year)
        self.channel = stats.channel_stats(channel) if channel else None
        self.channel_id = channel and channel.get("id")
        self.channel_messages = channel["messages"] if channel else []
        self.build()

    def build(self, usernames=None):
        self.users, self.summary = {}, None
        if self.chat:
            users, summary = stats.chat_stats(self.chat, self.channel_id, self.exclude, usernames)
            if users:
                self.users, self.summary = users, summary
                for post in summary["commented"]:
                    post["post_id"] = stats.find_post(post, self.channel_messages)

    def apply_usernames(self, usernames):
        if not self.summary:
            return
        # подписи авторов в канале: меняем на юз, только если имя в чате однозначно
        names = {}
        for uid, user in self.users.items():
            names.setdefault(user["name"], []).append(uid)
        self.build(usernames)
        if self.channel:
            self.channel["authors"] = [
                (self.users[names[a][0]]["name"] if len(names.get(a, [])) == 1 else a, n)
                for a, n in self.channel["authors"]]

    def find(self, query):
        """Участник по юзу, ID или нику (можно часть ника, если она подходит только одному)."""
        query = query.strip().lower()
        bare = query.lstrip("@")
        writers = {uid: u for uid, u in self.users.items() if u["messages"]}
        for uid, user in writers.items():
            if uid == f"user{bare}" or (user["username"] or "").lower() == bare:
                return user
        for match in (lambda nick: nick == query, lambda nick: len(query) >= 3 and query in nick):
            found = [u for u in writers.values() if match(u["nick"].lower())]
            if found:
                return found[0] if len(found) == 1 else None
        return None


async def fetch_usernames(bot, chat, cache=USERNAMES):
    """Юзов в экспорте нет: спрашиваем у Telegram по ID и запоминаем в usernames.json."""
    known = json.loads(cache.read_text(encoding="utf-8-sig")) if cache.exists() else {}
    missing = [uid for uid in stats.user_ids(chat) if not known.get(uid)]
    chat_id, failed = stats.api_chat_id(chat), 0
    for uid in missing:
        for _ in range(2):
            try:
                member = await bot.get_chat_member(chat_id, int(uid[4:]))
                if member.user.username:
                    known[uid] = member.user.username
            except TelegramRetryAfter as error:
                await asyncio.sleep(error.retry_after)
                continue
            except TelegramAPIError as error:
                failed += 1
                last_error = error
            break
        await asyncio.sleep(0.05)
    if failed:
        logging.warning("Не получил юзы для %s чел. Бот добавлен в чат админом? Ошибка: %s", failed, last_error)
    cache.write_text(json.dumps(known, ensure_ascii=False, indent=1), encoding="utf-8")
    return known


USER_SECTIONS = {"main": "📋 Главное", "time": "🕒 Время", "words": "🔤 Слова",
                 "people": "👥 Общение", "reactions": "❤️ Реакции"}


async def get_avatar(bot, name, chat_ids=(), user_id=None):
    """Аватарка из папки avatars, а если там нет, из Telegram. None, если недоступна."""
    for ext in ("jpg", "jpeg", "png"):
        path = AVATARS / f"{name}.{ext}"
        if path.exists():
            return path.read_bytes()
    if name in NO_AVATAR:
        return None
    file_id = None
    try:
        if user_id:
            photos = await bot.get_user_profile_photos(user_id, limit=1)
            if photos.photos:
                file_id = photos.photos[0][-1].file_id
        for chat_id in ([user_id] if user_id and not file_id else list(chat_ids)):
            try:
                chat = await bot.get_chat(chat_id)
            except TelegramAPIError as error:
                logging.info("Аватарка %s: %s", name, error)
                continue
            if chat.photo:
                file_id = chat.photo.big_file_id
                break
        if not file_id:
            NO_AVATAR.add(name)
            return None
        data = (await bot.download(file_id)).read()
    except TelegramAPIError as error:
        logging.warning("Не получил аватарку %s: %s", name, error)
        NO_AVATAR.add(name)
        return None
    AVATARS.mkdir(exist_ok=True)
    (AVATARS / f"{name}.jpg").write_bytes(data)
    return data


def top_keyboard(active):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=("• " if key == active else "") + name, callback_data=f"top:{key}")]
        for key, name in TOPS.items()])


def top_available(data):
    """Какие топы можно показать с загруженными экспортами."""
    return [k for k in TOPS if (data.channel if k == "posts" else data.summary)]


async def build_top(bot, data, kind, username, private):
    """Картинка и подпись одного топа."""
    if kind == "posts":
        image = await asyncio.to_thread(cards.top_posts_card, data.channel["top_posts"],
                                        f"{data.channel['name']} · {data.year}")
    else:
        key = "messages" if kind == "messages" else "total_reactions"
        best = sorted(((uid, u) for uid, u in data.users.items() if u["messages"] and u[key]),
                      key=lambda item: -item[1][key])[:8]
        rows = [(u["name"], u[key], await get_avatar(bot, uid[4:], user_id=int(uid[4:]))) for uid, u in best]
        draw = cards.top_messages_card if kind == "messages" else cards.top_reactions_card
        image = await asyncio.to_thread(draw, rows, f"{data.summary['name']} · {data.year}")
    caption = texts.top_section(kind, data.channel, data.summary, data.year, username)
    if not private:
        caption = caption.replace("@", "@\u2060")  # чтобы рейтинг не пинговал всех в группе
    return BufferedInputFile(image, f"top_{kind}.png"), caption


def keyboard(sections, prefix, active, suffix=""):
    buttons = [InlineKeyboardButton(text=("• " if key == active else "") + name,
                                    callback_data=f"{prefix}:{key}{suffix}")
               for key, name in sections.items()]
    return InlineKeyboardMarkup(inline_keyboard=[buttons[:3], buttons[3:]])


async def switch(query, caption, markup):
    """Меняет раздел в том же сообщении."""
    try:
        await query.message.edit_caption(caption=caption, reply_markup=markup)
    except TelegramBadRequest as error:
        if "not modified" not in str(error):  # повторное нажатие на тот же раздел
            raise


def make_router(data, username="", admins=()):
    router = Router()
    def user_markup(uid, active):
        return keyboard(USER_SECTIONS, "me", active, f":{uid}")

    async def personal(message: Message, query=None):
        if message.chat.type != "private":
            me = await message.bot.me()
            button = InlineKeyboardButton(text="Мои итоги", url=f"https://t.me/{me.username}?start=me")
            await message.reply("Личные итоги покажу в личке, чтобы не засорять чат.",
                                reply_markup=InlineKeyboardMarkup(inline_keyboard=[[button]]))
            return
        if not data.summary:
            await message.answer("Личные итоги пока не готовы: не загружен экспорт чата.")
            return
        if query:
            # чужие итоги видят только админы из ADMIN_IDS
            if str(message.from_user.id) not in admins:
                await message.answer("Чужие итоги доступны только админу. Для этого впиши в .env "
                                     f"ADMIN_IDS={message.from_user.id} (это твой ID) и перезапусти бота.")
                return
            user = data.find(query)
            if not user:
                await message.answer("Не нашёл одного участника по такому запросу. Напиши юз, ник целиком или ID.", parse_mode=None)
                return
        else:
            user = data.users.get(f"user{message.from_user.id}")
            if not user:
                await message.answer(f"Не нашёл твоих сообщений в чате за {data.year} год.")
                return
        uid = next(key for key, value in data.users.items() if value is user)
        avatar = await get_avatar(message.bot, uid[4:], user_id=int(uid[4:]))
        image = await asyncio.to_thread(cards.user_card, user, data.year, avatar)
        await message.answer_photo(BufferedInputFile(image, "itogi.png"),
                                   caption=texts.user_section(user, data.summary, "main", data.year),
                                   reply_markup=user_markup(uid, "main"))

    @router.message(CommandStart(deep_link=True, magic=F.args == "me"))
    async def start_me(message: Message):
        await personal(message)

    @router.message(CommandStart())
    @router.message(Command("help"))
    async def start(message: Message):
        await message.answer(
            f"Привет! Я собираю итоги {data.year} года.\n\n"
            "/itogi: твои личные итоги\n"
            "/channel: подробная статистика канала\n"
            "/top: топы по постам, реакциям и сообщениям")

    @router.message(Command("itogi", "итоги"))
    async def itogi(message: Message, command: CommandObject):
        await personal(message, command.args)

    @router.message(Command("channel", "канал"))
    async def channel(message: Message):
        if not data.channel:
            await message.answer("Статистика канала пока не готова: не загружен экспорт.")
            return
        chats = [int(f"-100{data.channel['id']}")] + ([f"@{username}"] if username else [])
        avatar = await get_avatar(message.bot, "channel", chat_ids=chats)
        image = await asyncio.to_thread(cards.channel_card, data.channel, data.year, avatar)
        await message.answer_photo(
            BufferedInputFile(image, "channel.png"),
            caption=texts.channel_section(data.channel, "overview", data.year, username),
            reply_markup=keyboard(SECTIONS, "ch", "overview"))

    @router.callback_query(F.data.startswith("ch:"))
    async def section(query: CallbackQuery):
        key = query.data[3:]
        if data.channel and key in SECTIONS and isinstance(query.message, Message):
            await switch(query, texts.channel_section(data.channel, key, data.year, username),
                         keyboard(SECTIONS, "ch", key))
        await query.answer()

    @router.callback_query(F.data.startswith("me:"))
    async def user_section(query: CallbackQuery):
        _, key, uid = query.data.split(":", 2)
        # чужие итоги по кнопке, как и по команде, только админу
        allowed = uid == f"user{query.from_user.id}" or str(query.from_user.id) in admins
        user = data.users.get(uid)
        if allowed and user and user["messages"] and key in USER_SECTIONS and isinstance(query.message, Message):
            await switch(query, texts.user_section(user, data.summary, key, data.year), user_markup(uid, key))
        await query.answer()

    @router.message(Command("top", "топ"))
    async def top(message: Message):
        available = top_available(data)
        if not available:
            await message.answer("Топы пока не готовы: не загружены экспорты.")
            return
        kind = available[0]
        photo, caption = await build_top(message.bot, data, kind, username, message.chat.type == "private")
        await message.answer_photo(photo, caption=caption, reply_markup=top_keyboard(kind))

    @router.callback_query(F.data.startswith("top:"))
    async def top_switch(query: CallbackQuery):
        kind = query.data[4:]
        if not isinstance(query.message, Message) or kind not in TOPS:
            await query.answer()
            return
        if kind not in top_available(data):
            await query.answer("Для этого топа не загружен экспорт.", show_alert=True)
            return
        await query.answer()  # сразу, пока рисуется карточка
        photo, caption = await build_top(query.bot, data, kind, username, query.message.chat.type == "private")
        try:
            await query.message.edit_media(InputMediaPhoto(media=photo, caption=caption),
                                           reply_markup=top_keyboard(kind))
        except TelegramBadRequest as error:
            if "not modified" not in str(error):
                raise

    return router


async def start_health_server():
    """Render Web Service требует слушать порт из PORT. Для Background Worker PORT не задан, и сервер не нужен."""
    port = os.getenv("PORT")
    if not port:
        return
    app = web.Application()
    app.router.add_get("/", lambda request: web.Response(text="ok"))
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", int(port)).start()
    logging.info("Health-сервер на порту %s", port)


async def main():
    load_env()
    logging.basicConfig(level=logging.INFO)
    token = os.getenv("BOT_TOKEN")
    if not token:
        sys.exit("Нет BOT_TOKEN: скопируйте .env.example в .env и впишите токен от @BotFather")
    year = int(os.getenv("YEAR", "2026"))
    exclude = [x.strip() for x in os.getenv("EXCLUDE_IDS", "").split(",") if x.strip()]
    data = Data(BASE / "data", year, exclude)
    if not data.channel and not data.summary:
        sys.exit("В папке data нет подходящих экспортов за этот год")
    logging.info("Канал: %s, участников чата: %s",
                 data.channel["posts"] if data.channel else "нет", len(data.users))

    bot = Bot(token, default=DefaultBotProperties(parse_mode="HTML"))
    if data.summary:
        data.apply_usernames(await fetch_usernames(bot, data.chat))
        logging.info("С юзами: %s из %s", sum(bool(u["username"]) for u in data.users.values()), len(data.users))
    dp = Dispatcher()
    admins = {x.strip() for x in os.getenv("ADMIN_IDS", "").split(",") if x.strip()}
    dp.include_router(make_router(data, os.getenv("CHANNEL_USERNAME", "").lstrip("@"), admins))
    await bot.set_my_commands([
        BotCommand(command="itogi", description="Мои итоги года"),
        BotCommand(command="channel", description="Статистика канала"),
        BotCommand(command="top", description="Топы года"),
    ])
    await start_health_server()
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
