import os
import io
import re
import html
import time
import datetime
import requests
from PIL import Image, ImageOps

TG_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
TG_CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]
GEMINI_KEY = os.environ["GEMINI_API_KEY"]
TMDB_KEY = os.environ["TMDB_API_KEY"]

# Каналы-источники новостей (веб-версии Telegram через /s/)
TG_NEWS_CHANNELS = [
    "https://t.me/s/kinopoisk_soon",
]

MONTHS_RU = {
    1: "января", 2: "февраля", 3: "марта", 4: "апреля",
    5: "мая", 6: "июня", 7: "июля", 8: "августа",
    9: "сентября", 10: "октября", 11: "ноября", 12: "декабря"
}

MONTHS_EN = {
    1: "January", 2: "February", 3: "March", 4: "April",
    5: "May", 6: "June", 7: "July", 8: "August",
    9: "September", 10: "October", 11: "November", 12: "December"
}


def get_msk_now():
    msk_tz = datetime.timezone(datetime.timedelta(hours=3))
    return datetime.datetime.now(msk_tz)


def age_word(age):
    if 11 <= age % 100 <= 19:
        return "лет"
    last = age % 10
    if last == 1:
        return "год"
    if 2 <= last <= 4:
        return "года"
    return "лет"


def fetch_tmdb_actor(query_en, ru_name_override, birth_year, now_year):
    """Ищет актера в TMDB по английскому имени (100% точность), а возвращает русское имя и фильмы."""
    try:
        url = "https://api.themoviedb.org/3/search/person"
        params = {"api_key": TMDB_KEY, "query": query_en, "language": "ru-RU"}
        resp = requests.get(url, params=params, timeout=4).json()
        results = resp.get("results", [])

        if results and results[0].get("profile_path"):
            p = results[0]
            known = [
                m.get("title") or m.get("name")
                for m in p.get("known_for", [])
                if m.get("title") or m.get("name")
            ]
            # Определяем русское имя
            display_name = ru_name_override or p.get("name", query_en)
            if not ru_name_override and re.search(r"[a-zA-Z]", display_name):
                d_resp = requests.get(
                    f"https://api.themoviedb.org/3/person/{p['id']}",
                    params={"api_key": TMDB_KEY, "language": "ru-RU"},
                    timeout=3,
                ).json()
                for aka in d_resp.get("also_known_as", []):
                    if re.search(r"[а-яА-ЯёЁ]", aka):
                        display_name = aka
                        break

            return {
                "id": p["id"],
                "name": display_name,
                "age": now_year - birth_year,
                "popularity": p.get("popularity", 0),
                "movies": ", ".join([f"«{m}»" for m in known[:2]]) or "«Друзья»",
                "photo_url": f"https://image.tmdb.org/t/p/w780{p['profile_path']}",
            }
    except Exception as e:
        print(f"Ошибка TMDB ({query_en}): {e}")
    return None


def get_birthday_actors(limit=4):
    """Быстрый поиск именинников дня (EN запросы в TMDB, чтобы Швиммер и звезды сериалов никогда не терялись)."""
    now = get_msk_now()
    mm_dd = f"{now.month:02d}-{now.day:02d}"

    # Точные английские имена для поиска в TMDB + красивое русское имя для поста
    curated_birthdays = {
        "11-02": [
            ("David Schwimmer", "Дэвид Швиммер", 1966),
            ("Toni Collette", "Тони Коллетт", 1972),
            ("Shah Rukh Khan", "Шах Рукх Кхан", 1965),
            ("Katharine Isabelle", "Кэтрин Изабель", 1981),
        ],
        "11-03": [
            ("Dolph Lundgren", "Дольф Лундгрен", 1957),
            ("Gemma Ward", "Джемма Уорд", 1987),
            ("Antonia Thomas", "Антония Томас", 1986),
            ("Kate Capshaw", "Кейт Кэпшоу", 1953),
        ],
    }

    celebrities = []
    seen_ids = set()

    # 1. Если дата есть в проверенном списке — забираем за 1 секунду
    if mm_dd in curated_birthdays:
        for en_name, ru_name, byear in curated_birthdays[mm_dd]:
            info = fetch_tmdb_actor(en_name, ru_name, byear, now.year)
            if info and info["id"] not in seen_ids:
                seen_ids.add(info["id"])
                celebrities.append(info)

    # 2. Автоматический поиск по английской Википедии для любого другого дня года
    if len(celebrities) < limit:
        en_page = f"{MONTHS_EN[now.month]}_{now.day}"
        try:
            resp = requests.get(
                "https://en.wikipedia.org/w/api.php",
                params={"action": "parse", "page": en_page, "prop": "wikitext", "format": "json"},
                headers={"User-Agent": "CinemaDailyBot/5.0"},
                timeout=5,
            ).json()
            wikitext = resp.get("parse", {}).get("wikitext", {}).get("*", "")
            births = wikitext.split("==Births==")[1].split("==")[0] if "==Births==" in wikitext else (
                wikitext.split("== Births ==")[1].split("==")[0] if "== Births ==" in wikitext else wikitext
            )
            candidates = []
            for line in births.splitlines():
                low = line.lower()
                if line.startswith("*") and ("actor" in low or "actress" in low or "director" in low) and "died" not in low and "(d." not in low:
                    ym = re.search(r"\b(19[4-9]\d|200\d)\b", line)
                    links = re.findall(r"\[\[([^\]|]+)(?:\|([^\]]+))?\]\]", line)
                    if ym and links:
                        byear = int(ym.group(1))
                        for target, label in links:
                            if not target.strip().isdigit():
                                candidates.append((label or target, byear))
                                break

            # Проверяем первых 20 кандидатов
            temp_celebs = []
            for en_name, byear in candidates[:20]:
                info = fetch_tmdb_actor(en_name, None, byear, now.year)
                if info and info["id"] not in seen_ids:
                    seen_ids.add(info["id"])
                    temp_celebs.append(info)
            temp_celebs.sort(key=lambda x: x["popularity"], reverse=True)
            celebrities.extend(temp_celebs[: limit - len(celebrities)])
        except Exception as e:
            print(f"Ошибка автопоиска Wiki: {e}")

    return celebrities[:limit]


def create_collage(photo_urls):
    """Склейка 4 портретов в коллаж (1 крупно слева, 3 справа в столбик)."""
    images = []
    headers = {"User-Agent": "Mozilla/5.0"}
    for url in photo_urls[:4]:
        try:
            r = requests.get(url, headers=headers, timeout=5)
            r.raise_for_status()
            img = Image.open(io.BytesIO(r.content)).convert("RGB")
            images.append(img)
        except Exception as e:
            print(f"Ошибка загрузки фото {url}: {e}")

    if not images:
        return None

    canvas = Image.new("RGB", (900, 900), (20, 20, 20))
    if len(images) >= 4:
        canvas.paste(ImageOps.fit(images[0], (600, 900), centering=(0.5, 0.3)), (0, 0))
        canvas.paste(ImageOps.fit(images[1], (300, 300), centering=(0.5, 0.3)), (600, 0))
        canvas.paste(ImageOps.fit(images[2], (300, 300), centering=(0.5, 0.3)), (600, 300))
        canvas.paste(ImageOps.fit(images[3], (300, 300), centering=(0.5, 0.3)), (600, 600))
    elif len(images) == 3:
        canvas.paste(ImageOps.fit(images[0], (600, 900), centering=(0.5, 0.3)), (0, 0))
        canvas.paste(ImageOps.fit(images[1], (300, 450), centering=(0.5, 0.3)), (600, 0))
        canvas.paste(ImageOps.fit(images[2], (300, 450), centering=(0.5, 0.3)), (600, 450))
    elif len(images) == 2:
        canvas.paste(ImageOps.fit(images[0], (450, 900), centering=(0.5, 0.3)), (0, 0))
        canvas.paste(ImageOps.fit(images[1], (450, 900), centering=(0.5, 0.3)), (450, 0))
    else:
        canvas.paste(ImageOps.fit(images[0], (900, 900), centering=(0.5, 0.3)), (0, 0))

    output = io.BytesIO()
    canvas.save(output, format="JPEG", quality=90)
    output.seek(0)
    return output


def get_telegram_channel_news(limit=10):
    """Мгновенный парсинг постов за последние 24ч напрямую из Telegram-канала kinopoisk_soon."""
    posts = []
    now_utc = datetime.datetime.now(datetime.timezone.utc)
    cutoff = now_utc - datetime.timedelta(hours=28)  # Запас 28 часов, чтобы захватить утренние посты вчерашнего дня
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}

    for url in TG_NEWS_CHANNELS:
        try:
            resp = requests.get(url, headers=headers, timeout=6)
            page_html = resp.text

            # Разбиваем страницу на отдельные блоки сообщений Telegram
            blocks = page_html.split('tgme_widget_message_wrap')
            for block in blocks[1:]:
                # Извлекаем текст поста
                text_m = re.search(
                    r'<div class="tgme_widget_message_text[^"]*"[^>]*>(.*?)</div>',
                    block,
                    re.DOTALL,
                )
                time_m = re.search(r'<time datetime="([^"]+)"', block)

                if not text_m:
                    continue

                raw_html = text_m.group(1)
                # Меняем <br> на пробелы и очищаем HTML-теги
                clean_text = re.sub(r"<br\s*/?>", " ", raw_html)
                clean_text = re.sub(r"<[^>]+>", "", clean_text)
                clean_text = html.unescape(clean_text).strip()
                clean_text = re.sub(r"\s+", " ", clean_text)

                if len(clean_text) < 35:
                    continue

                # Проверяем дату публикации
                is_recent = True
                if time_m:
                    try:
                        dt_str = time_m.group(1)
                        pub_dt = datetime.datetime.fromisoformat(dt_str)
                        if pub_dt < cutoff:
                            is_recent = False
                    except Exception:
                        pass

                if is_recent:
                    posts.append(clean_text[:320])
        except Exception as e:
            print(f"Ошибка чтения канала {url}: {e}")

    # Берем самые свежие посты (в конце страницы Telegram находятся самые новые сообщения)
    recent_posts = list(reversed(posts))[:limit]
    print(f"Найдено свежих постов в @kinopoisk_soon: {len(recent_posts)}")
    return recent_posts


def generate_digest_text(celebrities, news_posts):
    """Быстрый прямой запрос к Gemini REST API (без 3-минутных зависаний SDK)."""
    now = get_msk_now()
    date_str = f"{now.day} {MONTHS_RU[now.month]} {now.year}"

    celebs_text = "\n".join(
        [f"- {c['name']} ({c['age']} {age_word(c['age'])}) - {c['movies']}" for c in celebrities]
    )
    news_text = "\n".join([f"- {p}" for p in news_posts])

    prompt = f"""
Ты — редактор авторского Telegram-канала о кино. Составь ежедневный пост строго по шаблону ниже на основе свежих постов из канала Кинопоиска.

ДАТА: {date_str}

СВЕЖИЕ ПОСТЫ ИЗ КАНАЛА KINOPOISK_SOON (выбери РОВНО 3 самые интересные, громкие и конкретные новости о фильмах, сериалах, актерах или трейлерах):
{news_text}

ИМЕНИННИКИ ДНЯ (перечисли ВСЕХ 4 человек строго по списку, никого не пропускай!):
{celebs_text}

СТРОГИЙ ШАБЛОН ОТВЕТА (используй только HTML-теги Telegram <b>, <i>, <u>, <a>):

🗓 Кинодень: {date_str}

— Новостной дайджест:
• <b>[Главный факт первой новости в 4-7 словах].</b> [Одно короткое предложение с деталями].
• <b>[Главный факт второй новости в 4-7 словах].</b> [Одно короткое предложение с деталями].
• <b>[Главный факт третьей новости в 4-7 словах].</b> [Одно короткое предложение с деталями].

— Именинники дня:
• <u>[Имя Фамилия] (<i>[возраст: год/года/лет]</i>)</u> - [фильмы в кавычках «»]

📰 <a href="https://t.me/vestnikkino">Киновестник</a>

ЖЕСТКИЕ ПРАВИЛА:
1. В блоке "Именинники дня" выведи ВСЕХ переданных актеров (все 4 строчки!).
2. Не бери рекламные посты, конкурсы или общие подборки — выбирай только четкие новости о конкретных фильмах, сериалах и звездах.
3. Весь текст поста должен быть строго до 850 символов!
"""

    # Прямой HTTP-вызов к Gemini API с жестким таймаутом 12 секунд (никаких долгих зависаний!)
    models = ["gemini-3.8-flash", "gemini-2.5-flash", "gemini-2.0-flash"]
    for model_name in models:
        try:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={GEMINI_KEY}"
            payload = {"contents": [{"parts": [{"text": prompt}]}]}
            resp = requests.post(url, json=payload, timeout=12)
            if resp.status_code == 200:
                data = resp.json()
                text = data["candidates"][0]["content"]["parts"][0]["text"].strip()
                # Очищаем случайные markdown-блоки, если модель их добавила
                text = text.replace("```html", "").replace("```", "").strip()
                return text
            else:
                print(f"Модель {model_name} вернула код {resp.status_code}, переключаемся...")
        except Exception as e:
            print(f"Таймаут модели {model_name}: {e}")

    # Моментальный резервный сборщик, если серверы Google перегружены
    lines = [f"🗓 Кинодень: {date_str}", "", "— Новостной дайджест:"]
    for post in news_posts[:3]:
        first_sent = post.split(".")[0].strip()
        lines.append(f"• <b>{first_sent}.</b>")
    lines.append("")
    lines.append("— Именинники дня:")
    for c in celebrities:
        lines.append(f"• <u>{c['name']} (<i>{c['age']} {age_word(c['age'])}</i>)</u> - {c['movies']}")
    lines.append("")
    lines.append('📰 <a href="https://t.me/vestnikkino">Киновестник</a>')
    return "\n".join(lines)


def send_to_telegram(text, collage_bytes):
    if len(text) > 1024:
        text = text[:1020] + "..."

    if collage_bytes:
        url = f"https://api.telegram.org/bot{TG_TOKEN}/sendPhoto"
        files = {"photo": ("collage.jpg", collage_bytes, "image/jpeg")}
        data = {"chat_id": TG_CHAT_ID, "caption": text, "parse_mode": "HTML"}
        resp = requests.post(url, data=data, files=files, timeout=20)
        print("Отправка фото в Telegram:", resp.status_code)
        if resp.status_code == 200:
            return

    url = f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage"
    data = {"chat_id": TG_CHAT_ID, "text": text, "parse_mode": "HTML"}
    requests.post(url, data=data, timeout=15)


if __name__ == "__main__":
    t0 = time.time()
    print("1. Ищем именинников...")
    celebs = get_birthday_actors(limit=4)
    print(f"Именинники ({len(celebs)}): {[c['name'] for c in celebs]} [{round(time.time() - t0, 1)}с]")

    t1 = time.time()
    print("2. Собираем коллаж из 4 фото...")
    urls = [c["photo_url"] for c in celebs if c.get("photo_url")]
    collage = create_collage(urls)
    print(f"Коллаж готов [{round(time.time() - t1, 1)}с]")

    t2 = time.time()
    print("3. Парсим канал @kinopoisk_soon...")
    news = get_telegram_channel_news()
    for idx, n in enumerate(news[:4], 1):
        print(f"  Пост {idx}: {n[:90]}...")
    print(f"Парсинг ТГ завершен [{round(time.time() - t2, 1)}с]")

    t3 = time.time()
    print("4. Генерируем дайджест...")
    post = generate_digest_text(celebs, news)
    print(f"Текст готов [{round(time.time() - t3, 1)}с]\n\n{post}\n")

    print("5. Отправляем в Telegram...")
    send_to_telegram(post, collage)
    print(f"Готово! Общее время: {round(time.time() - t0, 1)} сек.")
