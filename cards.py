"""PNG-карточки с итогами."""
import io
import math
import os
import random
import unicodedata

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

from stats import EMOJI_RE

W, H = 1080, 1350
WHITE, SOFT, GREY = (255, 255, 255), (205, 212, 232), (139, 148, 178)
PANEL, LINE = (255, 255, 255, 16), (255, 255, 255, 30)
GOLD = (255, 205, 92)

THEMES = {
    "channel": {"top": (13, 18, 38), "bottom": (30, 20, 62), "a": (82, 196, 255), "b": (155, 108, 255)},
    "user": {"top": (24, 15, 38), "bottom": (52, 20, 52), "a": (255, 163, 82), "b": (255, 92, 156)},
}

NEW_YEAR_THEMES = {
    "channel": {"top": (7, 26, 40), "bottom": (10, 58, 52), "a": (112, 235, 196), "b": (80, 178, 255)},
    "user": {"top": (42, 8, 22), "bottom": (88, 16, 34), "a": (255, 196, 110), "b": (255, 82, 96)},
}
BULBS = [(255, 84, 84), (255, 205, 92), (96, 226, 140), (92, 180, 255)]


def new_year():
    return os.getenv("CARD_STYLE", "newyear").strip().lower() != "classic"


def layer():
    """Прозрачный слой в двойном размере: после уменьшения края получаются гладкими."""
    im = Image.new("RGBA", (W * 2, H * 2), (0, 0, 0, 0))
    return im, ImageDraw.Draw(im)


def merge(im, top):
    top = top.resize((W, H), Image.Resampling.LANCZOS)
    im.paste(top, (0, 0), top)


def snowflake(d, x, y, r, alpha):
    colour, width = (255, 255, 255, alpha), max(int(r / 7), 2)
    for k in range(6):
        angle = math.pi / 3 * k
        dx, dy = math.cos(angle), math.sin(angle)
        d.line((x, y, x + dx * r, y + dy * r), fill=colour, width=width)
        bx, by = x + dx * r * 0.6, y + dy * r * 0.6
        for side in (-0.8, 0.8):
            d.line((bx, by, bx + math.cos(angle + side) * r * 0.35, by + math.sin(angle + side) * r * 0.35),
                   fill=colour, width=width)


def snowfall(im):
    """Снег за панелями. Зерно постоянное, чтобы карточка не менялась от раза к разу."""
    top, d = layer()
    rnd = random.Random(2027)
    for _ in range(260):
        x, y, r = rnd.randrange(W * 2), rnd.randrange(H * 2), rnd.choice((2, 3, 4, 6))
        d.ellipse((x - r, y - r, x + r, y + r), fill=(255, 255, 255, rnd.randrange(50, 170)))
    for _ in range(46):
        snowflake(d, rnd.randrange(W * 2), rnd.randrange(H * 2), rnd.randrange(14, 38), rnd.randrange(50, 130))
    for x, y, r in ((1038, 98, 28), (900, 166, 22), (978, 172, 16)):  # крупные в пустом углу шапки
        snowflake(d, x * 2, y * 2, r * 2, 170)
    merge(im, top)


def garland(im):
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    g = ImageDraw.Draw(glow)
    top, d = layer()
    span = 216
    for part in range(5):
        points = [(part * span + t * span / 20, 4 + math.sin(math.pi * t / 20) * 24) for t in range(21)]
        d.line([(x * 2, y * 2) for x, y in points], fill=(30, 70, 50, 255), width=6)
        for i, t in enumerate((3, 8, 13, 18)):
            x, y = points[t]
            colour = BULBS[(part * 4 + i) % 4]
            g.ellipse((x - 20, y - 8, x + 20, y + 32), fill=colour + (150,))
            d.rectangle((x * 2 - 6, y * 2, x * 2 + 6, y * 2 + 10), fill=(60, 66, 80, 255))
            d.ellipse((x * 2 - 14, y * 2 + 8, x * 2 + 14, y * 2 + 44), fill=colour + (255,))
            d.ellipse((x * 2 - 7, y * 2 + 14, x * 2 - 1, y * 2 + 24), fill=(255, 255, 255, 200))
    glow = glow.filter(ImageFilter.GaussianBlur(9))
    im.paste(glow, (0, 0), glow)
    merge(im, top)


def tree(d, x, base, height):
    d.rectangle(((x - 4) * 2, (base - 8) * 2, (x + 4) * 2, (base + 8) * 2), fill=(94, 60, 44, 255))
    for i, (offset, width) in enumerate(((0, 28), (height * 0.24, 23), (height * 0.48, 17))):
        bottom = base - 6 - offset
        d.polygon([((x - width) * 2, bottom * 2), ((x + width) * 2, bottom * 2),
                   (x * 2, (bottom - height * 0.45) * 2)], fill=(34 + i * 8, 130 + i * 14, 92, 255))
    peak = base - 6 - height * 0.93
    star = [((x + math.sin(math.pi * k / 5) * (11 if k % 2 == 0 else 5)) * 2,
             (peak - math.cos(math.pi * k / 5) * (11 if k % 2 == 0 else 5)) * 2) for k in range(10)]
    d.polygon(star, fill=GOLD + (255,))
    for i, (dx, dy) in enumerate(((-12, 14), (10, 22), (-4, 36), (6, 50))):
        bx, by = (x + dx) * 2, (base - dy) * 2
        d.ellipse((bx - 7, by - 7, bx + 7, by + 7), fill=BULBS[i] + (255,))


def drifts(im):
    top, d = layer()
    for x, width, height in ((-60, 420, 40), (260, 360, 30), (520, 400, 36), (820, 380, 44)):
        d.ellipse((x * 2, (H - height) * 2, (x + width) * 2, (H + height) * 2), fill=(232, 240, 255, 255))
    tree(d, 30, H - 24, 100)
    tree(d, W - 30, H - 24, 100)
    merge(im, top)


def santa_hat(im):
    """Колпак на левом верхнем краю аватарки."""
    top, d = layer()

    def s(points):
        return [(x * 2, y * 2) for x, y in points]

    d.polygon(s([(70, 80), (80, 52), (100, 36), (124, 34), (142, 46), (152, 70)]), fill=(222, 44, 56, 255))
    d.polygon(s([(100, 36), (70, 32), (46, 50), (42, 72), (56, 70), (70, 52), (92, 50)]), fill=(196, 30, 46, 255))
    d.line(s([(68, 82), (154, 70)]), fill=(255, 255, 255, 255), width=36)
    for x, y, r in ((68, 82, 9), (154, 70, 9), (49, 78, 13)):
        d.ellipse(((x - r) * 2, (y - r) * 2, (x + r) * 2, (y + r) * 2), fill=(255, 255, 255, 255))
    merge(im, top)


# последний пункт: шрифты из репозитория, они нужны на сервере (Render), где нет Segoe UI
BUNDLED = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts")
FONTS = {
    False: [r"C:\Windows\Fonts\segoeui.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/System/Library/Fonts/Supplemental/Arial.ttf", os.path.join(BUNDLED, "DejaVuSans.ttf")],
    True: [r"C:\Windows\Fonts\segoeuib.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
           "/System/Library/Fonts/Supplemental/Arial Bold.ttf", os.path.join(BUNDLED, "DejaVuSans-Bold.ttf")],
}


def font(size, bold=False):
    for path in [os.getenv("FONT_BOLD" if bold else "FONT_REGULAR")] + FONTS[bold]:
        if path and os.path.exists(path):
            return ImageFont.truetype(path, size)
    raise RuntimeError("Не найден шрифт. Укажите пути в FONT_REGULAR и FONT_BOLD в .env")


def clean(text, f, width):
    """Убирает эмодзи, приводит «красивые» буквы к обычным и обрезает по ширине."""
    text = EMOJI_RE.sub("", unicodedata.normalize("NFKC", text))
    text = " ".join(c for c in "".join(
        c for c in text if unicodedata.category(c)[0] != "C" and c != "\ufe0f").split()) or "Без имени"
    if f.getlength(text) <= width:
        return text
    while text and f.getlength(text + "…") > width:
        text = text[:-1]
    return text.rstrip() + "…"


def fit_font(text, size, width):
    """Самый крупный жирный шрифт, при котором текст влезает в ширину."""
    while size > 24 and font(size, True).getlength(text) > width:
        size -= 4
    return font(size, True)


def num(n):
    return f"{n:,}".replace(",", " ")


def gradient(size, start, end, horizontal=False):
    ramp = Image.linear_gradient("L")
    if horizontal:
        ramp = ramp.transpose(Image.Transpose.ROTATE_90)
    return Image.composite(Image.new("RGB", size, end), Image.new("RGB", size, start), ramp.resize(size))


def pill(im, box, radius, start, end, horizontal=False):
    """Скруглённый прямоугольник с градиентом."""
    x0, y0, x1, y1 = box
    size = (max(x1 - x0, 1), max(y1 - y0, 1))
    mask = Image.new("L", (size[0] * 3, size[1] * 3), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, size[0] * 3 - 1, size[1] * 3 - 1), radius * 3, fill=255)
    im.paste(gradient(size, start, end, horizontal), (x0, y0), mask.resize(size))


def background(theme):
    im = gradient((W, H), theme["top"], theme["bottom"]).convert("RGBA")
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(glow)
    d.ellipse((620, -260, 1340, 460), fill=theme["b"] + (90,))
    d.ellipse((-330, 620, 330, 1280), fill=theme["a"] + (55,))
    return Image.alpha_composite(im, glow.filter(ImageFilter.GaussianBlur(120))).convert("RGB")


def paste_avatar(im, data, box):
    """Круглая аватарка; False, если картинки нет или она не читается."""
    if not data:
        return False
    size = (box[2] - box[0], box[3] - box[1])
    try:
        photo = ImageOps.fit(Image.open(io.BytesIO(data)).convert("RGB"), size, Image.Resampling.LANCZOS)
    except (OSError, ValueError):
        return False
    mask = Image.new("L", (size[0] * 3, size[1] * 3), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, size[0] * 3 - 1, size[1] * 3 - 1), fill=255)
    im.paste(photo, box[:2], mask.resize(size, Image.Resampling.LANCZOS))
    return True


def medal(im, d, box, title, a, b):
    """Значок титула: кружок со звездой, название и цифра."""
    x0, y0, x1, y1 = box
    d.rounded_rectangle(box, 28, fill=(255, 205, 92, 38), outline=GOLD + (170,), width=2)
    cx, cy = x0 + 56, (y0 + y1) // 2
    pill(im, (cx - 36, cy - 36, cx + 36, cy + 36), 36, GOLD if title["royal"] else a,
         (255, 140, 66) if title["royal"] else b)
    d.polygon([(cx + math.sin(math.pi * k / 5) * (23 if k % 2 == 0 else 10),
                cy - math.cos(math.pi * k / 5) * (23 if k % 2 == 0 else 10)) for k in range(10)], fill=WHITE)
    width = x1 - x0 - 130
    d.text((x0 + 110, cy - 17), title["name"], font=fit_font(title["name"], 36, width), fill=GOLD, anchor="lm")
    note = f"{num(title['value'])} {title['label']}"
    d.text((x0 + 110, cy + 24), note, font=fit_font(note, 26, width), fill=SOFT, anchor="lm")


def card(theme, title, badge, hero, tiles, months, rows_title, rows, avatar=None, medals=()):
    festive = new_year()
    theme = (NEW_YEAR_THEMES if festive else THEMES)[theme]
    a, b = theme["a"], theme["b"]
    im = background(theme)
    if festive:
        snowfall(im)
        garland(im)
    d = ImageDraw.Draw(im, "RGBA")

    def panel(box):
        if festive:
            d.rounded_rectangle(box, 30, fill=theme["top"] + (175,))
        d.rounded_rectangle(box, 30, fill=PANEL, outline=LINE, width=2)

    # шапка: аватарка (или значок с первой буквой), название, плашка с годом
    pill(im, (60, 56, 172, 168), 56, a, b)
    name = clean(title, font(34, True), 820)
    title_font = fit_font(name, 52, 820)
    # вокруг фото остаётся градиентная рамка
    if not paste_avatar(im, avatar, (64, 60, 168, 164)):
        d.text((116, 112), name[0].upper(), font=font(58, True), fill=WHITE, anchor="mm")
    if festive:
        santa_hat(im)
        badge += "  ·  С НАСТУПАЮЩИМ!"
    d.text((200, 90), name, font=title_font, fill=WHITE, anchor="lm")
    small = font(26, True)
    width = int(small.getlength(badge)) + 40
    d.rounded_rectangle((200, 128, 200 + width, 170), 21, fill=PANEL, outline=LINE, width=2)
    d.text((220, 149), badge, font=small, fill=SOFT, anchor="lm")

    # главная цифра
    value, label, note = hero
    panel((60, 204, 1020, 430))
    big = fit_font(num(value), 150, 520)
    mask = Image.new("L", (W, H), 0)
    ImageDraw.Draw(mask).text((100, 300), num(value), font=big, fill=255, anchor="lm")
    left, _, right, _ = mask.getbbox() or (100, 0, 101, 0)
    colours = gradient((W, H), a, b)
    colours.paste(gradient((right - left, H), a, b, horizontal=True), (left, 0))
    im.paste(colours, (0, 0), mask)
    d.text((104, 396), label, font=font(34), fill=SOFT, anchor="lm")
    for i, line in enumerate(note[:2]):
        f = fit_font(line, 38 if i == 0 else 30, 330)
        d.text((980, 296 + i * 56), line, font=f, fill=GOLD if i == 0 else SOFT, anchor="rm")

    # с титулами всё ниже главной цифры сдвигается и становится компактнее
    if medals:
        tiles_y, chart_y, chart_end, rows_y, bar_max, row_step = 564, 738, 1014, 1030, 108, 46
        shown_medals = medals[:2]
        width = (960 - 16 * (len(shown_medals) - 1)) // len(shown_medals)
        for i, item in enumerate(shown_medals):
            x = 60 + i * (width + 16)
            medal(im, d, (x, 446, x + width, 548), item, a, b)
    else:
        tiles_y, chart_y, chart_end, rows_y, bar_max, row_step = 452, 634, 974, 996, 160, 52

    # три плитки
    for i, (value, label) in enumerate(tiles[:3]):
        x, y = 60 + i * 326, tiles_y
        height = 156 if medals else 160
        panel((x, y, x + 308, y + height))
        pill(im, (x + 28, y + 22, x + 88, y + 30), 4, a, b, horizontal=True)
        d.text((x + 28, y + 76), num(value), font=fit_font(num(value), 58, 252), fill=WHITE, anchor="lm")
        d.text((x + 28, y + height - 28), label, font=font(24), fill=GREY, anchor="lm")

    # график по месяцам, только до последнего месяца с данными
    panel((60, chart_y, 1020, chart_end))
    d.text((96, chart_y + 40), "По месяцам", font=font(34, True), fill=WHITE, anchor="lm")
    last = max((i for i, n in enumerate(months) if n), default=11)
    shown = months[:last + 1]
    top = max(shown) or 1
    names = "янв фев мар апр май июн июл авг сен окт ноя дек".split()
    step = 888 / len(shown)
    bar = int(min(step * 0.68, 64))
    base = chart_end - 62
    for i, n in enumerate(shown):
        x = int(96 + step * i + (step - bar) / 2)
        y = base - max(int(n / top * bar_max), 8)
        peak = n == top
        pill(im, (x, y, x + bar, base), min(12, bar // 2), GOLD if peak else a, (255, 140, 66) if peak else b)
        d.text((x + bar / 2, y - 18), num(n), font=font(21, peak), fill=GOLD if peak else SOFT, anchor="mm")
        d.text((x + bar / 2, base + 30), names[i], font=font(22), fill=GREY, anchor="mm")

    # топ с полосками
    panel((60, rows_y, 1020, 1296))
    d.text((96, rows_y + 42), rows_title, font=font(34, True), fill=WHITE, anchor="lm")
    highest = max((n for _, n in rows), default=1)
    for i, (name, n) in enumerate(rows[:4]):
        y = rows_y + 96 + i * row_step
        d.text((96, y), clean(name, font(30), 300), font=font(30), fill=WHITE, anchor="lm")
        d.rounded_rectangle((420, y - 8, 860, y + 8), 8, fill=(255, 255, 255, 22))
        pill(im, (420, y - 8, 420 + max(int(440 * n / highest), 16), y + 8), 8, a, b, horizontal=True)
        d.text((984, y), num(n), font=font(30, True), fill=SOFT, anchor="rm")

    if festive:
        drifts(im)

    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def channel_card(c, year, avatar=None):
    best = c["top_posts"][0]["total"]
    return card(
        "channel", c["name"], f"ИТОГИ {year}",
        (c["posts"], "постов за год", [f"{c['total_reactions'] / c['posts']:.1f} реакции", "в среднем на пост"]),
        [(c["total_reactions"], "всего реакций"), (c["active_days"], "дней с постами"),
         (c["streak"][0], "рекорд серии, дней")] if best else
        [(c["words"], "слов"), (c["active_days"], "дней с постами"), (c["streak"][0], "рекорд серии, дней")],
        c["months"], "Главные темы", [(t, n) for t, n, _ in c["tags"][:4]], avatar,
    )


def user_card(u, year, avatar=None):
    return card(
        "user", u["name"], f"МОИ ИТОГИ {year}",
        (u["messages"], "сообщений за год", [f"{u['rank']['messages']} место", f"{u['share']:.1f}% чата"]),
        [(u["words"], "слов"), (u["total_reactions"], "реакций получено"), (u["active_days"], "дней в чате")],
        u["months"], "Любимые слова", u["top_words"].most_common(4), avatar,
        u["titles"],
    )


# ---------- карточки топов ----------

TOP_THEMES = {
    "messages": {"top": (12, 20, 52), "bottom": (36, 24, 84), "a": (92, 200, 255), "b": (146, 110, 255)},
    "reactions": {"top": (44, 10, 36), "bottom": (86, 18, 50), "a": (255, 160, 110), "b": (255, 70, 134)},
    "posts": {"top": (8, 34, 34), "bottom": (14, 60, 44), "a": (122, 236, 168), "b": (60, 190, 200)},
}
PLACE_COLOURS = [(255, 205, 92), (200, 214, 236), (222, 150, 96)]


def canvas(kind, title, subtitle):
    theme = TOP_THEMES[kind]
    im = background(theme)
    if new_year():
        snowfall(im)
        garland(im)
    d = ImageDraw.Draw(im, "RGBA")
    d.text((W / 2, 104), title, font=font(58, True), fill=WHITE, anchor="mm")
    d.text((W / 2, 168), clean(subtitle, font(28, True), 900), font=font(28, True), fill=SOFT, anchor="mm")
    return im, d, theme


def finish(im):
    if new_year():
        drifts(im)
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def box_panel(d, box, theme, radius=30, outline=LINE):
    d.rounded_rectangle(box, radius, fill=theme["top"] + (180,))
    d.rounded_rectangle(box, radius, fill=PANEL, outline=outline, width=2)


def face(im, d, theme, name, avatar, cx, cy, r, ring=None):
    """Аватарка в кольце, а если фото нет, первая буква имени."""
    pill(im, (cx - r - 6, cy - r - 6, cx + r + 6, cy + r + 6), r + 6, ring or theme["a"], ring or theme["b"])
    if not paste_avatar(im, avatar, (cx - r, cy - r, cx + r, cy + r)):
        pill(im, (cx - r, cy - r, cx + r, cy + r), r, theme["b"], theme["top"])
        letter = clean(name, font(int(r), True), 10 ** 4).lstrip("@")[:1].upper() or "?"
        d.text((cx, cy), letter, font=font(int(r), True), fill=WHITE, anchor="mm")


def crown(d, cx, bottom, size):
    s = size / 2
    d.polygon([(cx - s, bottom), (cx - s, bottom - s), (cx - s / 2, bottom - s / 2), (cx, bottom - s * 1.2),
               (cx + s / 2, bottom - s / 2), (cx + s, bottom - s), (cx + s, bottom)], fill=PLACE_COLOURS[0])


def heart(im, cx, cy, size, fill):
    """Гладкое сердце: рисуем крупно и уменьшаем."""
    big = size * 4
    points = []
    for k in range(120):
        t = math.tau * k / 120
        x = 16 * math.sin(t) ** 3
        y = 13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t)
        points.append((big / 2 + x * big / 34, big * 0.44 - y * big / 34))
    mask = Image.new("L", (big, big), 0)
    ImageDraw.Draw(mask).polygon(points, fill=255)
    mask = mask.resize((size, size), Image.Resampling.LANCZOS)
    im.paste(Image.new("RGB", (size, size), fill), (cx - size // 2, cy - size // 2), mask)


def label(d, xy, name, size, width, anchor):
    """Имя: длинное сначала уменьшаем и только потом обрезаем."""
    short = clean(name, font(24, True), width)
    d.text(xy, short, font=fit_font(short, size, width), fill=WHITE, anchor=anchor)


def top_messages_card(rows, subtitle):
    """Пьедестал. rows: [(имя, число, аватарка)] по убыванию."""
    im, d, theme = canvas("messages", "Топ по сообщениям", subtitle)
    places = [(540, 345, 96, 532), (230, 385, 76, 564), (850, 405, 72, 592)]
    for i, ((name, value, avatar), (cx, cy, r, top)) in enumerate(zip(rows, places)):
        colour = PLACE_COLOURS[i]
        face(im, d, theme, name, avatar, cx, cy, r, colour)
        if i == 0:
            crown(d, cx, cy - r - 12, 76)
        label(d, (cx, cy + r + 34), name, 30, 300 if i else 360, "mm")
        box_panel(d, (cx - 145, top, cx + 145, 710), theme, 24)
        d.text((cx, top + 40), num(value), font=fit_font(num(value), 56, 250), fill=colour, anchor="mm")
        d.text((cx, 686), f"{i + 1} место", font=font(24), fill=GREY, anchor="mm")

    if len(rows) > 3:
        box_panel(d, (60, 728, 1020, 1296), theme)
    highest = rows[0][1] if rows else 1
    for i, (name, value, avatar) in enumerate(rows[3:8]):
        y = 792 + i * 110
        d.text((106, y), str(i + 4), font=font(36, True), fill=GREY, anchor="mm")
        face(im, d, theme, name, avatar, 188, y, 36)
        d.text((254, y - 18), clean(name, font(32, True), 560), font=font(32, True), fill=WHITE, anchor="lm")
        d.rounded_rectangle((254, y + 14, 814, y + 28), 7, fill=(255, 255, 255, 22))
        pill(im, (254, y + 14, 254 + max(int(560 * value / highest), 14), y + 28), 7,
             theme["a"], theme["b"], horizontal=True)
        d.text((984, y), num(value), font=font(34, True), fill=SOFT, anchor="rm")
    return finish(im)


def top_reactions_card(rows, subtitle):
    """Крупный лидер и список с сердечками."""
    im, d, theme = canvas("reactions", "Топ по реакциям", subtitle)
    if rows:
        name, value, avatar = rows[0]
        box_panel(d, (60, 214, 1020, 560), theme, 36, PLACE_COLOURS[0] + (150,))
        face(im, d, theme, name, avatar, 238, 408, 122, PLACE_COLOURS[0])
        crown(d, 238, 270, 84)
        label(d, (410, 292), name, 44, 580, "lm")
        d.text((410, 400), num(value), font=fit_font(num(value), 128, 470), fill=PLACE_COLOURS[0], anchor="lm")
        d.text((410, 494), "реакций получено", font=font(30), fill=SOFT, anchor="lm")
        heart(im, 934, 400, 104, theme["b"])
    for i, (name, value, avatar) in enumerate(rows[1:7]):
        y = 586 + i * 118
        colour = PLACE_COLOURS[i + 1] if i < 2 else SOFT
        box_panel(d, (60, y, 1020, y + 104), theme, 26)
        d.text((106, y + 52), str(i + 2), font=font(38, True), fill=colour, anchor="mm")
        face(im, d, theme, name, avatar, 192, y + 52, 36)
        d.text((260, y + 52), clean(name, font(34, True), 530), font=font(34, True), fill=WHITE, anchor="lm")
        d.text((930, y + 52), num(value), font=font(38, True), fill=WHITE, anchor="rm")
        heart(im, 972, y + 52, 36, theme["b"])
    return finish(im)


def wrap(text, f, width, lines=2):
    """Разбивает текст на строки по словам, лишнее заменяет многоточием."""
    words = " ".join("".join(c for c in EMOJI_RE.sub("", unicodedata.normalize("NFKC", text))
                             if c.isprintable() or c.isspace()).replace("️", "").split()).split()
    result = []
    while words and len(result) < lines:
        line = words.pop(0)
        while words and f.getlength(f"{line} {words[0]}") <= width:
            line += " " + words.pop(0)
        result.append(line)
    if result and (words or f.getlength(result[-1]) > width):
        while result[-1] and f.getlength(result[-1] + "…") > width:
            result[-1] = result[-1][:-1]
        result[-1] = result[-1].rstrip() + "…"
    return result or ["Пост без текста"]


def top_posts_card(posts, subtitle):
    """Пять лучших постов отдельными плашками. posts: список из stats.channel_stats."""
    im, d, theme = canvas("posts", "Топ по постам", subtitle)
    for i, post in enumerate(posts[:5]):
        y = 214 + i * 217
        colour = PLACE_COLOURS[i] if i < 3 else theme["a"]
        box_panel(d, (60, y, 1020, y + 198), theme, 30, colour + (140,))
        d.ellipse((90, y + 60, 168, y + 138), fill=colour)
        d.text((129, y + 98), str(i + 1), font=font(42, True), fill=theme["top"], anchor="mm")
        for k, line in enumerate(wrap(post["text"], font(31, True), 600)):
            d.text((204, y + 54 + k * 46), line, font=font(31, True), fill=WHITE, anchor="lm")
        day, month = post["date"][8:10], post["date"][5:7]
        d.text((204, y + 160), f"{day}.{month}", font=font(26), fill=GREY, anchor="lm")
        heart(im, 920, y + 62, 60, (255, 92, 128))
        d.text((920, y + 136), num(post["total"]), font=font(52, True), fill=WHITE, anchor="mm")
    return finish(im)
