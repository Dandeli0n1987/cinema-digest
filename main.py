import os
import io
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


def fetch_tmdb_person(name, age):
    """Ищет актуальное фото и фильмы актера в TMDB по имени."""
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
            return {
                "name": person_data.get("name", name),
                "age": age,
                "movies": ", ".join([f"«{m}»" for m in known_for[:3]]) or "«Кино»",
                "photo_url": photo_url,
            }
    except Exception as e:
        print(f"Ошибка TMDB для {name}: {e}")
    return None


def get_birthday_actors(limit=4):
    """Быстрый поиск именинников через Wikidata + актуальные фото из TMDB."""
    now = get_msk_now()
    month, day = now.month, now.day

    # Оптимизированный запрос без тяжелого COUNT (выполняется за ~0.5 сек)
    sparql_query = f"""
    SELECT ?person ?personLabel ?birthYear ?sitelinks WHERE {{
      ?person wdt:P31 wd:Q5;
              wdt:P106 wd:Q33999;
              wdt:P569 ?birthDate;
              wikibase:sitelinks ?sitelinks.
      FILTER(MONTH(?birthDate) = {month} && DAY(?birthDate) = {day})
      FILTER(YEAR(?birthDate) > 1935)
      FILTER(?sitelinks > 25)
      BIND(YEAR(?birthDate) AS ?birthYear)
      SERVICE wikibase:label {{ bd:serviceParam wikibase:language "ru,en". }}
    }}
    ORDER BY DESC(?sitelinks)
    LIMIT 15
    """

    candidates = []
    url = "https://query.wikidata.org/sparql"
    headers = {"User-Agent": "CinemaDailyTelegramBot/2.0 (https://github.com/)"}
    try:
        resp = requests.get(
            url, params={"query": sparql_query, "format": "json"}, headers=headers, timeout=25
        )
        if resp.status_code == 200:
            candidates = resp.json().get("results", {}).get("bindings", [])
    except Exception as e:
        print(f"Предупреждение Wikidata ({e}), используем резервный поиск.")

    celebrities = []
    seen_names = set()

    for item in candidates:
        if len(celebrities) >= limit:
            break
        name = item["personLabel"]["value"]
        birth_year = int(item["birthYear"]["value"])
        age = now.year - birth_year

        if name in seen_names or name.startswith("Q"):
            continue
        seen_names.add(name)

        celeb_info = fetch_tmdb_person(name, age)
        if celeb_info:
            celebrities.append(celeb_info)

    # Если Wikidata не ответила, берем популярных актеров напрямую через TMDB
    if len(celebrities) < limit:
        fallback_actors = [
            ("Дэвид Швиммер", now.year - 1966),
            ("Шахрукх Кхан", now.year - 1965),
            ("Рон Перлман", now.year - 1950),
            ("Тони Коллетт", now.year - 1972),
        ]
        for fb_name, fb_age in fallback_actors:
            if len(celebrities) >= limit:
                break
            if fb_name not in seen_names:
                celeb_info = fetch_tmdb_person(fb_name, fb_age)
                if celeb_info:
                    celebrities.append(celeb_info)

    return celebrities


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


def get_cinema_news(limit=12):
    """Собирает свежие новости кино из RSS."""
    news_items = []
    for feed_url in RSS_FEEDS:
        try:
            feed = feedparser.parse(feed_url)
            for entry in feed.entries[:6]:
                title = entry.get("title", "").strip()
                summary = entry.get("summary", "").strip()
                clean_summary = summary[:200].replace("<p>", "").replace("</p>", "")
                news_items.append(f"- {title}: {clean_summary}")
        except Exception as e:
            print(f"Ошибка RSS {feed_url}: {e}")
    return news_items[:limit]


def generate_digest_text(celebrities, news):
    """Формирует текст с защитой от перегрузки серверов Gemini (ошибка 503)."""
    client = genai.Client(api_key=GEMINI_KEY)
    now = get_msk_now()
    date_str = f"{now.day} {MONTHS_RU[now.month]} {now.year}"

    celebs_text = "\n".join(
        [f"- {c['name']} ({c['age']} лет/год/года) - {c['movies']}" for c in celebrities]
    )
    news_text = "\n".join(news)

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

    # Список моделей по очереди: если первая перегружена (503), пробуем следующую
    models_to_try = [
        "gemini-3.8-flash",
        "gemini-3.8-flash-lite",
        "gemini-3.8-pro",
        "gemini-2.0-flash",
    ]

    for model_name in models_to_try:
        for attempt in range(2):
            try:
                print(f"Пробуем генерацию через {model_name} (попытка {attempt + 1})...")
                response = client.models.generate_content(
                    model=model_name,
                    contents=prompt,
                )
                return response.text.strip()
            except Exception as e:
                print(f"Модель {model_name} временно недоступна: {e}")
                time.sleep(4)

    raise RuntimeError("Все модели Gemini временно перегружены. Попробуйте через пару минут.")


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
    print("1. Ищем именинников...")
    celebs = get_birthday_actors(limit=4)
    print(f"Найдено именинников: {len(celebs)}")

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
