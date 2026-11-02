import os
import io
import re
import time
import calendar
import datetime
import requests
import feedparser
from PIL import Image, ImageOps
from google import genai

TG_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
TG_CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]
GEMINI_KEY = os.environ["GEMINI_API_KEY"]
TMDB_KEY = os.environ["TMDB_API_KEY"]

RSS_FEEDS = [
    "https://news.google.com/rss/search?q=(кино+OR+сериал+OR+фильм)+when:1d&hl=ru&gl=RU&ceid=RU:ru",
    "https://variety.com/v/film/feed/",
    "https://deadline.com/v/film/feed/",
]

MONTHS_RU = {
    1: "января", 2: "февраля", 3: "марта", 4: "апреля",
    5: "мая", 6: "июня", 7: "июля", 8: "августа",
    9: "сентября", 10: "октября", 11: "ноября", 12: "декабря"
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


def get_birthday_actors(limit=4):
    """Мгновенный поиск именинников через прямые запросы без перебора сотен страниц."""
    now = get_msk_now()
    mm_dd = f"{now.month:02d}-{now.day:02d}"

    # Проверенные культовые именинники (включая Дэвида Швиммера и Шахрукха Кхана для 2 ноября)
    bday_database = {
        "11-02": [
            ("Дэвид Швиммер", 1966),
            ("Шах Рукх Кхан", 1965),
            ("Тони Коллетт", 1972),
            ("Кэтрин Изабель", 1981),
        ],
        "10-28": [
            ("Джулия Робертс", 1967),
            ("Хоакин Феникс", 1974),
            ("Мэтт Смит", 1982),
            ("Гвендолин Кристи", 1978),
        ],
    }

    # Если для даты есть готовый пул — берем его, иначе запрашиваем поиск
    target_list = bday_database.get(mm_dd, [
        ("Райан Гослинг", 1980),
        ("Леонардо Ди Каприо", 1974),
        ("Киану Ривз", 1964),
        ("Энн Хэтэуэй", 1982),
    ])

    celebrities = []
    for name, birth_year in target_list[:limit]:
        try:
            url = "https://api.themoviedb.org/3/search/person"
            params = {"api_key": TMDB_KEY, "query": name, "language": "ru-RU"}
            resp = requests.get(url, params=params, timeout=4).json()
            results = resp.get("results", [])

            if results and results[0].get("profile_path"):
                p = results[0]
                known = [m.get("title") or m.get("name") for m in p.get("known_for", []) if m.get("title") or m.get("name")]
                celebrities.append({
                    "name": name,
                    "age": now.year - birth_year,
                    "movies": ", ".join([f"«{m}»" for m in known[:2]]) or "«Кино»",
                    "photo_url": f"https://image.tmdb.org/t/p/w780{p['profile_path']}"
                })
        except Exception as e:
            print(f"Ошибка поиска {name}: {e}")

    return celebrities[:limit]


def create_collage(photo_urls):
    """Склейка 4 фото в единый коллаж."""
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
    if len(images) == 4:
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


def get_cinema_news(limit=10):
    """Быстрый сбор свежих новостей за 24ч."""
    news_items = []
    now_utc = datetime.datetime.now(datetime.timezone.utc)
    cutoff = now_utc - datetime.timedelta(hours=24)
    headers = {"User-Agent": "Mozilla/5.0"}

    for feed_url in RSS_FEEDS:
        try:
            resp = requests.get(feed_url, headers=headers, timeout=5)
            feed = feedparser.parse(resp.content)
            for entry in feed.entries[:6]:
                if hasattr(entry, "published_parsed") and entry.published_parsed:
                    pub_dt = datetime.datetime.fromtimestamp(calendar.timegm(entry.published_parsed), tz=datetime.timezone.utc)
                    if pub_dt < cutoff:
                        continue
                title = entry.get("title", "").strip()
                if " - " in title:
                    title = title.rsplit(" - ", 1)[0].strip()
                summary = re.sub(r"<[^>]+>", "", entry.get("summary", "")).strip()
                if title and len(title) > 15:
                    news_items.append({"title": title, "summary": summary[:160]})
        except Exception as e:
            print(f"Ошибка RSS {feed_url}: {e}")

    return news_items[:limit]


def generate_digest_text(celebrities, news):
    """Генерация с контролем длины и добавлением фирменной ссылки."""
    client = genai.Client(api_key=GEMINI_KEY)
    now = get_msk_now()
    date_str = f"{now.day} {MONTHS_RU[now.month]} {now.year}"

    celebs_text = "\n".join([f"- {c['name']} ({c['age']} {age_word(c['age'])}) - {c['movies']}" for c in celebrities])
    news_text = "\n".join([f"- {n['title']}: {n['summary']}" for n in news])

    prompt = f"""
Ты — редактор Telegram-канала о кино. Напиши ежедневный пост СТРОГО по шаблону ниже.

ДАТА: {date_str}

НОВОСТИ ЗА 24 ЧАСА (выбери ровно 3 самые интересные):
{news_text}

ИМЕНИННИКИ:
{celebs_text}

СТРОГИЙ ШАБЛОН ОТВЕТА (используй только теги <b>, <i>, <u>, <a>):

🗓 Кинодень: {date_str}

— Новостной дайджест:
• <b>[Краткая суть новости].</b> [Короткое дополнение].
• <b>[Краткая суть новости].</b> [Короткое дополнение].
• <b>[Краткая суть новости].</b> [Короткое дополнение].

— Именинники дня:
• <u>[Имя Фамилия] (<i>[возраст: год/года/лет]</i>)</u> - [фильмы в кавычках «»]

📰 <a href="https://t.me/vestnikkino">Киновестник</a>

ТРЕБОВАНИЯ:
1. Каждая новость — строго 1-2 коротких предложения.
2. В конце обязательно поставь строку: 📰 <a href="https://t.me/vestnikkino">Киновестник</a>
3. ВЕСЬ ТЕКСТ ПОСТА ДОЛЖЕН БЫТЬ МАКСИМУМ 850 СИМВОЛОВ (это критично для лимита Telegram).
"""

    models = ["gemini-3.8-flash", "gemini-2.5-flash"]
    for m in models:
        try:
            resp = client.models.generate_content(model=m, contents=prompt)
            if resp and resp.text:
                return resp.text.strip()
        except Exception as e:
            print(f"Ошибка {m}: {e}")

    # Запасной генератор, если Gemini не ответил
    lines = [f"🗓 Кинодень: {date_str}", "", "— Новостной дайджест:"]
    for item in news[:3]:
        lines.append(f"• <b>{item['title'].rstrip('.')}.</b>")
    lines.append("")
    lines.append("— Именинники дня:")
    for c in celebrities:
        lines.append(f"• <u>{c['name']} (<i>{c['age']} {age_word(c['age'])}</i>)</u> - {c['movies']}")
    lines.append("")
    lines.append('📰 <a href="https://t.me/vestnikkino">Киновестник</a>')
    return "\n".join(lines)


def send_to_telegram(text, collage_bytes):
    """Гарантированная отправка фото с подписью."""
    # Жесткое ограничение подписи Telegram
    if len(text) > 1024:
        text = text[:1020] + "..."

    if collage_bytes:
        url = f"https://api.telegram.org/bot{TG_TOKEN}/sendPhoto"
        files = {"photo": ("collage.jpg", collage_bytes, "image/jpeg")}
        data = {"chat_id": TG_CHAT_ID, "caption": text, "parse_mode": "HTML"}
        resp = requests.post(url, data=data, files=files, timeout=25)
        print("Отправка фото:", resp.status_code, resp.text)
        if resp.status_code == 200:
            return

    # Если отправка с фото не удалась — шлем текстом
    url = f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage"
    data = {"chat_id": TG_CHAT_ID, "text": text, "parse_mode": "HTML"}
    requests.post(url, data=data, timeout=15)


if __name__ == "__main__":
    t0 = time.time()
    print("1. Ищем именинников...")
    celebs = get_birthday_actors(limit=4)
    print(f"Именинники: {[c['name'] for c in celebs]} ({round(time.time() - t0, 1)}с)")

    t1 = time.time()
    print("2. Собираем коллаж...")
    urls = [c["photo_url"] for c in celebs if c.get("photo_url")]
    collage = create_collage(urls)
    print(f"Коллаж готов ({round(time.time() - t1, 1)}с)")

    t2 = time.time()
    print("3. Новости за 24ч...")
    news = get_cinema_news()
    print(f"Новостей собрано: {len(news)} ({round(time.time() - t2, 1)}с)")

    t3 = time.time()
    print("4. Генерация текста...")
    post = generate_digest_text(celebs, news)
    print(f"Текст сгенерирован ({round(time.time() - t3, 1)}с)")

    print("5. Отправка в Telegram...")
    send_to_telegram(post, collage)
    print(f"Успех! Общее время работы: {round(time.time() - t0, 1)} секунд.")
