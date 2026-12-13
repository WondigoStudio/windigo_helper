"""Подсчёт итогов года по экспортам Telegram Desktop (result.json)."""
import json
import re
from collections import Counter, defaultdict
from datetime import date, datetime
from pathlib import Path

import titles

WORD_RE = re.compile(r"[a-zа-яёәіңғүұқөһ]+(?:-[a-zа-яёәіңғүұқөһ]+)*")
URL_RE = re.compile(r"(?:https?://|www\.|t\.me/)\S+", re.I)
TAG_RE = re.compile(r"#\w+")
# эмодзи вместе с вариациями, тоном кожи и склейкой через ZWJ
_E = "[\U0001F300-\U0001FAFF☀-➿⭐⭕]️?[\U0001F3FB-\U0001F3FF]?"
EMOJI_RE = re.compile(f"[\U0001F1E6-\U0001F1FF]{{2}}|{_E}(?:‍{_E})*")

STOPWORDS = set("""
что это как так все всё она они его еще ещё уже вот там тут для или если когда только меня тебя
мне тебе нас вас них ним ней нее неё был была было были будет буду будем есть нет даже тоже
чтобы потому очень можно надо нужно просто сейчас потом где кто чем при под над без про после
перед через между этот эта эти этого этой этом этих тот того том тем той такой такая такие
который которая которые которых свой свои своих наш наши ваш ваши мой моя мои твой твоя какой
какая какие чего кого себя быть может могу можешь хочу хочет тогда теперь здесь туда сюда
почему зачем ладно давай блин типа короче вообще кстати именно также либо ничего никто всегда
прям будто чтоли сам раз
the and for you that this with are was have not but from your they what
""".split())

MONTHS = ["январь", "февраль", "март", "апрель", "май", "июнь", "июль", "август",
          "сентябрь", "октябрь", "ноябрь", "декабрь"]
WEEKDAYS = ["понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье"]

MEDIA_NAMES = {
    "photo": "фото", "video_file": "видео", "video_message": "кружки", "voice_message": "голосовые",
    "audio_file": "музыка", "sticker": "стикеры", "animation": "гифки", "file": "файлы",
}


# ---------- чтение экспорта ----------

def load_exports(folder, year):
    """Находит в папке экспорт канала и экспорт чата, определяя тип по содержимому."""
    channel = chat = None
    for path in sorted(Path(folder).glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        kind = str(data.get("type", ""))
        data["messages"] = [m for m in data.get("messages", [])
                            if m.get("type") == "message" and m.get("date", "").startswith(str(year))]
        if kind.endswith("channel"):
            channel = data
        elif kind.endswith("group"):
            chat = data
    return channel, chat


def text_of(msg):
    text = msg.get("text", "")
    if isinstance(text, str):
        return text
    return "".join(p if isinstance(p, str) else p.get("text", "") for p in text)


def media_of(msg):
    if "photo" in msg:
        return "photo"
    if "media_type" in msg:
        return msg["media_type"]
    return "file" if "file" in msg else None


def words_of(text):
    clean = TAG_RE.sub(" ", URL_RE.sub(" ", text.lower()))
    if clean.startswith("/"):
        return []
    return WORD_RE.findall(clean)


def reactions_of(msg):
    """(обычные реакции по видам, число платных звёзд)."""
    result, stars = Counter(), 0
    for r in msg.get("reactions", []):
        if r.get("type") == "paid":
            stars += r["count"]
        else:
            result[r.get("emoji") or "кастомные"] += r["count"]
    return result, stars


def streaks(days):
    """Самая длинная серия дней подряд и самая длинная пауза."""
    days = sorted(set(days))
    if not days:
        return (0, None, None), (0, None, None)
    best, start = (1, days[0], days[0]), days[0]
    pause = (0, None, None)
    for prev, cur in zip(days, days[1:]):
        gap = (cur - prev).days
        if gap != 1:
            start = cur
            if gap - 1 > pause[0]:
                pause = (gap - 1, prev, cur)
        length = (cur - start).days + 1
        if length > best[0]:
            best = (length, start, cur)
    return best, pause


def timing(dates):
    """Разбивка по месяцам, дням недели, часам и дням."""
    dts = [datetime.fromisoformat(d) for d in dates]
    months, weekdays, hours = [0] * 12, [0] * 7, [0] * 24
    for d in dts:
        months[d.month - 1] += 1
        weekdays[d.weekday()] += 1
        hours[d.hour] += 1
    days = Counter(d.date() for d in dts)
    best, pause = streaks(days)
    return {
        "months": months, "weekdays": weekdays, "hours": hours,
        "active_days": len(days), "top_day": days.most_common(1)[0] if days else None,
        "streak": best, "pause": pause,
        "night": sum(hours[0:6]),
    }


# ---------- канал ----------

def group_posts(messages):
    """Альбом экспортируется несколькими сообщениями с одним временем: склеиваем в пост."""
    groups = []
    for m in messages:
        if groups and groups[-1][-1].get("date_unixtime") == m.get("date_unixtime"):
            groups[-1].append(m)
        else:
            groups.append([m])
    posts = []
    for g in groups:
        reactions, stars = Counter(), 0
        for m in g:
            r, s = reactions_of(m)
            reactions += r
            stars += s
        text = "\n".join(filter(None, (text_of(m) for m in g)))
        posts.append({
            "id": g[0]["id"], "date": g[0]["date"], "text": text,
            "reactions": reactions, "total": sum(reactions.values()), "stars": stars,
            "media": Counter(filter(None, map(media_of, g))),
            "album": len(g) > 1,
            "tags": {t.lower() for t in TAG_RE.findall(text)},
            "poll": next((m["poll"] for m in g if "poll" in m), None),
            "forwarded": any("forwarded_from" in m for m in g),
            "author": g[0].get("author"),
            "duration": sum(m.get("duration_seconds", 0) for m in g),
        })
    return posts


def channel_stats(channel):
    posts = group_posts(channel["messages"])
    if not posts:
        return None
    reactions, media, tags, tag_reactions = Counter(), Counter(), Counter(), Counter()
    words, emojis, domains, authors = Counter(), Counter(), Counter(), Counter()
    month_reactions, hour_reactions = [0] * 12, defaultdict(list)
    word_count = char_count = 0
    for p in posts:
        reactions += p["reactions"]
        media += p["media"]
        for tag in p["tags"]:
            tags[tag] += 1
            tag_reactions[tag] += p["total"]
        found = words_of(p["text"])
        word_count += len(found)
        char_count += len(p["text"])
        words.update(w for w in found if len(w) > 2 and w not in STOPWORDS)
        emojis.update(EMOJI_RE.findall(p["text"]))
        for url in URL_RE.findall(p["text"]):
            domains[re.sub(r"^(https?://)?(www\.)?", "", url).split("/")[0].lower()] += 1
        if p["author"]:
            authors[p["author"]] += 1
        d = datetime.fromisoformat(p["date"])
        month_reactions[d.month - 1] += p["total"]
        hour_reactions[d.hour].append(p["total"])

    # лучший час считаем только там, где постов достаточно, чтобы среднее что-то значило
    enough = {h: sum(v) / len(v) for h, v in hour_reactions.items() if len(v) >= 10}
    polls = [p for p in posts if p["poll"]]
    return {
        "name": channel.get("name", "Канал"), "id": channel.get("id"),
        "posts": len(posts), "messages": len(channel["messages"]),
        "albums": sum(p["album"] for p in posts),
        "forwarded": sum(p["forwarded"] for p in posts),
        "media": media, "duration": sum(p["duration"] for p in posts),
        "text_posts": sum(1 for p in posts if p["text"] and not p["media"]),
        "words": word_count, "chars": char_count,
        "top_words": words.most_common(15), "top_emojis": emojis.most_common(10),
        "domains": domains.most_common(8), "authors": authors.most_common(8),
        "tags": [(t, n, tag_reactions[t] / n) for t, n in tags.most_common(12)],
        "reactions": reactions, "total_reactions": sum(reactions.values()),
        "stars": sum(p["stars"] for p in posts),
        "reacted_posts": sum(p["total"] > 0 for p in posts),
        "month_reactions": month_reactions,
        "best_hour": max(enough.items(), key=lambda x: x[1]) if enough else None,
        "top_posts": sorted(posts, key=lambda p: -p["total"])[:10],
        "longest": max(posts, key=lambda p: len(p["text"])),
        "first": posts[0], "last": posts[-1],
        "polls": len(polls),
        "poll_votes": sum(p["poll"].get("total_voters", 0) for p in polls),
        "top_poll": max(polls, key=lambda p: p["poll"].get("total_voters", 0))["poll"] if polls else None,
        **timing([p["date"] for p in posts]),
    }


# ---------- участники чата ----------

def user_ids(chat):
    """ID всех, кто писал в чат или виден среди поставивших реакции."""
    ids = set()
    for m in chat["messages"]:
        ids.add(str(m.get("from_id", "")))
        for r in m.get("reactions", []):
            ids.update(str(who.get("from_id", "")) for who in r.get("recent", []))
    return sorted(i for i in ids if i.startswith("user"))


def api_chat_id(chat):
    """ID чата из экспорта в том виде, в каком его ждёт Bot API."""
    return int(f"-100{chat['id']}") if chat["type"].endswith("supergroup") else -int(chat["id"])

def chat_stats(chat, channel_id=None, exclude=(), usernames=None):
    """Статистика каждого участника и чата в целом."""
    messages = chat["messages"]
    by_id = {m["id"]: m for m in messages}

    def is_user(m):
        uid = str(m.get("from_id", ""))
        return uid.startswith("user") and uid[4:] not in exclude

    users = {}

    def user(uid, name):
        if uid not in users:
            users[uid] = {
                "name": name or "Без имени", "messages": 0, "words": 0, "chars": 0,
                "dates": [], "top_words": Counter(), "emojis": Counter(), "stickers": Counter(),
                "media": Counter(), "duration": 0, "replies_to": Counter(), "replies_from": Counter(),
                "replies_sent": 0, "replies_got": 0, "reactions": Counter(), "given": Counter(),
                "questions": 0, "links": 0, "forwarded": 0,
                "longest": None, "best": None, "first": None,
            }
        return users[uid]

    for m in messages:
        # кто ставил реакции: экспорт перечисляет не всех, поэтому это нижняя граница
        for r in m.get("reactions", []):
            for who in r.get("recent", []):
                uid = str(who.get("from_id", ""))
                if uid.startswith("user") and uid[4:] not in exclude and r.get("type") != "paid":
                    user(uid, who.get("from"))["given"][r.get("emoji") or "кастомные"] += 1
        if not is_user(m):
            continue
        uid = m["from_id"]
        u = user(uid, m.get("from"))
        u["name"] = m.get("from") or u["name"]
        text = text_of(m)
        found = words_of(text)
        u["messages"] += 1
        u["words"] += len(found)
        u["chars"] += len(text)
        u["dates"].append(m["date"])
        u["top_words"].update(w for w in found if len(w) > 2 and w not in STOPWORDS)
        u["emojis"].update(EMOJI_RE.findall(text))
        kind = media_of(m)
        if kind:
            u["media"][kind] += 1
        if kind == "sticker" and m.get("sticker_emoji"):
            u["stickers"][m["sticker_emoji"]] += 1
        if kind in ("voice_message", "video_message"):
            u["duration"] += m.get("duration_seconds", 0)
        u["questions"] += "?" in URL_RE.sub("", text)
        u["links"] += bool(URL_RE.search(text))
        u["forwarded"] += "forwarded_from" in m
        if u["first"] is None:
            u["first"] = {"date": m["date"], "text": text, "id": m["id"]}
        if text and (u["longest"] is None or len(text) > len(u["longest"]["text"])):
            u["longest"] = {"date": m["date"], "text": text, "id": m["id"]}
        reactions, _ = reactions_of(m)
        u["reactions"] += reactions
        total = sum(reactions.values())
        if total and (u["best"] is None or total > u["best"]["total"]):
            u["best"] = {"date": m["date"], "text": text, "id": m["id"], "total": total}
        parent = by_id.get(m.get("reply_to_message_id"))
        if parent and is_user(parent) and parent["from_id"] != uid:
            other = user(parent["from_id"], parent.get("from"))
            u["replies_sent"] += 1
            u["replies_to"][parent["from_id"]] += 1
            other["replies_got"] += 1
            other["replies_from"][uid] += 1

    for u in users.values():
        u.update(timing(u.pop("dates")))
        u["total_reactions"] = sum(u["reactions"].values())

    # где юз известен, показываем его вместо ника; ник остаётся для поиска
    for uid, u in users.items():
        u["nick"] = u["name"]
        u["username"] = (usernames or {}).get(uid)
        if u["username"]:
            u["name"] = "@" + u["username"]

    writers = {k: u for k, u in users.items() if u["messages"]}
    ranks = {}
    for key in ("messages", "words", "total_reactions", "replies_got", "active_days"):
        ordered = sorted(writers, key=lambda k: -writers[k][key])
        ranks[key] = {k: i + 1 for i, k in enumerate(ordered)}
    total = sum(u["messages"] for u in writers.values())
    for k, u in writers.items():
        u["rank"] = {key: ranks[key][k] for key in ranks}
        u["share"] = 100 * u["messages"] / total
        u["replies_to"] = [(users[i]["name"], n) for i, n in u["replies_to"].most_common(3)]
        u["replies_from"] = [(users[i]["name"], n) for i, n in u["replies_from"].most_common(3)]
    comment_streaks(writers, messages, by_id, channel_id)
    titles.assign(writers)

    summary = {
        "name": chat.get("name", "Чат"), "messages": total, "users": len(writers),
        "words": sum(u["words"] for u in writers.values()),
        **timing([m["date"] for m in messages if is_user(m)]),
    }
    for key in ("messages", "total_reactions", "replies_got"):
        summary["top_" + key] = [(u["name"], u[key]) for u in
                                 sorted(writers.values(), key=lambda u: -u[key])[:10] if u[key]]
    summary["commented"] = top_commented(messages, by_id, channel_id, is_user)
    return writers, summary


def find_post(copy, channel_messages):
    """ID поста в канале по его копии в чате: тот же текст, копия появляется чуть позже."""
    limit = 86400 if copy["text"] else 10  # без текста сверяем только по времени
    found = [(copy["unixtime"] - int(m["date_unixtime"]), m["id"]) for m in channel_messages
             if text_of(m) == copy["text"] and 0 <= copy["unixtime"] - int(m["date_unixtime"]) <= limit]
    return min(found)[1] if found else None


def post_of(msg, by_id, source):
    """Копия поста канала, под которой написано сообщение (по цепочке ответов), или None."""
    seen = set()
    while msg.get("reply_to_message_id") in by_id and msg["id"] not in seen:
        seen.add(msg["id"])
        msg = by_id[msg["reply_to_message_id"]]
    return msg if msg.get("forwarded_from_id") == source else None


def post_streak(post_days, user_days):
    """Серия по дням с постами: дни без постов её не прерывают."""
    best, run = (0, None, None), []
    for current in post_days:
        run = run + [current] if current in user_days else []
        if len(run) > best[0]:
            best = (len(run), run[0], run[-1])
    return best


def comment_streaks(writers, messages, by_id, channel_id):
    source = f"channel{channel_id}"
    post_days = sorted({date.fromisoformat(m["date"][:10]) for m in messages
                        if m.get("forwarded_from_id") == source})
    if not channel_id or not post_days:
        return
    days, counts = defaultdict(set), Counter()
    for m in messages:
        uid = m.get("from_id")
        if uid in writers:
            post = post_of(m, by_id, source)
            if post:
                days[uid].add(date.fromisoformat(post["date"][:10]))
                counts[uid] += 1
    for uid, u in writers.items():
        u["streak"] = post_streak(post_days, days[uid])
        u["comments"] = counts[uid]
        u["commented_days"] = len(days[uid])
        u["post_days_total"] = len(post_days)


def top_commented(messages, by_id, channel_id, is_user):
    """Самые обсуждаемые посты: считаем ветки ответов под копиями постов канала в чате."""
    if not channel_id:
        return []
    source = f"channel{channel_id}"
    counts = Counter()
    for m in messages:
        if not is_user(m):
            continue
        post = post_of(m, by_id, source)
        if post:
            counts[post["id"]] += 1
    return [{"chat_id": i, "unixtime": int(by_id[i]["date_unixtime"]),
             "text": text_of(by_id[i]), "date": by_id[i]["date"], "count": n}
            for i, n in counts.most_common(5)]
