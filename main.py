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

TG_CHANNEL_URL = "https://t.me/s/kinopoisk_soon"

SKIP_WORDS = (
    "постер", "кадр", "фотосесси", "обложк", "мем", "розыгрыш",
    "конкурс", "подпиш", "реклам", "промокод", "тест:", "угадай",
    "викторин", "стикер", "обои", "тизер-постер", "в этот день",
    "лет назад", "юбилей", "годовщин", "памяти", "история дня"
)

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


def parse_views(views_str):
    s = views_str.strip().upper().replace(",", ".")
    try:
        if "K" in s:
            return int(float(s.replace("K", "")) * 1000)
        if "M" in s:
            return int(float(s.replace("M", "")) * 1000000)
        return int(re.sub(r"\D", "", s) or 0)
    except Exception:
        return 0


def clean_words(text):
    """Извлекает значимые слова для проверки схожести новостей."""
    words = re.findall(r"[а-яА-Яa-zA-Z0-9]{4,}", text.lower())
    return set(words)


def is_duplicate(text, existing_texts):
    """Проверяет, нет ли уже похожей новости по смыслу или названию проекта."""
    words_a = clean_words(text)
    if not words_a:
        return False

    quotes_a = set(re.findall(r"«([^»]+)»", text.lower()))

    for ex in existing_texts:
        # 1. Если упоминается одно и то же название в кавычках (например, «Обитель зла»)
        quotes_ex = set(re.findall(r"«([^»]+)»", ex.lower()))
        if quotes_a and quotes_ex and (quotes_a & quotes_ex):
            return True

        # 2. Если пересекается больше 35% ключевых слов
        words_ex = clean_words(ex)
        if not words_ex:
            continue
        intersection = words_a & words_ex
        similarity = len(intersection) / min(len(words_a), len(words_ex))
        if similarity > 0.35:
            return True

    return False


def get_user_submitted_news():
    """Считывает новости из лички бота и СРАЗУ очищает очередь Telegram через offset."""
    user_news = []
    cutoff_ts = time.time() - 86400
    highest_update_id = 0

    try:
        url = f"https://api.telegram.org/bot{TG_TOKEN}/getUpdates"
        resp = requests.get(url, params={"timeout": 2}, timeout=5).json()
        updates = resp.get("result", [])

        for upd in updates:
            upd_id = upd.get("update_id", 0)
            if upd_id > highest_update_id:
                highest_update_id = upd_id

            msg = upd.get("message") or {}
            chat_id = str(msg.get("chat", {}).get("id", ""))
            msg_date = msg.get("date", 0)
            text = msg.get("text") or msg.get("caption") or ""

            if chat_id == str(TG_CHAT_ID) and msg_date >= cutoff_ts:
                clean = text.strip()
                if len(clean) > 10 and not clean.startswith("/"):
                    # Жесткая отсечка дублей в коде
                    if not is_duplicate(clean, user_news):
                        user_news.append(clean[:300])

        # Подтверждаем прочтение: Telegram удалит эти сообщения из очереди навсегда
        if highest_update_id > 0:
            requests.get(url, params={"offset": highest_update_id + 1}, timeout=4)
            print(f"Очередь Telegram очищена до update_id={highest_update_id}")

    except Exception as e:
        print(f"Ошибка проверки лички: {e}")

    return user_news


def get_top_channel_news(exclude_news, limit=6):
    """Сбор постов из канала без ретро-фактов и без повторов того, что уже есть."""
    posts = []
    now_utc = datetime.datetime.now(datetime.timezone.utc)
    cutoff = now_utc - datetime.timedelta(hours=24)
    headers = {"User-Agent": "Mozilla/5.0"}

    try:
        resp = requests.get(TG_CHANNEL_URL, headers=headers, timeout=6)
        blocks = resp.text.split("tgme_widget_message_wrap")

        for block in blocks[1:]:
            text_m = re.search(r'<div class="tgme_widget_message_text[^"]*"[^>]*>(.*?)</div>', block, re.DOTALL)
            time_m = re.search(r'<time datetime="([^"]+)"', block)
            views_m = re.search(r'<span class="tgme_widget_message_views">([^<]+)</span>', block)

            if not text_m or not time_m:
                continue

            try:
                pub_dt = datetime.datetime.fromisoformat(time_m.group(1))
            except Exception:
                continue

            if pub_dt < cutoff:
                continue

            raw_html = text_m.group(1)
            clean_text = re.sub(r"<br\s*/?>", " ", raw_html)
            clean_text = re.sub(r"<[^>]+>", "", clean_text)
            clean_text = html.unescape(clean_text).strip()
            clean_text = re.sub(r"\s+", " ", clean_text)

            if len(clean_text) < 40:
                continue

            low = clean_text.lower()
            if any(skip in low for skip in SKIP_WORDS):
                continue

            # Исключаем новость, если автор уже прислал похожую или она уже добавлена
            if is_duplicate(clean_text, exclude_news) or is_duplicate(clean_text, [p["text"] for p in posts]):
                continue

            views = parse_views(views_m.group(1)) if views_m else 0
            posts.append({"text": clean_text[:280], "views": views})
    except Exception as e:
        print(f"Ошибка парсинга канала: {e}")

    posts.sort(key=lambda x: x["views"], reverse=True)
    return [p["text"] for p in posts[:limit]]


def fetch_tmdb_actor(query_en, ru_name_override, birth_year, now_year):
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
                "movies": ", ".join([f"«{m}»" for m in known[:2]]) or "«Кино»",
                "photo_url": f"https://image.tmdb.org/t/p/w780{p['profile_path']}",
            }
    except Exception as e:
        print(f"Ошибка TMDB: {e}")
    return None


def get_birthday_actors(limit=4):
    now = get_msk_now()
    mm_dd = f"{now.month:02d}-{now.day:02d}"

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
        "11-04": [
            ("Matthew McConaughey", "Мэттью Макконахи", 1969),
            ("Ralph Macchio", "Ральф Маччио", 1961),
            ("Kathy Griffin", "Кэти Гриффин", 1960),
            ("Mark Blucas", "Марк Блукас", 1972),
        ],
    }

    celebrities = []
    seen_ids = set()

    if mm_dd in curated_birthdays:
        for en_name, ru_name, byear in curated_birthdays[mm_dd]:
            info = fetch_tmdb_actor(en_name, ru_name, byear, now.year)
            if info and info["id"] not in seen_ids:
                seen_ids.add(info["id"])
                celebrities.append(info)

    if len(celebrities) < limit:
        en_page = f"{MONTHS_EN[now.month]}_{now.day}"
        try:
            resp = requests.get(
                "https://en.wikipedia.org/w/api.php",
                params={"action": "parse", "page": en_page, "prop": "wikitext", "format": "json"},
                headers={"User-Agent": "CinemaBot/8.0"},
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

            temp = []
            for en_name, byear in candidates[:25]:
                info = fetch_tmdb_actor(en_name, None, byear, now.year)
                if info and info["id"] not in seen_ids:
                    seen_ids.add(info["id"])
                    temp.append(info)
            temp.sort(key=lambda x: x["popularity"], reverse=True)
            celebrities.extend(temp[: limit - len(celebrities)])
        except Exception as e:
            print(f"Ошибка Wiki: {e}")

    return celebrities[:limit]


def create_collage(photo_urls):
    images = []
    headers = {"User-Agent": "Mozilla/5.0"}
    for url in photo_urls[:4]:
        try:
            r = requests.get(url, headers=headers, timeout=5)
            r.raise_for_status()
            img = Image.open(io.BytesIO(r.content)).convert("RGB")
            images.append(img)
        except Exception as e:
            print(f"Ошибка загрузки фото: {e}")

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


def generate_digest_text(celebrities, selected_news):
    now = get_msk_now()
    date_str = f"{now.day} {MONTHS_RU[now.month]} {now.year}"

    celebs_text = "\n".join(
        [f"- {c['name']} ({c['age']} {age_word(c['age'])}) - {c['movies']}" for c in celebrities]
    )

    news_text = "\n".join([f"НОВОСТЬ {i+1}: {text}" for i, text in enumerate(selected_news)])

    prompt = f"""
Ты — редактор Telegram-канала о кино. Оформи дайджест строго по переданным новостям.

ДАТА: {date_str}

ИМЕНИННИКИ:
{celebs_text}

СПИСОК ИЗ ТРЕХ РАЗНЫХ НОВОСТЕЙ:
{news_text}

СТРОГИЙ ШАБЛОН:

🗓 Кинодень: {date_str}

— Новостной дайджест:
• <b>[Суть новости 1 в 6-9 словах].</b> [Краткое дополнение].
• <b>[Суть новости 2 в 6-9 словах].</b> [Краткое дополнение].
• <b>[Суть новости 3 в 6-9 словах].</b> [Краткое дополнение].

— Именинники дня:
• <u>[Имя Фамилия] (<i>[возраст: год/года/лет]</i>)</u> - [фильмы в кавычках «»]

📰 <a href="https://t.me/vestnikkino">Киновестник</a>

ПРАВИЛА:
1. Выведи ровно 3 новости, соответствующие НОВОСТИ 1, НОВОСТИ 2 и НОВОСТИ 3 из списка выше.
2. Каждая новость — строго одна строка. Никаких повторов информации!
3. Выведи всех 4 именинников.
4. Общая длина — строго до 850 символов.
"""

    models = ["gemini-3.8-flash", "gemini-2.5-flash", "gemini-2.0-flash"]
    for model_name in models:
        try:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={GEMINI_KEY}"
            payload = {"contents": [{"parts": [{"text": prompt}]}]}
            resp = requests.post(url, json=payload, timeout=12)
            if resp.status_code == 200:
                text = resp.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
                return text.replace("```html", "").replace("```", "").strip()
        except Exception as e:
            print(f"Ошибка {model_name}: {e}")

    # Резервная сборка
    lines = [f"🗓 Кинодень: {date_str}", "", "— Новостной дайджест:"]
    for p in selected_news:
        lines.append(f"• <b>{p.split('.')[0].strip()}.</b>")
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
        if resp.status_code == 200:
            return

    url = f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage"
    data = {"chat_id": TG_CHAT_ID, "text": text, "parse_mode": "HTML"}
    requests.post(url, data=data, timeout=15)


if __name__ == "__main__":
    t0 = time.time()
    celebs = get_birthday_actors(limit=4)
    urls = [c["photo_url"] for c in celebs if c.get("photo_url")]
    collage = create_collage(urls)

    # 1. Получаем уникальные новости от автора и очищаем очередь бота
    user_news = get_user_submitted_news()
    print(f"Новостей от автора: {len(user_news)}")

    # 2. Если новостей от автора меньше 3, добираем из канала БЕЗ дублирования
    final_news = list(user_news[:3])
    if len(final_news) < 3:
        channel_news = get_top_channel_news(exclude_news=final_news, limit=6)
        for post in channel_news:
            if not is_duplicate(post, final_news):
                final_news.append(post)
            if len(final_news) == 3:
                break

    print(f"Итоговый набор новостей для поста ({len(final_news)}):")
    for i, n in enumerate(final_news, 1):
        print(f"  {i}. {n[:70]}...")

    post = generate_digest_text(celebs, final_news)
    send_to_telegram(post, collage)
    print(f"Выполнено за {round(time.time() - t0, 1)} сек.")
