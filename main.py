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

# Надежные RSS-источники, которые НЕ блокируют серверы GitHub и отдают новости за 24ч
RSS_FEEDS = [
    # Google Новости (Кино и сериалы на русском строго за последние 24 часа - параметр when:1d)
    "https://news.google.com/rss/search?q=(кино+OR+сериал+OR+фильм+OR+актер+OR+трейлер+OR+прокат)+when:1d&hl=ru&gl=RU&ceid=RU:ru",
    # Зарубежные первоисточники (Gemini сама переведет самые громкие мировые инфоповоды)
    "https://variety.com/v/film/feed/",
    "https://deadline.com/v/film/feed/",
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
    """Ищет актера в TMDB, переводит имя/фильмы на русский и отдает рейтинг популярности."""
    try:
        tmdb_url = "https://api.themoviedb.org/3/search/person"
        tmdb_params = {"api_key": TMDB_KEY, "query": name, "language": "ru-RU"}
        resp = requests.get(tmdb_url, params=tmdb_params, timeout=10).json()
        results = resp.get("results", [])

        if results and results[0].get("profile_path"):
            person_data = results[0]
            # Отсекаем совсем малоизвестных людей
            if person_data.get("popularity", 0) < 3.0:
                return None

            photo_url = f"https://image.tmdb.org/t/p/w780{person_data['profile_path']}"
            known_for = [
                m.get("title") or m.get("name")
                for m in person_data.get("known_for", [])
                if m.get("title") or m.get("name")
            ]
            if not known_for:
                return None

            ru_name = person_data.get("name", name)
            # Если TMDB вернул имя латиницей, пробуем достать русское имя из карточки персоны
            if re.search(r"[a-zA-Z]", ru_name):
                person_id = person_data["id"]
                details = requests.get(
                    f"https://api.themoviedb.org/3/person/{person_id}",
                    params={"api_key": TMDB_KEY, "language": "ru-RU"},
                    timeout=10,
                ).json()
                for aka in details.get("also_known_as", []):
                    if re.search(r"[а-яА-ЯёЁ]", aka):
                        ru_name = aka
                        break

            return {
                "id": person_data["id"],
                "name": ru_name,
                "age": age,
                "popularity": person_data.get("popularity", 0),
                "movies": ", ".join([f"«{m}»" for m in known_for[:3]]),
                "photo_url": photo_url,
            }
    except Exception as e:
        print(f"Ошибка TMDB для {name}: {e}")
    return None


def get_birthday_actors(limit=4):
    """Ищет именинников в Английской и Русской Википедии, чтобы не упустить сериальных звезд."""
    now = get_msk_now()
    candidates = []
    headers = {"User-Agent": "CinemaDailyTelegramBot/4.0"}

    # 1. Английская Википедия (идеально структурирована, содержит всех звезд сериалов)
    en_page = f"{MONTHS_EN[now.month]}_{now.day}"
    try:
        resp = requests.get(
            "https://en.wikipedia.org/w/api.php",
            params={"action": "parse", "page": en_page, "prop": "wikitext", "format": "json"},
            headers=headers,
            timeout=10,
        ).json()
        wikitext = resp.get("parse", {}).get("wikitext", {}).get("*", "")
        births = wikitext.split("==Births==")[1].split("==")[0] if "==Births==" in wikitext else (
            wikitext.split("== Births ==")[1].split("==")[0] if "== Births ==" in wikitext else wikitext
        )

        en_keywords = ("actor", "actress", "filmmaker", "director", "screenwriter")
        for line in births.splitlines():
            low = line.lower()
            if line.startswith("*") and any(k in low for k in en_keywords) and "(d." not in low and "died" not in low:
                year_m = re.search(r"\b(19[4-9]\d|200\d)\b", line)
                links = re.findall(r"\[\[([^\]|]+)(?:\|([^\]]+))?\]\]", line)
                if year_m and links:
                    birth_year = int(year_m.group(1))
                    # Первая ссылка после года — это всегда имя человека
                    for target, label in links:
                        if not target.strip().isdigit():
                            candidates.append((label or target, now.year - birth_year))
                            break
    except Exception as e:
        print(f"Ошибка EN Wiki: {e}")

    # 2. Русская Википедия (в дополнение для российских и советских актеров)
    ru_page = f"{now.day}_{MONTHS_RU[now.month]}"
    try:
        resp = requests.get(
            "https://ru.wikipedia.org/w/api.php",
            params={"action": "parse", "page": ru_page, "prop": "wikitext", "format": "json"},
            headers=headers,
            timeout=10,
        ).json()
        wikitext = resp.get("parse", {}).get("wikitext", {}).get("*", "")
        births = wikitext.split("== Родились ==")[1].split("== ")[0] if "== Родились ==" in wikitext else wikitext

        current_year = None
        ru_keywords = ("актёр", "актриса", "режиссёр", "сценарист")
        for line in births.splitlines():
            ym = re.search(r"\b(19[4-9]\d|200\d)\b", line)
            if line.startswith("*") and not line.startswith("**") and ym:
                current_year = int(ym.group(1))
            low = line.lower()
            if any(k in low for k in ru_keywords) and "ум." not in low and "†" not in low and current_year:
                links = re.findall(r"\[\[([^\]|]+)(?:\|([^\]]+))?\]\]", line)
                for target, label in links:
                    if not any(w in target.lower() for w in ("год", "кино", "театр", "премия", "сша", "ссср")):
                        name = f"{target.split(',')[1].strip()} {target.split(',')[0].strip()}" if "," in target else (label or target)
                        candidates.append((name, now.year - current_year))
                        break
    except Exception as e:
        print(f"Ошибка RU Wiki: {e}")

    celebrities = []
    seen_ids = set()
    seen_queries = set()

    # Проверяем кандидатов в TMDB и выбираем самых популярных в мире
    for name, age in candidates[:65]:
        clean_name = name.strip()
        if clean_name in seen_queries:
            continue
        seen_queries.add(clean_name)

        info = fetch_tmdb_person(clean_name, age)
        if info and info["id"] not in seen_ids:
            seen_ids.add(info["id"])
            celebrities.append(info)

    # Сортируем строго по популярности в TMDB (сериальные звезды и голливудские топы будут первыми)
    celebrities.sort(key=lambda x: x["popularity"], reverse=True)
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


def get_cinema_news(limit=15):
    """Собирает реальные новости кино СТРОГО за последние 24 часа."""
    news_items = []
    now_utc = datetime.datetime.now(datetime.timezone.utc)
    cutoff_time = now_utc - datetime.timedelta(hours=24)

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
    }

    for feed_url in RSS_FEEDS:
        try:
            resp = requests.get(feed_url, headers=headers, timeout=15)
            feed = feedparser.parse(resp.content)

            for entry in feed.entries[:12]:
                # Проверяем время выхода новости (строго не старше 24 часов)
                if hasattr(entry, "published_parsed") and entry.published_parsed:
                    pub_dt = datetime.datetime.fromtimestamp(
                        calendar.timegm(entry.published_parsed), tz=datetime.timezone.utc
                    )
                    if pub_dt < cutoff_time:
                        continue

                title = entry.get("title", "").strip()
                # Убираем хвост вида " - Кинопоиск" в конце заголовков Google News
                if " - " in title:
                    title = title.rsplit(" - ", 1)[0].strip()

                summary = re.sub(r"<[^>]+>", "", entry.get("summary", "")).strip()
                if title and len(title) > 15:
                    news_items.append({"title": title, "summary": summary[:220]})
        except Exception as e:
            print(f"Ошибка RSS {feed_url}: {e}")

    print(f"Собрано свежих новостей за 24 часа: {len(news_items)}")
    return news_items[:limit]


def build_fallback_digest(date_str, celebrities, news):
    """Запасной генератор текста на случай 503 у Gemini."""
    lines = [f"🗓 Кинодень: {date_str}", "", "— Новостной дайджест:"]
    for item in news[:3]:
        title = item["title"].rstrip(".")
        lines.append(f"• <b>{title}.</b>")

    lines.append("")
    lines.append("— Именинники дня:")
    for c in celebrities:
        w = age_word(c["age"])
        lines.append(f"• <u>{c['name']} (<i>{c['age']} {w}</i>)</u> - {c['movies']}")

    return "\n".join(lines)


def generate_digest_text(celebrities, news):
    """Генерирует пост строго по реальным фактам за 24 часа без воды."""
    client = genai.Client(api_key=GEMINI_KEY)
    now = get_msk_now()
    date_str = f"{now.day} {MONTHS_RU[now.month]} {now.year}"

    celebs_text = "\n".join(
        [f"- {c['name']} ({c['age']} {age_word(c['age'])}) - {c['movies']}" for c in celebrities]
    )
    news_text = "\n".join([f"- {n['title']} ({n['summary']})" for n in news])

    prompt = f"""
Ты — шеф-редактор новостного Telegram-канала о кино. Составь дайджест строго по шаблону ниже.

ДАТА: {date_str}

РЕАЛЬНЫЕ НОВОСТИ ЗА ПОСЛЕДНИЕ 24 ЧАСА (выбери РОВНО 3 самые громкие и конкретные):
{news_text}

ИМЕНИННИКИ СЕГОДНЯ (перечисли всех по порядку):
{celebs_text}

СТРОГИЙ ШАБЛОН ОТВЕТА (используй только HTML-теги Telegram <b>, <i>, <u>):

🗓 Кинодень: {date_str}

— Новостной дайджест:
• <b>[Конкретный факт первой новости с именами и названием проекта].</b> [Короткая деталь или дата].
• <b>[Конкретный факт второй новости с именами и названием проекта].</b> [Короткая деталь или дата].
• <b>[Конкретный факт третьей новости с именами и названием проекта].</b> [Короткая деталь или дата].

— Именинники дня:
• <u>[Имя Фамилия на русском] (<i>[возраст: год/года/лет]</i>)</u> - [2-3 лучших фильма/сериала в кавычках «» через запятую]

ЖЕСТКИЕ ПРАВИЛА ДЛЯ НОВОСТЕЙ:
1. КАТЕГОРИЧЕСКИ ЗАПРЕЩЕНО выдумывать новости или писать абстрактную воду ("начал подготовку к съемкам", "сыграет в байопике" без названия).
2. Бери ТОЛЬКО реальные факты из предоставленного списка выше. Обязательно указывай точные названия фильмов/сериалов в кавычках «», имена актеров/режиссеров, суммы сборов или точные даты, которые есть в исходнике. Если новость на английском — качественно переведи на русский.
3. Ровно 3 новости, каждая в 1-2 коротких емких предложениях.
4. Общая длина всего поста — до 900 символов.
"""

    available_models = ["gemini-3.8-flash"]
    try:
        for m in client.models.list():
            name = m.name.replace("models/", "")
            if "gemini" in name and ("flash" in name or "pro" in name):
                if all(skip not in name for skip in ("tts", "image", "vision", "embedding", "audio", "live")):
                    if name not in available_models:
                        available_models.append(name)
    except Exception as e:
        print("Ошибка получения списка моделей:", e)

    for model_name in available_models[:5]:
        for attempt in range(2):
            try:
                response = client.models.generate_content(
                    model=model_name,
                    contents=prompt,
                )
                if response and response.text:
                    return response.text.strip()
            except Exception as e:
                err_str = str(e)
                if "404" in err_str or "NOT_FOUND" in err_str:
                    break
                time.sleep(3)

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
    print("1. Ищем именинников (EN + RU Wiki -> TMDB)...")
    celebs = get_birthday_actors(limit=4)
    print(f"Найдено именинников: {len(celebs)} -> {[c['name'] for c in celebs]}")

    print("2. Собираем коллаж из фото...")
    photo_urls = [c["photo_url"] for c in celebs if c.get("photo_url")]
    collage = create_collage(photo_urls)

    print("3. Читаем свежие новости кино строго за 24 часа...")
    news = get_cinema_news()
    for n in news[:5]:
        print("  Новость:", n["title"])

    print("4. Генерируем текст...")
    post_text = generate_digest_text(celebs, news)
    print("\n", post_text, "\n")

    print("5. Отправляем в Telegram...")
    send_to_telegram(post_text, collage)
    print("Готово!")
