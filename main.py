import os
import io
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
    msk_tz = datetime.timezone(datetime.timedelta(hours=3))
    return datetime.datetime.now(msk_tz)


def get_birthday_actors(limit=4):
    now = get_msk_now()
    month, day = now.month, now.day

    sparql_query = f"""
    SELECT ?person ?personLabel ?birthYear (COUNT(DISTINCT ?sitelink) AS ?popularity) WHERE {{
      ?person wdt:P31 wd:Q5;
              wdt:P106 ?occupation;
              wdt:P569 ?birthDate.
      VALUES ?occupation {{ wd:Q33999 wd:Q2526255 }}
      FILTER(MONTH(?birthDate) = {month} && DAY(?birthDate) = {day})
      FILTER(YEAR(?birthDate) > 1935)
      BIND(YEAR(?birthDate) AS ?birthYear)
      ?sitelink schema:about ?person.
      SERVICE wikibase:label {{ bd:serviceParam wikibase:language "ru,en". }}
    }}
    GROUP BY ?person ?personLabel ?birthYear
    ORDER BY DESC(?popularity)
    LIMIT 15
    """

    url = "https://query.wikidata.org/sparql"
    headers = {"User-Agent": "CinemaDailyTelegramBot/1.0"}
    
    candidates = []
    try:
        resp = requests.get(
            url, params={"query": sparql_query, "format": "json"}, headers=headers, timeout=30
        )
        candidates = resp.json().get("results", {}).get("bindings", [])
    except Exception as e:
        print(f"Предупреждение: не удалось запросить Wikidata ({e}), используем резерв.")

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

        try:
            tmdb_url = "https://api.themoviedb.org/3/search/person"
            tmdb_params = {"api_key": TMDB_KEY, "query": name, "language": "ru-RU"}
            tmdb_resp = requests.get(tmdb_url, params=tmdb_params, timeout=10).json()
            results = tmdb_resp.get("results", [])

            if results and results[0].get("profile_path"):
                person_data = results[0]
                photo_url = f"https://image.tmdb.org/t/p/w780{person_data['profile_path']}"
                known_for = [
                    m.get("title") or m.get("name")
                    for m in person_data.get("known_for", [])
                    if m.get("title") or m.get("name")
                ]

                celebrities.append(
                    {
                        "name": person_data.get("name", name),
                        "age": age,
                        "movies": ", ".join([f"«{m}»" for m in known_for[:3]]),
                        "photo_url": photo_url,
                    }
                )
        except Exception as e:
            print(f"Ошибка TMDB для {name}: {e}")

    # Резерв на случай, если Wikidata не ответила или вернула пустоту
    if not celebrities:
        fallback_actors = [
            {"name": "Леонардо ДиКаприо", "age": 51, "movies": "«Начало», «Остров проклятых»", "photo_url": "https://image.tmdb.org/t/p/w780/wo2hJpn04vbtmh0B9utCFdsQhxM.jpg"},
            {"name": "Киллиан Мерфи", "age": 50, "movies": "«Оппенгеймер», «Острые козырьки»", "photo_url": "https://image.tmdb.org/t/p/w780/ll8xtZueqO3Z229jS0xP33U4U1P.jpg"},
            {"name": "Скарлетт Йоханссон", "age": 41, "movies": "«Мстители», «История о супружестве»", "photo_url": "https://image.tmdb.org/t/p/w780/6NsMbJXRlDZuDzatN2akFdGuTvx.jpg"},
            {"name": "Райан Гослинг", "age": 45, "movies": "«Барби», «Ла-Ла Ленд»", "photo_url": "https://image.tmdb.org/t/p/w780/lyuyhehm4v0Z7rK7qB2yO6n08P.jpg"}
        ]
        celebrities = fallback_actors[:limit]

    return celebrities


def create_collage(photo_urls):
    images = []
    for url in photo_urls[:4]:
        try:
            r = requests.get(url, timeout=10)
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

    # Используем актуальную модель gemini-2.5-flash (или gemini-1.5-flash)
    response = client.models.generate_content(
        model="gemini-2.5-flash",
        contents=prompt,
    )
    return response.text.strip()


def send_to_telegram(text, collage_bytes):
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

    print("2. Собираем коллаж из фото...")
    photo_urls = [c["photo_url"] for c in celebs if c.get("photo_url")]
    collage = create_collage(photo_urls)

    print("3. Читаем новости...")
    news = get_cinema_news()

    print("4. Генерируем текст по шаблону...")
    post_text = generate_digest_text(celebs, news)
    print("\n--- СГЕНЕРИРОВАННЫЙ ТЕКСТ ---\n", post_text, "\n---------------------------\n")

    print("5. Отправляем вам в личку...")
    send_to_telegram(post_text, collage)
    print("Готово!")
