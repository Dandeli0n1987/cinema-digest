import os
import io
import re
import html
import time
import datetime
import requests
from PIL import Image, ImageOps

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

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
    words = re.findall(r"[а-яА-Яa-zA-Z0-9]{4,}", text.lower())
    return set(words)


def is_duplicate(text, existing_texts):
    words_a = clean_words(text)
    if not words_a:
        return False
    quotes_a = set(re.findall(r"«([^»]+)»", text.lower()))

    for ex in existing_texts:
        quotes_ex = set(re.findall(r"«([^»]+)»", ex.lower()))
        if quotes_a and quotes_ex and (quotes_a & quotes_ex):
            return True

        words_ex = clean_words(ex)
        if not words_ex:
            continue
        intersection = words_a & words_ex
        similarity = len(intersection) / min(len(words_a), len(words_ex))
        if similarity > 0.35:
            return True
    return False


def get_user_submitted_news():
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
                    if not is_duplicate(clean, user_news):
                        user_news.append(clean[:300])

        if highest_update_id > 0:
            requests.get(url, params={"offset": highest_update_id + 1}, timeout=4)
    except Exception as e:
        print(f"Ошибка проверки лички: {e}")

    return user_news


def get_top_channel_news(exclude_news, limit=6):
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
            clean_text = re.sub(
                r'<a[^>]+href="(https?://[^"]+)"[^>]*>(.*?)</a>',
                lambda m: m.group(2) if "t.me/kinopoisk_soon" in m.group(1) else f"{m.group(2)} ({m.group(1)})",
                clean_text
            )
            clean_text = re.sub(r"<[^>]+>", "", clean_text)
            clean_text = html.unescape(clean_text).strip()
            clean_text = re.sub(r"\s+", " ", clean_text)

            if len(clean_text) < 40:
                continue

            low = clean_text.lower()
            if any(skip in low for skip in SKIP_WORDS):
                continue

            if is_duplicate(clean_text, exclude_news) or is_duplicate(clean_text, [p["text"] for p in posts]):
                continue

            views = parse_views(views_m.group(1)) if views_m else 0
            posts.append({"text": clean_text[:320], "views": views})
    except Exception as e:
        print(f"Ошибка парсинга канала: {e}")

    posts.sort(key=lambda x: x["views"], reverse=True)
    return [p["text"] for p in posts[:limit]]


def fetch_tmdb_actor(query_en, birth_year, now_year):
    try:
        url = "https://api.themoviedb.org/3/search/person"
        params = {"api_key": TMDB_KEY, "query": query_en, "language": "ru-RU"}
        resp = requests.get(url, params=params, timeout=4).json()
        results = resp.get("results", [])

        if results and results[0].get("profile_path"):
            p = results[0]
            if p.get("popularity", 0) < 5.0:
                return None

            known = [
                m.get("title") or m.get("name")
                for m in p.get("known_for", [])
                if m.get("title") or m.get("name")
            ]
            display_name = p.get("name", query_en)
            if re.search(r"[a-zA-Z]", display_name):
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
        print(f"Ошибка TMDB ({query_en}): {e}")
    return None


def get_birthday_actors(limit=4):
    """Проверяет всех ключевых актеров дня без отсечения 1950–1975 годов."""
    now = get_msk_now()
    en_page = f"{MONTHS_EN[now.month]}_{now.day}"
    celebrities = []
    seen_ids = set()

    try:
        resp = requests.get(
            "https://en.wikipedia.org/w/api.php",
            params={"action": "parse", "page": en_page, "prop": "wikitext", "format": "json"},
            headers={"User-Agent": "CinemaBot/12.0"},
            timeout=8,
        ).json()
        wikitext = resp.get("parse", {}).get("wikitext", {}).get("*", "")

        m_start = re.search(r"^==\s*Births\s*==\s*$", wikitext, re.MULTILINE)
        if m_start:
            rest = wikitext[m_start.end():]
            m_end = re.search(r"^==[^=].*?==\s*$", rest, re.MULTILINE)
            births = rest[:m_end.start()] if m_end else rest
        else:
            births = wikitext

        candidates = []
        for line in births.splitlines():
            low = line.lower()
            if (
                line.startswith("*")
                and any(role in low for role in ("actor", "actress", "director", "filmmaker"))
                and "died" not in low
                and "(d." not in low
            ):
                ym = re.search(r"\b(19[3-9]\d|200\d)\b", line)
                links = re.findall(r"\[\[([^\]|]+)(?:\|([^\]]+))?\]\]", line)
                if ym and links:
                    byear = int(ym.group(1))
                    for target, label in links:
                        clean_target = target.strip()
                        if not clean_target.isdigit() and not any(m in clean_target for m in MONTHS_EN.values()):
                            candidates.append((label or clean_target, byear))
                            break

        print(f"Всего найдено кандидатов в Wiki: {len(candidates)}")
        # Проверяем до 90 кандидатов, чтобы гарантированно захватить звезд 1955–1985 годов
        for en_name, byear in candidates[-90:]:
            info = fetch_tmdb_actor(en_name, byear, now.year)
            if info and info["id"] not in seen_ids:
                seen_ids.add(info["id"])
                celebrities.append(info)

        celebrities.sort(key=lambda x: x["popularity"], reverse=True)
    except Exception as e:
        print(f"Ошибка автопоиска Wiki: {e}")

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


def format_fallback_news_line(text):
    """Оставляет ровно одно предложение с сохранением кликабельной ссылки."""
    linked = re.sub(r'(\S+)\s*\((https?://[^\s\)]+)\)', r'<a href="\2">\1</a>', text.strip())
    match = re.search(r"(?<=[а-яёa-z>»]{2})[.!?]\s+", linked)
    if match:
        first = linked[:match.start() + 1].strip()
        return f"<b>{first}</b>"
    return f"<b>{linked}</b>"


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

ИМЕНИННИКИ (выведи ВСЕХ без исключения):
{celebs_text}

СПИСОК НОВОСТЕЙ:
{news_text}

СТРОГИЙ ШАБЛОН:

🗓 Кинодень: {date_str}

— Новостной дайджест:
• <b>[Новость 1 в одно емкое предложение].</b>
• <b>[Новость 2 в одно емкое предложение].</b>
• <b>[Новость 3 в одно емкое предложение].</b>

— Именинники дня:
• <u>[Имя Фамилия] (<i>[возраст: год/года/лет]</i>)</u> - [фильмы в кавычках «»]

📰 <a href="https://t.me/vestnikkino">Киновестник</a>

ПРАВИЛА:
1. Выведи ровно {len(selected_news)} новости. Каждая новость — СТРОГО ОДНО короткое предложение (до 110 символов, без вторых предложений!).
2. ОБЯЗАТЕЛЬНО: Если в тексте новости есть ссылка в скобках (http...), встрой её внутрь этого предложения через <a href="URL">слово</a> (например, "в тизере", "сыграют", "сообщает Deadline").
3. ОБЯЗАТЕЛЬНО выведи ВСЕХ {len(celebrities)} именинников из списка и подпись «Киновестник» в самом низу.
4. Общий объем видимого текста — не более 650 символов.
"""

    models = [
        "gemini-3.8-flash",
        "gemini-3.6-flash",
        "gemini-3.5-flash-lite",
        "gemini-3.1-flash-lite"
    ]
    for model_name in models:
        for attempt in range(2):
            try:
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={GEMINI_KEY}"
                payload = {"contents": [{"parts": [{"text": prompt}]}]}
                resp = requests.post(url, json=payload, timeout=15)
                if resp.status_code == 200:
                    text = resp.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
                    print(f"Успешно сгенерировано через {model_name}")
                    return text.replace("```html", "").replace("```", "").strip()
                else:
                    print(f"Модель {model_name} вернула статус {resp.status_code}: {resp.text[:120]}")
                time.sleep(2)
            except Exception as e:
                print(f"Ошибка {model_name} (попытка {attempt+1}): {e}")
                time.sleep(2)

    print("Внимание: все модели недоступны, использую умный резервный сборщик.")
    lines = [f"🗓 Кинодень: {date_str}", "", "— Новостной дайджест:"]
    for p in selected_news:
        lines.append(f"• {format_fallback_news_line(p)}")
    lines.append("")
    lines.append("— Именинники дня:")
    for c in celebrities:
        lines.append(f"• <u>{c['name']} (<i>{c['age']} {age_word(c['age'])}</i>)</u> - {c['movies']}")
    lines.append("")
    lines.append('📰 <a href="https://t.me/vestnikkino">Киновестник</a>')
    return "\n".join(lines)


def send_to_telegram(text, collage_bytes):
    # Считаем длину только видимого текста (без HTML-тегов и URL), как считает Telegram
    visible_text = re.sub(r"<[^>]+>", "", text)
    print(f"Длина видимого текста: {len(visible_text)} симв. (с HTML: {len(text)})")

    if collage_bytes and len(visible_text) <= 1024:
        url = f"https://api.telegram.org/bot{TG_TOKEN}/sendPhoto"
        files = {"photo": ("collage.jpg", collage_bytes, "image/jpeg")}
        data = {"chat_id": TG_CHAT_ID, "caption": text, "parse_mode": "HTML"}
        resp = requests.post(url, data=data, files=files, timeout=20)
        if resp.status_code == 200:
            return
        print(f"Ошибка отправки фото: {resp.text}")

    url = f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage"
    data = {
        "chat_id": TG_CHAT_ID,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True
    }
    requests.post(url, data=data, timeout=15)


if __name__ == "__main__":
    t0 = time.time()
    print("1. Ищем именинников...")
    celebs = get_birthday_actors(limit=4)
    print(f"Найдены: {[c['name'] for c in celebs]}")

    print("2. Собираем коллаж...")
    urls = [c["photo_url"] for c in celebs if c.get("photo_url")]
    collage = create_collage(urls)

    print("3. Собираем новости...")
    user_news = get_user_submitted_news()
    final_news = list(user_news[:3])
    if len(final_news) < 3:
        channel_news = get_top_channel_news(exclude_news=final_news, limit=6)
        for post in channel_news:
            if not is_duplicate(post, final_news):
                final_news.append(post)
            if len(final_news) == 3:
                break

    print("4. Генерируем текст и отправляем...")
    post = generate_digest_text(celebs, final_news)
    send_to_telegram(post, collage)
    print(f"Готово! Выполнено за {round(time.time() - t0, 1)} сек.")
