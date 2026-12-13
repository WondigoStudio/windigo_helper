"""Титулы года. Каждый участник получает хотя бы один.

Королевский титул достаётся лидеру по количеству. Остальные получают обычный, если по доле
таких сообщений входят в верхнюю четверть. У кого не вышло ничего, получает свой самый сильный.
"""

# ключ: (эмодзи, титул лидера, титул остальных, минимум для выдачи,
#        сколько у человека, из скольких считать долю, подпись)
TITLES = {
    "soul": ("💛", "Душа чата", "Свой человек", 10,
             lambda u: u["replies_got"], lambda u: u["messages"], ('ответ получен', 'ответа получено', 'ответов получено')),
    "night": ("🦉", "Ночная сова", "Полуночник", 10,
              lambda u: u["night"], lambda u: u["messages"], ('сообщение ночью', 'сообщения ночью', 'сообщений ночью')),
    "gifs": ("🎞", "Король гифок", "Мастер гифок", 5,
             lambda u: u["media"]["animation"], lambda u: u["messages"], ('гифка', 'гифки', 'гифок')),
    "asker": ("❓", "Главный спрашиватель", "Почемучка", 10,
              lambda u: u["questions"], lambda u: u["messages"], ('вопрос', 'вопроса', 'вопросов')),
    "stickers": ("🎭", "Повелитель стикеров", "Стикерный маг", 5,
                 lambda u: u["media"]["sticker"], lambda u: u["messages"], ('стикер', 'стикера', 'стикеров')),
    "photos": ("📸", "Главный фотограф", "Фотограф", 5,
               lambda u: u["media"]["photo"], lambda u: u["messages"], ('фото', 'фото', 'фото')),
    "voice": ("🎙", "Голос чата", "Любитель голосовых", 3,
              lambda u: u["media"]["voice_message"] + u["media"]["video_message"],
              lambda u: u["messages"], ('голосовое или кружок', 'голосовых и кружка', 'голосовых и кружков')),
    "writer": ("✍️", "Летописец", "Рассказчик", 200,
               lambda u: u["words"], lambda u: u["messages"], ('слово', 'слова', 'слов')),
    "heart": ("🫶", "Щедрое сердце", "Добрая душа", 10,
              lambda u: sum(u["given"].values()), lambda u: u["messages"], ('реакция поставлена', 'реакции поставлено', 'реакций поставлено')),
    "star": ("⭐️", "Звезда реакций", "Любимец публики", 10,
             lambda u: u["total_reactions"], lambda u: u["messages"], ('реакция получена', 'реакции получено', 'реакций получено')),
    "early": ("🌅", "Ранняя пташка", "Жаворонок", 10,
              lambda u: sum(u["hours"][6:10]), lambda u: u["messages"], ('сообщение утром', 'сообщения утром', 'сообщений утром')),
    "streak": ("🔥", "Железная серия", "Постоянный гость", 5,
               lambda u: u["streak"][0], lambda u: 1, ('пост-день подряд', 'пост-дня подряд', 'пост-дней подряд')),
}
TOP_SHARE = 0.75
FEW_MESSAGES = 10  # меньше этого доли ничего не значат


def plural(n, forms):
    if n % 10 == 1 and n % 100 != 11:
        return forms[0]
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return forms[1]
    return forms[2]


def assign(writers):
    """Добавляет каждому участнику список u["titles"], самые почётные первыми."""
    for u in writers.values():
        u["titles"] = []
    strength = {uid: {} for uid in writers}  # место по доле: 1.0 у самого высокого
    champions = {}
    for key, (_, _, _, minimum, count, base, _) in TITLES.items():
        rates = {uid: count(u) / base(u) for uid, u in writers.items() if count(u) > 0}
        for uid, rate in rates.items():
            strength[uid][key] = sum(other <= rate for other in rates.values()) / len(rates)
        eligible = [uid for uid, u in writers.items() if count(u) >= minimum]
        if eligible:
            champions[key] = max(eligible, key=lambda uid: count(writers[uid]))

    for uid, u in writers.items():
        def title(key, royal):
            emoji, king, common, _, count, _, label = TITLES[key]
            return {"emoji": emoji, "name": king if royal else common, "royal": royal,
                    "value": count(u), "label": plural(count(u), label)}

        royal = [key for key, winner in champions.items() if winner == uid]
        usual = sorted((key for key, s in strength[uid].items()
                        if key not in royal and s >= TOP_SHARE and TITLES[key][4](u) >= TITLES[key][3]),
                       key=lambda key: -strength[uid][key])
        u["titles"] = [title(k, True) for k in royal] + [title(k, False) for k in usual]
        if not u["titles"]:
            # порогов не набрал: берём то, что выделяет сильнее всего
            found = [k for k in strength[uid] if TITLES[k][4](u) >= 3 and u["messages"] >= FEW_MESSAGES]
            if found:
                u["titles"] = [title(max(found, key=strength[uid].get), False)]
            else:
                u["titles"] = [{"emoji": "👀", "name": "Тайный наблюдатель", "royal": False,
                                "value": u["messages"],
                                "label": plural(u["messages"], ("сообщение", "сообщения", "сообщений")) + " за год"}]
