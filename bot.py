"""Бот «Итоги года»: python bot.py"""
import asyncio
import json
import logging
import os
import sys
from html import escape
from pathlib import Path

from aiohttp import web
from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest, TelegramRetryAfter
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import (BotCommand, BotCommandScopeChat, BufferedInputFile, CallbackQuery, InlineKeyboardButton,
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


async def channel_image(bot, data, username):
    """PNG-карточка канала."""
    chats = [int(f"-100{data.channel['id']}")] + ([f"@{username}"] if username else [])
    avatar = await get_avatar(bot, "channel", chat_ids=chats)
    return await asyncio.to_thread(cards.channel_card, data.channel, data.year, avatar)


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

    async def to_private(message: Message, deep, button_text, text):
        """В группе кнопки разделов меняли бы одно сообщение у всех, поэтому зовём в личку. True, если мы уже в личке."""
        if message.chat.type == "private":
            return True
        me = await message.bot.me()
        button = InlineKeyboardButton(text=button_text, url=f"https://t.me/{me.username}?start={deep}")
        await message.reply(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=[[button]]))
        return False

    async def personal(message: Message, query=None):
        if not await to_private(message, "me", "Мои итоги", "Личные итоги покажу в личке, чтобы не засорять чат."):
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

    @router.message(CommandStart(deep_link=True, magic=F.args == "channel"))
    async def start_channel(message: Message):
        await channel(message)

    @router.message(CommandStart(deep_link=True, magic=F.args == "top"))
    async def start_top(message: Message):
        await top(message)

    @router.message(CommandStart())
    @router.message(Command("help"))
    async def start(message: Message):
        text = (f"Привет! Я собираю итоги {data.year} года.\n\n"
                "/itogi: твои личные итоги\n"
                "/channel: подробная статистика канала\n"
                "/top: топы по постам, реакциям и сообщениям")
        if str(message.from_user.id) in admins:
            text += "\n\nДля админа:\n/post: пост с итогами для канала (превью и кнопка публикации)"
        await message.answer(text)

    @router.message(Command("itogi", "итоги"))
    async def itogi(message: Message, command: CommandObject):
        await personal(message, command.args)

    async def admin_private(message: Message):
        """/post: только админ и только в личке."""
        if str(message.from_user.id) not in admins:
            if message.chat.type == "private":
                await message.answer("Эта команда только для админа. Свои итоги: /itogi")
            return False
        if message.chat.type != "private":
            await message.reply("Эта команда работает только в личке с ботом.")
            return False
        return True

    @router.message(Command("channel", "канал"))
    async def channel(message: Message):
        if not await to_private(message, "channel", "Статистика канала",
                                "Статистику канала покажу в личке, чтобы не засорять чат."):
            return
        if not data.channel:
            await message.answer("Статистика канала пока не готова: не загружен экспорт.")
            return
        image = await channel_image(message.bot, data, username)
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
        if not await to_private(message, "top", "Топы года", "Топы покажу в личке, чтобы не засорять чат."):
            return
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

    # ---------- пост для канала: один альбом, превью и публикация по кнопке ----------
    pending = {}  # ID админа -> (картинки, подпись) ровно того, что показано в превью

    def post_targets():
        env = os.getenv("POST_CHAT_ID", "").strip()
        if env:
            return [int(env) if env.lstrip("-").isdigit() else env]
        return ([int(f"-100{data.channel['id']}")] if data.channel else []) + ([f"@{username}"] if username else [])

    async def send_post(bot, chat_id, images, caption):
        files = [BufferedInputFile(img, f"itogi_{i + 1}.png") for i, img in enumerate(images)]
        if len(files) == 1:
            return [await bot.send_photo(chat_id, files[0], caption=caption)]
        # подпись у первой картинки: Telegram показывает её как подпись ко всему альбому
        return await bot.send_media_group(chat_id, [
            InputMediaPhoto(media=f, caption=caption if i == 0 else None) for i, f in enumerate(files)])

    @router.message(Command("post", "пост"))
    async def post(message: Message):
        if not await admin_private(message):
            return
        if not (data.channel or data.summary):
            await message.answer("Нечего публиковать: не загружены экспорты.")
            return
        wait = await message.answer("Собираю пост, пара секунд…")
        bot = message.bot
        images = []
        if data.channel:
            images.append(await channel_image(bot, data, username))
        for kind in top_available(data):
            photo, _ = await build_top(bot, data, kind, username, False)
            images.append(photo.data)
        me = await bot.me()
        # звёздочка-невидимка после @, чтобы подпись в канале никого не пинговала
        caption = texts.post_caption(data.channel, data.summary, data.year, username,
                                     me.username).replace("@", "@\u2060")
        pending[message.from_user.id] = (images, caption)
        await send_post(bot, message.chat.id, images, caption)
        await wait.delete()
        markup = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="📣 Опубликовать в канал", callback_data="post:go"),
            InlineKeyboardButton(text="Отмена", callback_data="post:no")]])
        await message.answer("Так пост будет выглядеть в канале. Публикуем?", reply_markup=markup)

    @router.callback_query(F.data.startswith("post:"))
    async def post_confirm(query: CallbackQuery):
        if str(query.from_user.id) not in admins:
            await query.answer("Только для админа", show_alert=True)
            return
        if not isinstance(query.message, Message):
            await query.answer()
            return
        if query.data == "post:no":
            pending.pop(query.from_user.id, None)
            await query.message.edit_text("Отменено. Новый пост: /post")
            await query.answer()
            return
        ready = pending.pop(query.from_user.id, None)  # сразу убираем: второй клик не опубликует дубль
        if not ready:
            await query.answer("Превью устарело, вызови /post заново.", show_alert=True)
            return
        await query.answer()
        sent, error = None, None
        for chat_id in post_targets():
            try:
                sent = await send_post(query.bot, chat_id, *ready)
                break
            except TelegramAPIError as err:
                error = err
        if not sent:
            pending[query.from_user.id] = ready  # можно нажать ещё раз после исправления
            reason = escape(str(error)) if error else "не задан канал: впишите POST_CHAT_ID или CHANNEL_USERNAME в .env"
            await query.message.edit_text(
                f"Не получилось опубликовать: {reason}\n\nБот должен быть админом канала с правом "
                "публиковать сообщения.", reply_markup=query.message.reply_markup)
            return
        where = f' <a href="https://t.me/{username}/{sent[0].message_id}">Открыть пост</a>' if username else ""
        await query.message.edit_text("✅ Опубликовано." + where, disable_web_page_preview=True)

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
    everyone = [
        BotCommand(command="itogi", description="Мои итоги года"),
        BotCommand(command="channel", description="Статистика канала"),
        BotCommand(command="top", description="Топы года"),
    ]
    await bot.set_my_commands(everyone)
    for admin in admins:  # админам в меню добавляем /post
        try:
            await bot.set_my_commands(everyone + [BotCommand(command="post", description="Пост с итогами для канала")],
                                      scope=BotCommandScopeChat(chat_id=int(admin)))
        except (TelegramAPIError, ValueError) as error:
            logging.warning("Меню команд для админа %s не задано: %s", admin, error)
    await start_health_server()
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
