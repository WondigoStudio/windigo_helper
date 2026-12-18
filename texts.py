"""Тексты бота (HTML-разметка Telegram). Каждый раздел помещается в подпись к карточке."""
import re
from datetime import datetime
from html import escape, unescape

from stats import MEDIA_NAMES, MONTHS, WEEKDAYS

CAPTION_LIMIT = 1024
MEDALS = ["🥇", "🥈", "🥉"]


def num(n):
    return f"{n:,}".replace(",", " ")


def day(value):
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    return value.strftime("%d.%m")


def cut(text, limit):
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def short(text, limit=48):
    return escape(cut(text, limit)) if text.strip() else "без текста"


def visible(html):
    """Длина так, как её считает Telegram: без тегов, в единицах UTF-16."""
    return len(unescape(re.sub(r"<[^>]+>", "", html)).encode("utf-16-le")) // 2


def fit(blocks, limit=CAPTION_LIMIT):
    """Склеивает блоки; если не влезают, отбрасывает последние."""
    blocks = [b for b in blocks if b]
    while len(blocks) > 1 and visible("\n\n".join(blocks)) > limit:
        blocks.pop()
    return "\n\n".join(blocks)


def block(title, lines):
    lines = [line for line in lines if line]
    return f"<b>{title}</b>\n<blockquote>" + "\n".join(lines) + "</blockquote>" if lines else ""


def inline(items, count, name_limit=18):
    return "  ".join(f"{escape(cut(k, name_limit))} <b>{num(v)}</b>" for k, v in items[:count])


def board(items, count=3, name_limit=22):
    return [f"{MEDALS[i] if i < 3 else f'{i + 1}.'} {escape(cut(name, name_limit))} · <b>{num(n)}</b>"
            for i, (name, n) in enumerate(items[:count])]


def row(label, value):
    """Строка «подпись: значение», пустая если значения нет."""
    if not value:
        return ""
    return f"{label}: <b>{num(value) if isinstance(value, int) else value}</b>"


def media_lines(media):
    items = [f"{MEDIA_NAMES.get(k, k)} <b>{num(v)}</b>" for k, v in media.most_common(6)]
    return ["  ".join(items[i:i + 3]) for i in range(0, len(items), 3)]


def duration(seconds):
    if not seconds:
        return ""
    h, rest = divmod(int(seconds), 3600)
    m, s = divmod(rest, 60)
    return f"{h} ч {m} мин" if h else f"{m} мин {s} с"


def streak_lines(s):
    best, pause = s["streak"], s["pause"]
    return [
        f"🔥 Серия: <b>{best[0]}</b> дн. подряд ({day(best[1])}–{day(best[2])})" if best[1] else "",
        f"💤 Пауза: <b>{pause[0]}</b> дн. ({day(pause[1])}–{day(pause[2])})" if pause[0] else "",
    ]


def time_block(s):
    month = max(range(12), key=s["months"].__getitem__)
    weekday = max(range(7), key=s["weekdays"].__getitem__)
    hour = max(range(24), key=s["hours"].__getitem__)
    top_day = s["top_day"]
    return block("🕒 Любимое время", [
        f"Месяц: <b>{MONTHS[month]}</b> ({num(s['months'][month])})",
        f"День недели: <b>{WEEKDAYS[weekday]}</b>",
        f"Час: <b>{hour:02d}:00</b>",
        f"Рекорд за день: <b>{num(top_day[1])}</b> ({day(top_day[0])})",
        row("🌙 Ночью, 00–06", s["night"]),
    ])


# ---------- канал ----------

def link(post, username, limit=48, channel_id=None):
    """Ссылка на пост. Без юзернейма канала ведёт через t.me/c/ (открывается у подписчиков)."""
    label = short(post["text"], limit)
    base = username or (f"c/{channel_id}" if channel_id else "")
    post_id = post["post_id"] if "post_id" in post else post.get("id")
    return f'<a href="https://t.me/{base}/{post_id}">{label}</a>' if base and post_id else label


def channel_section(c, section, year, username=""):
    head = f"🎄 <b>{escape(cut(c['name'], 40))} · {year}</b>"
    if section == "overview":
        blocks = [
            block("📝 Контент", [
                f"Постов: <b>{num(c['posts'])}</b>, из них альбомов {num(c['albums'])}",
                f"Слов: <b>{num(c['words'])}</b>",
                row("Репостов", c["forwarded"]),
                f"Опросов: <b>{c['polls']}</b>, голосов {num(c['poll_votes'])}" if c["polls"] else "",
            ]),
            block("🖼 Медиа", media_lines(c["media"]) + [row("⏱ Видео и аудио", duration(c["duration"]))]),
            block("📌 Вехи", [
                f"Первый, {day(c['first']['date'])}: {link(c['first'], username, 40, c['id'])}",
                f"Последний, {day(c['last']['date'])}: {link(c['last'], username, 40, c['id'])}",
                f"Самый длинный: {link(c['longest'], username, 40, c['id'])}",
            ]),
        ]
    elif section == "activity":
        months = [f"{MONTHS[i]}: <b>{num(n)}</b> · реакций {num(c['month_reactions'][i])}"
                  for i, n in enumerate(c["months"]) if n]
        blocks = [
            block("⚡️ Ритм", [f"Дней с постами: <b>{c['active_days']}</b>"] + streak_lines(c)),
            time_block(c),
            block("🗓 По месяцам, посты", months),
        ]
    elif section == "reactions":
        best = c["best_hour"]
        blocks = [
            block("❤️ Реакции", [
                f"Всего: <b>{num(c['total_reactions'])}</b>",
                f"В среднем на пост: <b>{c['total_reactions'] / c['posts']:.1f}</b>",
                row("Постов с реакциями", c["reacted_posts"]),
                row("⭐️ Платных звёзд", c["stars"]),
                f"Лучший час: <b>{best[0]:02d}:00</b> (в среднем {best[1]:.1f})" if best else "",
            ]),
            block("🏆 Какие чаще", board(c["reactions"].most_common(), 6)),
        ]
    elif section == "topics":
        blocks = [
            block("🏷 Хэштеги", [f"{escape(cut(t, 20))}: <b>{n}</b> · ❤️ {avg:.1f} в среднем"
                                for t, n, avg in c["tags"][:7]]),
            block("💬 Частые слова", [inline(c["top_words"], 10)]),
            block("😀 Эмодзи", [inline(c["top_emojis"], 8)]),
        ]
    else:  # top
        blocks = [block("🏆 Топ постов по реакциям", [
            f"{MEDALS[i] if i < 3 else f'{i + 1}.'} <b>{p['total']}</b> · {day(p['date'])} · "
            f"{link(p, username, 36, c['id'])}" for i, p in enumerate(c["top_posts"])])]
    return fit([head] + blocks)


# ---------- участник и чат ----------

def user_streak_lines(u):
    if "post_days_total" not in u:  # нет экспорта канала: остаётся обычная серия по календарю
        return streak_lines(u)
    best, pause = u["streak"], u["pause"]
    return [
        f"💬 Под постами: <b>{num(u['comments'])}</b> сообщ.",
        f"📅 Дней с постами, где ты писал: <b>{u['commented_days']}</b> из {u['post_days_total']}",
        f"🔥 Серия под постами: <b>{best[0]}</b> ({day(best[1])}–{day(best[2])})" if best[1] else "",
        f"💤 Пауза в чате: <b>{pause[0]}</b> дн. ({day(pause[1])}–{day(pause[2])})" if pause[0] else "",
    ]

def user_section(u, summary, section, year):
    head = f"❄️ <b>{escape(cut(u['name'], 40))}, твой {year}</b>"
    users = summary["users"]
    if section == "main":
        blocks = [
            block("🏅 Твои титулы", [f"{t['emoji']} <b>{t['name']}</b> · {num(t['value'])} {t['label']}"
                                    for t in u["titles"][:4]]),
            block("💬 Сообщения", [
                f"<b>{num(u['messages'])}</b> · это {u['share']:.1f}% чата",
                f"🏅 <b>{u['rank']['messages']}</b> место из {users}",
                f"Слов: <b>{num(u['words'])}</b> ({u['words'] / u['messages']:.1f} на сообщение)",
                f"Знаков: <b>{num(u['chars'])}</b>",
                row("Вопросов", u["questions"]),
                row("Со ссылками", u["links"]),
                row("Пересылок", u["forwarded"]),
            ]),
            block("⚡️ Активность", [f"Дней с сообщениями: <b>{u['active_days']}</b>"] + user_streak_lines(u)),
            block("🖼 Медиа", media_lines(u["media"])
                  + [row("🎙 Наговорено", duration(u["duration"]))]) if u["media"] else "",
        ]
    elif section == "time":
        blocks = [
            time_block(u),
            block("🗓 По месяцам", [f"{MONTHS[i]}: <b>{num(n)}</b>" for i, n in enumerate(u["months"]) if n]),
        ]
    elif section == "words":
        first, longest = u["first"], u["longest"]
        blocks = [
            block("🔤 Любимые слова", [inline(u["top_words"].most_common(), 12)]),
            block("😀 Эмодзи", [inline(u["emojis"].most_common(), 8)]),
            block("🎭 Стикеры", [inline(u["stickers"].most_common(), 5)]),
            block(f"🐣 Первое в году, {day(first['date'])}", [short(first["text"], 120)]),
            block(f"📜 Самое длинное, знаков {num(len(longest['text']))}",
                  [short(longest["text"], 120)]) if longest else "",
        ]
    elif section == "people":
        blocks = [
            block("➡️ Ты отвечаешь", [f"Всего ответов: <b>{num(u['replies_sent'])}</b>"] + board(u["replies_to"])),
            block("⬅️ Отвечают тебе", [
                f"Всего: <b>{num(u['replies_got'])}</b> · {u['rank']['replies_got']} место"]
                + board(u["replies_from"])),
        ]
    else:  # reactions
        best = u["best"]
        blocks = [
            block("❤️ Получено", [
                f"<b>{num(u['total_reactions'])}</b> · {u['rank']['total_reactions']} место",
                inline(u["reactions"].most_common(), 6)]),
            block("👍 Поставлено, не меньше", [
                f"<b>{num(sum(u['given'].values()))}</b>", inline(u["given"].most_common(), 6)]),
            block(f"🌟 Любимое чатом, реакций {best['total']}", [short(best["text"], 160)]) if best else "",
        ]
    return fit([head] + blocks)


def top_section(kind, channel, summary, year, username=""):
    """Подпись к карточке топа: posts, reactions или messages."""
    if kind == "posts":
        blocks = [
            f"📝 <b>Топ по постам · {year}</b>",
            block("❤️ Больше всего реакций", [
                f"{MEDALS[i] if i < 3 else f'{i + 1}.'} <b>{p['total']}</b> · {day(p['date'])} · "
                f"{link(p, username, 34, channel['id'])}" for i, p in enumerate(channel["top_posts"][:5])]),
            block("🔥 Самые обсуждаемые", [
                f"<b>{p['count']}</b> комм. · {day(p['date'])} · "
                f"{link(p, username, 34, channel and channel['id'])}"
                for p in summary["commented"]]) if summary else "",
        ]
    elif kind == "reactions":
        blocks = [
            f"❤️ <b>Топ по реакциям · {year}</b>",
            block("Кто получил больше всех", board(summary["top_total_reactions"], 10)),
        ]
    else:
        blocks = [
            f"💬 <b>Топ по сообщениям · {year}</b>\n"
            f"Сообщений {num(summary['messages'])} · участников {summary['users']} · слов {num(summary['words'])}",
            block("Кто больше всех пишет", board(summary["top_messages"], 10)),
            block("↩️ Кому чаще отвечают", board(summary["top_replies_got"], 5)),
        ]
    return fit(blocks)


def post_caption(channel, summary, year, username, bot_username):
    """Подпись к посту-альбому с итогами для канала. Ссылка на бота в конце остаётся всегда."""
    facts = []
    if channel:
        facts += [f"📝 Постов: <b>{num(channel['posts'])}</b> · ❤️ реакций: <b>{num(channel['total_reactions'])}</b>",
                  f"🔥 Рекорд серии: <b>{channel['streak'][0]}</b> дн. подряд"]
    if summary:
        facts.append(f"💬 В чате: <b>{num(summary['messages'])}</b> сообщ. · {summary['users']} участников")
    title = f"{escape(cut(channel['name'], 40))} · итоги {year}" if channel else f"Итоги {year}"
    head = f"🎄 <b>{title}</b>" + ("\n<blockquote>" + "\n".join(facts) + "</blockquote>" if facts else "")
    blocks = [head]
    if channel:
        blocks.append(block("🏆 Лучшие посты", [
            f"{MEDALS[i]} <b>{p['total']}</b> · {link(p, username, 30, channel['id'])}"
            for i, p in enumerate(channel["top_posts"][:3])]))
    if summary:
        blocks.append(block("💬 Больше всех пишут", board(summary["top_messages"], 3)))
        blocks.append(block("❤️ Больше всех реакций получили", board(summary["top_total_reactions"], 3)))
    footer = (f'👤 <b>Твои личные итоги</b>: <a href="https://t.me/{bot_username}?start=me">открыть в боте</a>\n'
              f"Нажми Start и получишь свою карточку за {year} год ❄️")
    return fit(blocks, CAPTION_LIMIT - visible(footer) - 2) + "\n\n" + footer
