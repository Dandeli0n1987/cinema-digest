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

# Стоп-слова: посты, которые не имеют смысла без картинки или являются рекламой
SKIP_WORDS = (
    "постер", "кадр", "фотосесси", "обложк", "мем", "розыгрыш",
    "конкурс", "подпиш", "реклам", "промокод", "тест:", "угадай",
    "викторин", "стикер", "обои", "тизер-постер"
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
    """Переводит строку просмотров вида '18.5K' или '1.2M' в число."""
    s = views_str.strip().upper().replace(",", ".")
    try:
        if "K" in s:
            return int(float(s.replace("K", "")) * 1000)
        if "M" in s:
            return int(float(s.replace("M", "")) * 1000000)
        return int(re.sub(r"\D", "", s) or 0)
    except Exception:
        return 0


def get_user_submitted_news():
    """Проверяет, скидывал ли ты новости боту в личку за последние 24 часа."""
    user_news = []
    now_ts = time.time()
    cutoff_ts = now_ts - 86400  # 24 часа

    try:
        url = f"https://api.telegram.org/bot{TG_TOKEN}/getUpdates"
        resp = requests.get(url, params={"timeout": 2}, timeout=5).json()
        for upd in resp.get("result", []):
            msg = upd.get("message") or {}
            chat_id = str(msg.get("chat", {}).get("id", ""))
            msg_date = msg.get("date", 0)
            text = msg.get("text") or msg.get("caption") or ""

            # Берем только сообщения от тебя за последние 24 часа (не команды вроде /start)
            if chat_id == str(TG_CHAT_ID) and msg_date >= cutoff_ts:
                clean = text.strip()
                if len(clean) > 15 and not clean.startswith("/"):
                    user_news.append(clean[:300])
    except Exception as e:
        print(f"Ошибка проверки лички бота: {e}")

    if user_news:
        print(f"Найдено новостей от тебя в личке бота: {len(user_news)}")
    return user_news


def get_top_channel_news(limit=8):
    """Собирает ВСЕ посты за 24ч из @kinopoisk_soon, отсекает постеры и сортирует по популярности."""
    posts = []
    now_utc = datetime.datetime.now(datetime.timezone.utc)
    cutoff = now_utc - datetime.timedelta(hours=26)
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}

    next_before_id = None
    # Читаем до 2 страниц канала вглубь, чтобы гарантированно охватить все 24 часа
    for _ in range(2):
        url = f"{TG_CHANNEL_URL}?before={next_before_id}" if next_before_id else TG_CHANNEL_URL
        try:
            resp = requests.get(url, headers=headers, timeout=6)
            page_html = resp.text

            # Находим минимальный ID поста на странице для возможного шага назад
            post_ids = [int(x) for x in re.findall(r'data-post="[^/]+/(\d+)"', page_html)]
            if post_ids:
                next_before_id = min(post_ids)

            blocks = page_html.split("tgme_widget_message_wrap")
            for block in blocks[1:]:
                text_m = re.search(
                    r'<div class="tgme_widget_message_text[^"]*"[^>]*>(.*?)</div>',
                    block,
                    re.DOTALL,
                )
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

                # Отсеиваем посты про постеры, кадры, фотосессии и рекламу
                low_text = clean_text.lower()
                if any(skip in low_text for skip in SKIP_WORDS):
                    continue

                views = parse_views(views_m.group(1)) if views_m else 0
                # Считаем популярность: просмотры + бонус свежим постам, которые вышли пару часов назад
                hours_age = max(1.0, (now_utc - pub_dt).total_seconds() / 3600.0)
                score = views / (hours_age ** 0.35)

                posts.append({
                    "text": clean_text[:280],
                    "views": views,
                    "score": score,
                })
        except Exception as e:
            print(f"Ошибка парсинга {url}: {e}")
            break

    # Удаляем дубликаты и сортируем по рейтингу популярности (от самых хитовых к обычным)
    unique_posts = {p["text"]: p for p in posts}.values()
    sorted_posts = sorted(unique_posts, key=lambda x: x["score"], reverse=True)

    print(f"Отобрано качественных новостей за 24ч (без постеров): {len(sorted_posts)}")
    for idx, p in enumerate(sorted_posts[:5], 1):
        print(f"  Топ-{idx} ({p['views']} просм.): {p['text'][:80]}...")

    return [p["text"] for p in sorted_posts[:limit]]


def fetch_tmdb_actor(query_en, ru_name_override, birth_year, now_year):
    """Ищет актера в TMDB по английскому имени и возвращает русское имя и фильмы."""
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
        print(f"Ошибка TMDB ({query_en}): {e}")
    return None


def get_birthday_actors(limit=4):
    """Быстрый поиск 4 именинников дня."""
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
                headers={"User-Agent": "CinemaDailyBot/6.0"},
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

            temp_celebs = []
            for en_name, byear in candidates[:22]:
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
    """Склейка 4 портретов в коллаж."""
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


def generate_digest_text(celebrities, user_news, channel_news):
    """Формирует ультра-короткий и емкий дайджест."""
    now = get_msk_now()
    date_str = f"{now.day} {MONTHS_RU[now.month]} {now.year}"

    celebs_text = "\n".join(
        [f"- {c['name']} ({c['age']} {age_word(c['age'])}) - {c['movies']}" for c in celebrities]
    )
    user_block = "\n".join([f"- [ПРИОРИТЕТ ОТ АВТОРА]: {p}" for p in user_news]) if user_news else "Нет"
    channel_block = "\n".join([f"- {p}" for p in channel_news])

    prompt = f"""
Ты — шеф-редактор Telegram-канала о кино. Составь утренний пост СТРОГО по шаблону ниже.

ДАТА: {date_str}

НОВОСТИ ОТ АВТОРА КАНАЛА (если есть — включи их в первую очередь!):
{user_block}

САМЫЕ ПОПУЛЯРНЫЕ НОВОСТИ ЗА 24 ЧАСА ИЗ KINOPOISK_SOON (добери из них лучшие, чтобы всего в посте было РОВНО 3 новости):
{channel_block}

ИМЕНИННИКИ ДНЯ (выведи ВСЕХ 4 человек):
{celebs_text}

СТРОГИЙ ШАБЛОН ОТВЕТА (используй только HTML-теги <b>, <i>, <u>, <a>):

🗓 Кинодень: {date_str}

— Новостной дайджест:
• <b>[Ультра-короткая суть 1-й новости в 6-10 словах].</b> [Максимум 2-4 слова дополнения, только если критично].
• <b>[Ультра-короткая суть 2-й новости в 6-10 словах].</b> [Максимум 2-4 слова дополнения, только если критично].
• <b>[Ультра-короткая суть 3-й новости в 6-10 словах].</b> [Максимум 2-4 слова дополнения, только если критично].

— Именинники дня:
• <u>[Имя Фамилия] (<i>[возраст: год/года/лет]</i>)</u> - [фильмы в кавычках «»]

📰 <a href="https://t.me/vestnikkino">Киновестник</a>

ЖЕСТКИЕ ПРАВИЛА ФОРМАТА:
1. Каждая новость — ОДНА КОРОТКАЯ СТРОКА (как в примере: «• <b>«Приключения Клиффа Бута» выйдет летом 2026 года.</b>» или «• <b>Роберт Паттинсон зарегистрировал несколько песен как исполнитель.</b> Ждем альбом.»). Никаких длинных абзацев!
2. Не бери новости про выход постеров или кадров. Выбирай только громкие анонсы, кассовые рекорды, даты премьер, кастинги или трейлеры.
3. Выведи всех 4 именинников без сокращений.
"""

    models = ["gemini-3.8-flash", "gemini-2.5-flash", "gemini-2.0-flash"]
    for model_name in models:
        try:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={GEMINI_KEY}"
            payload = {"contents": [{"parts": [{"text": prompt}]}]}
            resp = requests.post(url, json=payload, timeout=12)
            if resp.status_code == 200:
                data = resp.json()
                text = data["candidates"][0]["content"]["parts"][0]["text"].strip()
                return text.replace("```html", "").replace("```", "").strip()
        except Exception as e:
            print(f"Таймаут модели {model_name}: {e}")

    # Запасной сборщик на случай 503 у Google
    combined = (user_news + channel_news)[:3]
    lines = [f"🗓 Кинодень: {date_str}", "", "— Новостной дайджест:"]
    for post in combined:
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
        if resp.status_code == 200:
            return

    url = f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage"
    data = {"chat_id": TG_CHAT_ID, "text": text, "parse_mode": "HTML"}
    requests.post(url, data=data, timeout=15)


if __name__ == "__main__":
    t0 = time.time()
    print("1. Ищем именинников...")
    celebs = get_birthday_actors(limit=4)

    print("2. Собираем коллаж из 4 фото...")
    urls = [c["photo_url"] for c in celebs if c.get("photo_url")]
    collage = create_collage(urls)

    print("3. Проверяем предложку в личке бота и топ просмотров @kinopoisk_soon...")
    user_news = get_user_submitted_news()
    channel_news = get_top_channel_news(limit=8)

    print("4. Генерируем лаконичный дайджест...")
    post = generate_digest_text(celebs, user_news, channel_news)
    print(f"\n{post}\n")

    print("5. Отправляем в Telegram...")
    send_to_telegram(post, collage)
    print(f"Готово за {round(time.time() - t0, 1)} сек!")
