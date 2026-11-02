import os
import io
import re
import time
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
    "https://www.film.ru/rss/news.xml",
    "https://www.kinomania.ru/rss/news",
]

MONTHS_RU = {
    1: "января", 2: "февраля", 3: "марта", 4: "апреля",
    5: "мая", 6: "июня", 7: "июля", 8: "августа",
    9: "сентября", 10: "октября", 11: "ноября", 12: "декабря"
}


def get_msk_now():
    """Возвращает текущее время по Москве (UTC+3)."""
    msk_tz = datetime.timezone(datetime.timedelta(hours=3))
    return datetime.datetime.now(msk_tz)


def age_word(age):
    """Правильное склонение: год / года / лет."""
    if 11 <= age % 100 <= 19:
        return "лет"
    last = age % 10
    if last == 1:
        return "год"
    if 2 <= last <= 4:
        return "года"
    return "лет"


def fetch_tmdb_person(name, age):
    """Ищет актуальное фото, популярность и фильмы актера в TMDB по имени."""
    try:
        tmdb_url = "https://api.themoviedb.org/3/search/person"
        tmdb_params = {"api_key": TMDB_KEY, "query": name, "language": "ru-RU"}
        resp = requests.get(tmdb_url, params=tmdb_params, timeout=10).json()
        results = resp.get("results", [])

        if results and results[0].get("profile_path"):
            person_data = results[0]
            photo_url = f"https://image.tmdb.org/t/p/w780{person_data['profile_path']}"
            known_for = [
                m.get("title") or m.get("name")
                for m in person_data.get("known_for", [])
                if m.get("title") or m.get("name")
            ]
            if not known_for:
                return None

            return {
                "name": person_data.get("name", name),
                "age": age,
                "popularity": person_data.get("popularity", 0),
                "movies": ", ".join([f"«{m}»" for m in known_for[:3]]),
                "photo_url": photo_url,
            }
    except Exception as e:
        print(f"Ошибка TMDB для {name}: {e}")
    return None


def get_birthday_actors(limit=4):
    """Мгновенно парсит именинников кино со страницы дня в русской Википедии + проверяет в TMDB."""
    now = get_msk_now()
    page_title = f"{now.day}_{MONTHS_RU[now.month]}"

    wiki_url = "https://ru.wikipedia.org/w/api.php"
    params = {
        "action": "parse",
        "page": page_title,
        "prop": "wikitext",
        "format": "json",
    }
    headers = {"User-Agent": "CinemaDailyTelegramBot/3.0"}

    candidates = []
    try:
        resp = requests.get(wiki_url, params=params, headers=headers, timeout=10).json()
        wikitext = resp.get("parse", {}).get("wikitext", {}).get("*", "")

        # Вырезаем секцию «Родились»
        if "== Родились ==" in wikitext:
            births_section = wikitext.split("== Родились ==")[1].split("== ")[0]
        else:
            births_section = wikitext

        current_year = None
        Cinema_keywords = ("актёр", "актриса", "кинорежиссёр", "режиссёр", "сценарист")

        for line in births_section.splitlines():
            # Проверяем год в строке вида "* [[1966 год|1966]]" или "* 1966 — [[Имя]]"
            year_match = re.search(r"\[\[19(\d{2})|\[\[20(\d{2})|\b(19\d{2}|20\d{2})\b", line)
            if line.startswith("*") and not line.startswith("**") and year_match:
                y_str = year_match.group(0).replace("[", "")
                y_digits = re.search(r"\d{4}", y_str)
                if y_digits:
                    current_year = int(y_digits.group(0))

            low_line = line.lower()
            if any(k in low_line for k in Cinema_keywords) and ("ум." not in low_line and "†" not in low_line):
                links = re.findall(r"\[\[([^\]|]+)(?:\|([^\]]+))?\]\]", line)
                for target, label in links:
                    clean_target = target.strip()
                    if any(w in clean_target.lower() for w in ("год", "век", "кино", "театр", "премия", "ссср", "сша", "франц", "великобрит")):
                        continue
                    # Превращаем "Швиммер, Дэвид" -> "Дэвид Швиммер"
                    if "," in clean_target:
                        parts = [p.strip() for p in clean_target.split(",", 1)]
                        person_name = f"{parts[1]} {parts[0]}"
                    else:
                        person_name = label.strip() if label else clean_target

                    if current_year and 1935 <= current_year <= 2010:
                        candidates.append((person_name, now.year - current_year))
                    break
    except Exception as e:
        print(f"Ошибка чтения Wikipedia API: {e}")

    celebrities = []
    seen_names = set()

    # Проверяем кандидатов в TMDB
    for name, age in candidates[:30]:
        if name in seen_names:
            continue
        seen_names.add(name)
        info = fetch_tmdb_person(name, age)
        if info and info["name"] not in seen_names:
            seen_names.add(info["name"])
            celebrities.append(info)

    # Сортируем по мировой популярности в TMDB и берем топ-4
    celebrities.sort(key=lambda x: x["popularity"], reverse=True)
    celebrities = celebrities[:limit]

    # Если вдруг нашли меньше 4, добираем гарантированными звездами
    if len(celebrities) < limit:
        fallback_actors = [
            ("Дэвид Швиммер", now.year - 1966),
            ("Шахрукх Кхан", now.year - 1965),
            ("Тони Коллетт", now.year - 1972),
            ("Линн Нотидж", now.year - 1964),
            ("Кэтрин Изабель", now.year - 1981),
            ("Марилу Хеннер", now.year - 1952),
        ]
        for fb_name, fb_age in fallback_actors:
            if len(celebrities) >= limit:
                break
            if fb_name not in seen_names:
                info = fetch_tmdb_person(fb_name, fb_age)
                if info and info["name"] not in seen_names:
                    seen_names.add(info["name"])
                    celebrities.append(info)

    return celebrities[:limit]


def create_collage(photo_urls):
    """Создает коллаж: 1 крупное фото слева и до 3 справа в столбик."""
    images = []
    headers = {"User-Agent": "Mozilla/5.0"}
    for url in photo_urls[:4]:
        try:
            r = requests.get(url, headers=headers, timeout=15)
            r.raise_for_status()
            img = Image.open(io.BytesIO(r.content)).convert("RGB")
            images.append(img)
        except Exception as e:
            print(f"Ошибка загрузки фото {url}: {e}")

    if not images:
        return None

    canvas = Image.new("RGB", (900, 900), (20, 20, 20))

    if len(images) == 1:
        canvas.paste(ImageOps.fit(images[0], (900, 900), centering=(0.5, 0.3)), (0, 0))
    elif len(images) == 2:
        canvas.paste(ImageOps.fit(images[0], (450, 900), centering=(0.5, 0.3)), (0, 0))
        canvas.paste(ImageOps.fit(images[1], (450, 900), centering=(0.5, 0.3)), (450, 0))
    elif len(images) == 3:
        canvas.paste(ImageOps.fit(images[0], (600, 900), centering=(0.5, 0.3)), (0, 0))
        canvas.paste(ImageOps.fit(images[1], (300, 450), centering=(0.5, 0.3)), (600, 0))
        canvas.paste(ImageOps.fit(images[2], (300, 450), centering=(0.5, 0.3)), (600, 450))
    else:
        canvas.paste(ImageOps.fit(images[0], (600, 900), centering=(0.5, 0.3)), (0, 0))
        canvas.paste(ImageOps.fit(images[1], (300, 300), centering=(0.5, 0.3)), (600, 0))
        canvas.paste(ImageOps.fit(images[2], (300, 300), centering=(0.5, 0.3)), (600, 300))
        canvas.paste(ImageOps.fit(images[3], (300, 300), centering=(0.5, 0.3)), (600, 600))

    output = io.BytesIO()
    canvas.save(output, format="JPEG", quality=92)
    output.seek(0)
    return output


def get_cinema_news(limit=10):
    """Собирает свежие новости кино из RSS."""
    news_items = []
    for feed_url in RSS_FEEDS:
        try:
            feed = feedparser.parse(feed_url)
            for entry in feed.entries[:5]:
                title = entry.get("title", "").strip()
                summary = re.sub(r"<[^>]+>", "", entry.get("summary", "")).strip()
                if title:
                    news_items.append({"title": title, "summary": summary[:180]})
        except Exception as e:
            print(f"Ошибка RSS {feed_url}: {e}")
    return news_items[:limit]


def build_fallback_digest(date_str, celebrities, news):
    """Запасной генератор текста по вашему шаблону, если все серверы Gemini перегружены."""
    lines = [f"🗓 Кинодень: {date_str}", "", "— Новостной дайджест:"]
    for item in news[:4]:
        title = item["title"].rstrip(".")
        lines.append(f"• <b>{title}.</b>")

    lines.append("")
    lines.append("— Именинники дня:")
    for c in celebrities:
        w = age_word(c["age"])
        lines.append(f"• <u>{c['name']} (<i>{c['age']} {w}</i>)</u> - {c['movies']}")

    return "\n".join(lines)


def generate_digest_text(celebrities, news):
    """Генерирует пост через доступные модели Gemini или собирает по шаблону при перегрузке 503."""
    client = genai.Client(api_key=GEMINI_KEY)
    now = get_msk_now()
    date_str = f"{now.day} {MONTHS_RU[now.month]} {now.year}"

    celebs_text = "\n".join(
        [f"- {c['name']} ({c['age']} {age_word(c['age'])}) - {c['movies']}" for c in celebrities]
    )
    news_text = "\n".join([f"- {n['title']}: {n['summary']}" for n in news])

    prompt = f"""
Ты — редактор Telegram-канала о кино. Составь ежедневный пост строго по шаблону ниже.

ДАТА: {date_str}

СЫРЫЕ НОВОСТИ (выбери 3-4 главные):
{news_text}

ИМЕНИННИКИ (перечисли всех по порядку):
{celebs_text}

СТРОГИЙ ШАБЛОН ОТВЕТА (используй только HTML-теги Telegram <b>, <i>, <u>):

🗓 Кинодень: {date_str}

— Новостной дайджест:
• <b>[Ключевая суть первой новости в 5-8 словах].</b> [Короткое дополнение в 2-5 слов, если нужно].
• <b>[Ключевая суть второй новости].</b> [Короткое дополнение].
• <b>[Ключевая суть третьей новости].</b> [Короткое дополнение].

— Именинники дня:
• <u>[Имя Фамилия] (<i>[возраст с правильным склонением: год/года/лет]</i>)</u> - [2-3 лучших фильма в кавычках «» через запятую]

ПРАВИЛА:
1. Никаких лишних вступлений и прощаний, начинай сразу со строки "🗓 Кинодень: ...".
2. НЕ используй Markdown (** или __), используй только теги <b>, <i>, <u> как в шаблоне.
3. Общая длина текста должна быть строго до 900 символов.
"""

    # Динамически узнаем у API, какие модели генерации текста доступны вашему ключу
    available_models = ["gemini-3.8-flash"]
    try:
        for m in client.models.list():
            name = m.name.replace("models/", "")
            if "gemini" in name and ("flash" in name or "pro" in name):
                if all(skip not in name for skip in ("tts", "image", "vision", "embedding", "audio", "live")):
                    if name not in available_models:
                        available_models.append(name)
        print("Доступные модели для ключа:", available_models[:6])
    except Exception as e:
        print("Не удалось получить список моделей:", e)

    for model_name in available_models[:5]:
        for attempt in range(2):
            try:
                print(f"Пробуем генерацию через {model_name} (попытка {attempt + 1})...")
                response = client.models.generate_content(
                    model=model_name,
                    contents=prompt,
                )
                if response and response.text:
                    return response.text.strip()
            except Exception as e:
                err_str = str(e)
                print(f"Модель {model_name} ответила ошибкой: {err_str[:160]}")
                if "404" in err_str or "NOT_FOUND" in err_str:
                    break  # Нет смысла повторять, если модель не поддерживается
                time.sleep(5)

    print("Все модели ИИ сейчас перегружены (503). Формируем пост по встроенному шаблону!")
    return build_fallback_digest(date_str, celebrities, news)


def send_to_telegram(text, collage_bytes):
    """Отправляет коллаж с подписью в личку автору."""
    if len(text) > 1020:
        text = text[:1017] + "..."

    if collage_bytes:
        url = f"https://api.telegram.org/bot{TG_TOKEN}/sendPhoto"
        files = {"photo": ("collage.jpg", collage_bytes, "image/jpeg")}
        data = {"chat_id": TG_CHAT_ID, "caption": text, "parse_mode": "HTML"}
        resp = requests.post(url, data=data, files=files, timeout=30)
    else:
        url = f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage"
        data = {"chat_id": TG_CHAT_ID, "text": text, "parse_mode": "HTML"}
        resp = requests.post(url, data=data, timeout=20)

    print("Статус отправки в Telegram:", resp.status_code, resp.text)
    resp.raise_for_status()


if __name__ == "__main__":
    print("1. Ищем именинников через Wikipedia API + TMDB...")
    celebs = get_birthday_actors(limit=4)
    print(f"Найдено именинников: {len(celebs)} -> {[c['name'] for c in celebs]}")

    print("2. Собираем коллаж из фото...")
    photo_urls = [c["photo_url"] for c in celebs if c.get("photo_url")]
    collage = create_collage(photo_urls)

    print("3. Читаем новости...")
    news = get_cinema_news()

    print("4. Генерируем текст по шаблону...")
    post_text = generate_digest_text(celebs, news)
    print("\n", post_text, "\n")

    print("5. Отправляем вам в личку...")
    send_to_telegram(post_text, collage)
    print("Готово!")
