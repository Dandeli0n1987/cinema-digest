import os
import io
import re
import html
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

# Имя модели лучше задавать через переменную окружения (например, в workflow).
# Актуальные названия проверь в документации Google.
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")

RSS_FEEDS = [
    "https://www.film.ru/rss/news.xml",
    "https://www.kinomania.ru/rss/news",
]

NEWS_MAX_AGE_HOURS = 48   # новости старше этого возраста не берём
NEWS_LIMIT = 6            # сколько свежих новостей передаём модели
CELEBS_LIMIT = 4          # сколько именинников максимум
CANDIDATES_TO_CHECK = 40  # сколько кандидатов из Википедии проверяем в TMDB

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


# ---------------------------------------------------------------------------
# Именинники
# ---------------------------------------------------------------------------

def fetch_tmdb_person(name, age):
    """Ищет человека в TMDB и проверяет, что это действительно тот самый кинодеятель."""
    try:
        resp = requests.get(
            "https://api.themoviedb.org/3/search/person",
            params={"api_key": TMDB_KEY, "query": name, "language": "ru-RU"},
            timeout=10,
        ).json()

        surname = name.split()[-1].lower()

        for person in resp.get("results", [])[:3]:
            # Только люди кино: актёры, режиссёры, сценаристы
            if person.get("known_for_department") not in ("Acting", "Directing", "Writing"):
                continue
            # Защита от однофамильцев и случайных совпадений
            if surname not in person.get("name", "").lower():
                continue
            if not person.get("profile_path"):
                continue

            known = [m.get("title") or m.get("name") for m in person.get("known_for", [])]
            known = [k for k in known if k]
            if not known:
                continue

            return {
                "name": person["name"],
                "age": age,
                "popularity": person.get("popularity", 0),
                "movies": ", ".join(f"«{html.escape(m)}»" for m in known[:3]),
                "photo_url": f"https://image.tmdb.org/t/p/w780{person['profile_path']}",
            }
    except Exception as e:
        print(f"Ошибка TMDB для {name}: {e}")
    return None


def get_birthday_actors(limit=CELEBS_LIMIT):
    """Берёт именинников из Википедии, проверяет в TMDB и сортирует по популярности.
    Если людей нашлось меньше лимита, возвращает столько, сколько есть (без заглушек)."""
    now = get_msk_now()
    page_title = f"{now.day}_{MONTHS_RU[now.month]}"

    wiki_url = "https://ru.wikipedia.org/w/api.php"
    params = {
        "action": "parse",
        "page": page_title,
        "prop": "wikitext",
        "format": "json",
    }
    headers = {"User-Agent": "CinemaDailyTelegramBot/4.0"}

    candidates = []
    try:
        resp = requests.get(wiki_url, params=params, headers=headers, timeout=10).json()
        wikitext = resp.get("parse", {}).get("wikitext", {}).get("*", "")

        if "== Родились ==" in wikitext:
            births_section = wikitext.split("== Родились ==")[1].split("\n== ")[0]
        else:
            births_section = wikitext

        current_year = None
        cinema_keywords = ("актёр", "актриса", "кинорежиссёр", "режиссёр", "сценарист")

        for line in births_section.splitlines():
            year_match = re.search(r"\[\[19(\d{2})|\[\[20(\d{2})|\b(19\d{2}|20\d{2})\b", line)
            if line.startswith("*") and not line.startswith("**") and year_match:
                y_str = year_match.group(0).replace("[", "")
                y_digits = re.search(r"\d{4}", y_str)
                if y_digits:
                    current_year = int(y_digits.group(0))

            low_line = line.lower()
            if any(k in low_line for k in cinema_keywords) and ("ум." not in low_line and "†" not in low_line):
                links = re.findall(r"\[\[([^\]|]+)(?:\|([^\]]+))?\]\]", line)
                for target, label in links:
                    clean_target = target.strip()
                    if any(w in clean_target.lower() for w in ("год", "век", "кино", "театр", "премия", "ссср", "сша", "франц", "великобрит")):
                        continue
                    if "," in clean_target:
                        parts = [p.strip() for p in clean_target.split(",", 1)]
                        person_name = f"{parts[1]} {parts[0]}"
                    else:
                        person_name = label.strip() if label else clean_target

                    # Сегодня день рождения, поэтому возраст = текущий год - год рождения
                    if current_year and 1935 <= current_year <= 2010:
                        candidates.append((person_name, now.year - current_year))
                    break
    except Exception as e:
        print(f"Ошибка Wikipedia API: {e}")

    celebrities = []
    seen_names = set()

    for name, age in candidates[:CANDIDATES_TO_CHECK]:
        if name in seen_names:
            continue
        seen_names.add(name)
        info = fetch_tmdb_person(name, age)
        if info and info["name"] not in seen_names:
            seen_names.add(info["name"])
            celebrities.append(info)

    celebrities.sort(key=lambda x: x["popularity"], reverse=True)
    return celebrities[:limit]


def create_collage(photo_urls):
    """Создаёт коллаж из фото (1 крупное слева, остальные справа)."""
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


# ---------------------------------------------------------------------------
# Новости
# ---------------------------------------------------------------------------

def get_cinema_news(hours=NEWS_MAX_AGE_HOURS, limit=NEWS_LIMIT):
    """Собирает свежие новости кино из RSS. Записи без даты или старше `hours` часов пропускаются."""
    cutoff = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(hours=hours)
    items = []
    seen_titles = set()

    for feed_url in RSS_FEEDS:
        try:
            feed = feedparser.parse(feed_url)
        except Exception as e:
            print(f"Ошибка RSS {feed_url}: {e}")
            continue

        if not feed.entries:
            print(f"Пустая лента или недоступна: {feed_url}")
            continue

        for entry in feed.entries[:20]:
            if not getattr(entry, "published_parsed", None):
                continue  # без даты не берём: не можем проверить свежесть
            published = datetime.datetime(*entry.published_parsed[:6], tzinfo=datetime.timezone.utc)
            if published < cutoff:
                continue

            title = entry.get("title", "").strip()
            if not title or title.lower() in seen_titles:
                continue
            seen_titles.add(title.lower())

            summary = re.sub(r"<[^>]+>", "", entry.get("summary", "")).strip()
            items.append({
                "title": title,
                "summary": summary[:300],
                "published": published,
            })

    items.sort(key=lambda x: x["published"], reverse=True)
    return items[:limit]


def build_fallback_news_block(news):
    """Запасной вариант без модели: просто заголовки свежих новостей."""
    lines = [f"• <b>{html.escape(n['title'].rstrip('.'))}.</b>" for n in news[:3]]
    return "\n".join(lines)


def generate_news_block(news):
    """Просит модель выбрать до 3 новостей и кратко их описать, используя только переданные факты.
    Возвращает готовый текст блока или запасной вариант."""
    if not news:
        return ""

    client = genai.Client(api_key=GEMINI_KEY)

    news_text = "\n".join(
        f"{i}. {n['title']} — {n['summary']}" for i, n in enumerate(news, start=1)
    )

    prompt = f"""
Ниже список свежих новостей кино. Выбери до трёх самых значимых и напиши по одной строке на каждую
строго в формате:
• <b>Суть новости в 5–8 словах.</b> Одно короткое предложение с деталями из описания.

Правила:
- Используй только факты из списка ниже. Не добавляй дат, имён, названий и деталей, которых там нет.
- Если в описании нет подробностей, оставь только жирную часть с сутью.
- Используй только теги <b>, <i>, <u>. Никаких вступлений и заключений, только строки с новостями.

НОВОСТИ:
{news_text}
"""

    models_to_try = [GEMINI_MODEL]
    try:
        for m in client.models.list():
            name = m.name.replace("models/", "")
            if "gemini" in name and ("flash" in name or "pro" in name):
                if all(skip not in name for skip in ("tts", "image", "vision", "embedding", "audio", "live")):
                    if name not in models_to_try:
                        models_to_try.append(name)
    except Exception as e:
        print("Ошибка получения списка моделей:", e)

    for model_name in models_to_try[:4]:
        for attempt in range(2):
            try:
                response = client.models.generate_content(model=model_name, contents=prompt)
                text = (response.text or "").strip() if response else ""
                text = re.sub(r"^```[a-z]*\n?|```$", "", text).strip()
                if text and "•" in text:
                    return text
            except Exception as e:
                err_str = str(e)
                print(f"Ошибка модели {model_name}: {err_str[:200]}")
                if "404" in err_str or "NOT_FOUND" in err_str:
                    break
                time.sleep(3)

    return build_fallback_news_block(news)


# ---------------------------------------------------------------------------
# Сборка и отправка
# ---------------------------------------------------------------------------

def build_post(date_str, celebs, news_block):
    """Собирает пост в коде. Модель здесь не участвует, поэтому именинники не искажаются."""
    parts = [f"🗓 Кинодень: {date_str}"]

    if news_block:
        parts += ["", "— Новостной дайджест:", news_block]

    if celebs:
        parts += ["", "— Именинники дня:"]
        for c in celebs:
            parts.append(
                f"• <u>{html.escape(c['name'])} (<i>{c['age']} {age_word(c['age'])}</i>)</u> - {c['movies']}"
            )

    return "\n".join(parts)


def strip_tags(text):
    return re.sub(r"</?(b|i|u)>", "", text)


def tg_send_message(text):
    url = f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage"
    data = {"chat_id": TG_CHAT_ID, "text": text, "parse_mode": "HTML"}
    resp = requests.post(url, data=data, timeout=20)
    if resp.status_code == 400:
        # Если Telegram не принял HTML, отправляем без разметки
        print("HTML не принят, отправляю без разметки:", resp.text)
        data = {"chat_id": TG_CHAT_ID, "text": strip_tags(text)}
        resp = requests.post(url, data=data, timeout=20)
    print("sendMessage:", resp.status_code, resp.text[:200])
    resp.raise_for_status()


def tg_send_photo(collage_bytes, caption=""):
    url = f"https://api.telegram.org/bot{TG_TOKEN}/sendPhoto"
    data = {"chat_id": TG_CHAT_ID}
    if caption:
        data.update({"caption": caption, "parse_mode": "HTML"})

    collage_bytes.seek(0)
    files = {"photo": ("collage.jpg", collage_bytes, "image/jpeg")}
    resp = requests.post(url, data=data, files=files, timeout=30)

    if resp.status_code == 400 and caption:
        print("HTML в подписи не принят, отправляю без разметки:", resp.text)
        data = {"chat_id": TG_CHAT_ID, "caption": strip_tags(caption)}
        collage_bytes.seek(0)
        files = {"photo": ("collage.jpg", collage_bytes, "image/jpeg")}
        resp = requests.post(url, data=data, files=files, timeout=30)

    print("sendPhoto:", resp.status_code, resp.text[:200])
    resp.raise_for_status()


def send_post(text, collage_bytes):
    """Если текст помещается в подпись (до 1024 символов), отправляем фото с подписью.
    Иначе фото отдельно, а текст отдельным сообщением. Текст никогда не обрезается."""
    if collage_bytes and len(text) <= 1024:
        tg_send_photo(collage_bytes, caption=text)
    elif collage_bytes:
        tg_send_photo(collage_bytes)
        tg_send_message(text)
    else:
        tg_send_message(text)


if __name__ == "__main__":
    now = get_msk_now()
    date_str = f"{now.day} {MONTHS_RU[now.month]} {now.year}"

    print("1. Ищем именинников...")
    celebs = get_birthday_actors()
    print(f"Найдено именинников: {len(celebs)} -> {[c['name'] for c in celebs]}")

    print("2. Собираем коллаж...")
    photo_urls = [c["photo_url"] for c in celebs if c.get("photo_url")]
    collage = create_collage(photo_urls) if photo_urls else None

    print("3. Читаем свежие новости...")
    news = get_cinema_news()
    print(f"Свежих новостей: {len(news)}")
    for n in news:
        print("  -", n["published"].isoformat(), n["title"])

    print("4. Готовим новостной блок...")
    news_block = generate_news_block(news)

    post_text = build_post(date_str, celebs, news_block)
    print("\n", post_text, "\n")

    if not celebs and not news_block:
        print("Нечего публиковать сегодня. Пост пропущен.")
    else:
        print("5. Отправляем в Telegram...")
        send_post(post_text, collage)
        print("Готово!")
