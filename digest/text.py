"""Работа с текстом новостей: предложения, слова, ссылки, имена, дубли и повторы."""

from __future__ import annotations

import html
import re
import urllib.parse
from functools import lru_cache
from typing import NamedTuple


STOP_WORDS = frozenset(
    """
    который которые которая которого которых этого этот эта эти того также
    сообщает сообщил сообщили стало известно фильм фильма фильме фильмы
    картины картине картину кино актер актер актера актриса актрисы
    года году году будет будут могут может своих своей своего после перед
    через чтобы когда очень самый более менее сейчас уже еще ещё
    весь все всё она они оно его ее её их мы вы ты мне нас вас
    но или при над под без про чем кто где там тут тогда если есть
    был была были быть этом этом эта эту этих этим
    that this with from will have been they their which about into
    more also film movie actor actress director says said
    """.split()
)


TOKEN_RE = re.compile(r"[а-яёa-z0-9]{4,}")


QUOTE_RE = re.compile(r"«([^»]{2,})»")
QUOTED_TITLE_RE = re.compile(r'«[^»]+»|"[^"\n]+"|“[^”]+”|„[^“]+“')
FILM_REVIEW_SITE_PATTERN = r"Rotten Tomatoes|\bIMDb\b"
REVIEW_SITE_PATTERN = rf"{FILM_REVIEW_SITE_PATTERN}|Metacritic"
REVIEW_SITE_RE = re.compile(REVIEW_SITE_PATTERN, re.IGNORECASE)


URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)


# Слова, которые встречаются в любом киношном посте и ничего не говорят
# о сюжете: «финальный трейлер» и подпись канала не должны склеивать
# две разные новости в одну.
GENERIC_NEWS_WORDS = frozenset(
    """
    трейлер тизер ролик постер кадры премьера премьеру премьеры премьере
    сериал сериала сериале сериалы выйдет выходит вышли вышел вышла
    покажет покажут показал показала показали официально эксклюзив
    новый новая новое новые первый первая первое первые финальный финальная
    главный главная главное главные история герой герои героя мир мира
    гиковский вестник киновестник новости
    сбор сборы сборов сборам сборе касса кассы кассе кассу касс кассовые
    кассовых мировые мировой мировых миров доллар доллара долларов доллары
    миллион миллиона миллионов миллиард миллиарда миллиардов млрд
    прокат проката прокате прокату старт старта старте стартов
    """.split()
)


# Подпись канала в конце поста: попадает в данные для модели и оттуда
# в готовый пост, поэтому вырезаем её ещё при разборе.
CHANNEL_SIGNATURE_RE = re.compile(
    r"\s*(?:"
    r"📰\s*[^📰\n]{0,40}"
    # Кинопоиск: «🗞 Подписаться на Новости (https://t.me/+…)».
    r"|🗞\ufe0f?\s*[^🗞\n]{0,120}"
    r"|Подписаться на [^\n]{0,60}\(https?://t\.me/[^)\s]+\)"
    r")\s*$"
)


# Эмодзи — украшение поста канала, а не новость. 21.11 новость, присланную
# боту с «⚡️», бот перенёс в пост вместе со значком: «⚡️Маколей Калкин
# сыграет…». Эмодзи не сохраняются ни в тексте новости, ни в посте, ни в
# state/архиве, поэтому вычищаются на входе (`clean_news_text`) и в сборке
# поста (`compose.build_digest`).
EMOJI_RE = re.compile(
    "["
    "\U0001F000-\U0001FAFF"  # эмоции, пиктограммы, флаги, транспорт, символы
    "\U00002600-\U000027BF"  # ⚡ ☀ ✅ ❌ и дингбаты
    "\U00002B00-\U00002BFF"  # ⭐ ⬛ и стрелки-эмодзи
    "\U0000FE00-\U0000FE0F"  # селекторы начертания: «⚡️» — это U+26A1 + U+FE0F
    "\U0000200D"             # невидимый клей составных эмодзи
    "\U000020E3"             # кнопка с цифрой (1️⃣)
    "]"
)


def strip_emoji(value: str) -> str:
    """Убирает эмодзи и не оставляет после них лишних пробелов."""
    text = EMOJI_RE.sub("", value)
    text = re.sub(r"[ \t]{2,}", " ", text)
    text = re.sub(r"\s+([.,;:!?…)])", r"\1", text)
    return text.strip()


def strip_tags(value: str) -> str:
    value = re.sub(r"<br\s*/?>", " ", value, flags=re.IGNORECASE)
    value = re.sub(r"<[^>]+>", "", value)
    return re.sub(r"\s+", " ", html.unescape(value)).strip()


def clean_news_text(value: str) -> str:
    """Текст поста канала, ленты или сообщения боту: без разметки, подписи
    канала и эмодзи.

    Порядок важен: подпись канала держится на значке «📰», поэтому
    `strip_channel_signature` идёт раньше `strip_emoji` — иначе значок
    исчезает, а подпись остаётся в тексте новости.
    """
    return strip_emoji(strip_channel_signature(strip_tags(value)))


def truncate_news(value: str, limit: int) -> str:
    """Обрезает длинную новость по границе слова, а не на полуслове.

    21.11 новость от бота сохранялась как «…Обиженный из-за нех»: обрезка
    ровно по 300 символам рубила слово. Многоточие показывает, что текст
    не дописан.
    """
    text = re.sub(r"\s+", " ", value).strip()
    if len(text) <= limit:
        return text
    cut = text.rfind(" ", 0, limit)
    if cut < limit // 2:
        cut = limit
    return text[:cut].rstrip(" ,;:-—") + "…"


def clean_words(text: str) -> set[str]:
    text = without_urls(text)
    return {
        word
        for word in TOKEN_RE.findall(text.lower())
        if word not in STOP_WORDS
    }


# Грубое усечение русских окончаний: «бегущего» и «бегущий» должны совпасть.
# Полноценный стеммер здесь не нужен, а лишняя зависимость — тем более.
WORD_ENDINGS = tuple(
    sorted(
        """
        иями ями ами ыми ими его ого ому ему ешь ете ишь ите ать ять ить еть
        ует уют ают яют ает яет ов ев ий ый ой ей ая яя ое ее ые ие ую юю
        ом ем ам ям ах ях ы и а я о е у ю ь
        """.split(),
        key=len,
        reverse=True,
    )
)


def stem_token(word: str) -> str:
    """Отрезает окончание, но не короче четырёх букв: «дюны» и «Дюна» — одно."""
    for ending in WORD_ENDINGS:
        if word.endswith(ending) and len(word) - len(ending) >= 4:
            return word[: -len(ending)]
    return word


# Названия короче четырёх букв («Тор») тоже значимы, поэтому для
# «ёлочек» — свой токен и основа от трёх букв: «дюна/дюны/дюной» → «дюн».
QUOTE_TOKEN_RE = re.compile(r"[а-яёa-z0-9]{2,}|\d")


def quote_stem_token(word: str) -> str:
    """Основа названия: окончание отрезается, но не короче трёх букв."""
    for ending in WORD_ENDINGS:
        if word.endswith(ending) and len(word) - len(ending) >= 3:
            return word[: -len(ending)]
    return word


def quote_key(title: str) -> str:
    """Название в кавычках без падежных окончаний: «Бегущего по лезвию» = «Бегущий по лезвию»."""
    stems = [quote_stem_token(word) for word in QUOTE_TOKEN_RE.findall(title.lower())]
    return " ".join(stems)


def strip_channel_signature(text: str) -> str:
    return CHANNEL_SIGNATURE_RE.sub("", text).strip()


# Точка после этих слов — сокращение, а не конец предложения:
# «Warner Bros. Discovery уволила…» — одно предложение.
# Единицы измерения (млн, млрд, тыс, руб, долл) сюда не входят: «сборы
# составили $30 млн. Актёр рассказал…» — два предложения. Строчное слово
# после точки и так отсекается ниже, поэтому «$30 млн. долларов» цел.
# «г» оставлен: «2026 г.» — сокращение, хотя бывает и «г. Москва».
ABBREVIATIONS = frozenset(
    """
    bros inc co corp ltd jr sr mr mrs ms dr st vs vol no feat ft prod
    им ул г гг т тт д др пр см ср дж
    """.split()
)


SENTENCE_END_RE = re.compile(r"[.!?…]+(?=[\s\"'»)]*(?:\s|$))")


def sentence_ends(text: str):
    """Позиции концов предложений (индекс сразу после знака препинания).

    Точка не считается концом, если перед ней сокращение или инициал,
    либо если дальше идёт строчная буква: «Warner Bros. уволила».
    """
    for match in SENTENCE_END_RE.finditer(text):
        end = match.end()
        rest = text[end:].lstrip(" \t\"'»)")
        # «Мама!» снял Аронофски — после знака строчная, предложение не кончилось.
        if rest[:1].islower():
            continue
        if match.group(0) == ".":
            word = re.search(r"([^\W\d_]+)\.$", text[: match.end()])
            if word:
                token = word.group(1)
                if token.lower() in ABBREVIATIONS or len(token) == 1:
                    continue
        yield end


def lead_sentence(text: str) -> str:
    """Первое предложение без ссылок: главный факт новости."""
    text = without_urls(text)
    end = next(sentence_ends(text), None)
    return text[:end] if end else text


def second_sentence(text: str) -> str:
    """Одно предложение сразу за вводной фразой, без ссылок."""
    text = without_urls(text)
    ends = sentence_ends(text)
    start = next(ends, len(text))
    return text[start:next(ends, None)].strip()


def lead_words(text: str, limit: int = 14) -> set[str]:
    """Значимые слова первого предложения: по ним видно, об одном ли событии речь."""
    head = lead_sentence(text)
    words = [
        stem_token(word)
        for word in TOKEN_RE.findall(head.lower())
        if word not in STOP_WORDS and word not in GENERIC_NEWS_WORDS
    ]
    return set(words[:limit])


@lru_cache(maxsize=1024)
def _title_info(text: str) -> tuple[frozenset[str], bool]:
    """Названия и площадка оценок в первом предложении без URL."""
    lead = lead_sentence(text)
    titles = {quote_key(quoted) for quoted in QUOTED_TITLE_RE.findall(lead)}
    titles.discard("")
    return frozenset(titles), bool(REVIEW_SITE_RE.search(lead))


def lead_titles(text: str) -> set[str]:
    return set(_title_info(text)[0])


_DOOMSDAY_TITLES = frozenset(quote_key(name) for name in (
    "Доктор Дум", "Мстители: Доктор Дум", "Мстители: Судный день", "Avengers: Doomsday",
))
_RUSSO_TRACK_RE = re.compile(
    r"\bс комментари(?:ями|ем) (?:режисс[её]ров )?(?:братьев )?Руссо\b", re.I,
)
_SCREENING_RE = re.compile(
    r"\b(?:просмотр\w*|(?:пере)?смотрет\w*|посмотрет\w*|кинотеатр\w*|сеанс\w*|"
    r"показ(?:а|е|ы|ов)?|выйдет|выйдут|театральн\w+ верси\w*|TheaterEars)\b",
    re.IGNORECASE,
)


@lru_cache(maxsize=1024)
def commentary_title(text: str) -> str:
    """Показ с аудиокомментарием Руссо. Вводная про «версию» бывает на несколько фраз раньше."""
    if "руссо" not in text.lower():
        return ""
    plain = without_urls(text)
    if "аудиокомментари" not in plain.lower() and not (
        _RUSSO_TRACK_RE.search(plain) and _SCREENING_RE.search(plain)
    ):
        return ""
    titles, _ = _title_info(text)
    if len(titles) != 1:
        return ""
    title = next(iter(titles))
    return "avengers doomsday" if title in _DOOMSDAY_TITLES else title


AUDIENCE_COUNT_RE = re.compile(
    r"\b(\d+(?:[.,]\d+)?)\s*((?:млн|млрд|тыс)\.?|миллион\w*|миллиард\w*|тысяч\w*)?\s*"
    r"(?:уникальн\w+\s+)?(зрител(?:ь|я|ей|и)|просмотр(?:а|ов|ы)?|человек)\b", re.I,
)
_AUDIENCE_PERIOD_RE = re.compile(
    r"\bза (?:первые )?((?:\d+|два|три|четыре|пять|семь) (?:дня|дней|часа|часов)|сутки|неделю)\b", re.I,
)


@lru_cache(maxsize=1024)
def _audience_stat(text: str) -> tuple[str, ...] | None:
    """Один замер аудитории. В RSS название, число и период могут быть в разных фразах."""
    plain = without_urls(text).lower()
    count = AUDIENCE_COUNT_RE.search(plain)
    if not count or not count[2] or count[3].startswith("просмотр"):
        return None
    if count[3] == "человек" and not re.search(r"посмотрел\w*\s*$", plain[:count.start()]):
        return None
    title = QUOTED_TITLE_RE.search(plain[:count.start()])
    period = _AUDIENCE_PERIOD_RE.search(plain)
    if not title or not period:
        return None
    return quote_key(title[0]), count[1].replace(".", ","), count[2].rstrip("."), period[1]


def different_titles(a: str, b: str) -> bool:
    """Когда явные названия надёжнее совпавших слов или имён."""
    titles_a, site_a = _title_info(a)
    titles_b, site_b = _title_info(b)
    if len(titles_a) != 1 or len(titles_b) != 1 or titles_a == titles_b:
        return False
    # Два обзора могут совпадать вплоть до баллов и названий агрегаторов.
    if site_a and site_b:
        return True
    # «Дюна 2» и «Дюна 3»: обычная токенизация теряет короткие числа.
    name_a, _, part_a = next(iter(titles_a)).rpartition(" ")
    name_b, _, part_b = next(iter(titles_b)).rpartition(" ")
    return bool(name_a and name_a == name_b and part_a.isdigit() and part_b.isdigit())


def different_stories(a: str, b: str) -> bool:
    """Даже полное совпадение названия фильма не подтверждает выпуск аудиодорожки."""
    return commentary_title(a) != commentary_title(b) or different_titles(a, b)


def duplicate_reason(text: str, existing_texts, threshold: float = 0.5) -> str | None:
    """Возвращает описание похожести или None."""
    words_a = clean_words(text)
    if not words_a:
        return None

    quotes_a = {quote_key(quote) for quote in QUOTE_RE.findall(text)}
    quotes_a.discard("")
    lead_a = lead_words(text)

    for existing in existing_texts:
        if different_stories(text, existing):
            continue
        if commentary_title(text):
            return "тот же показ с комментариями Руссо"
        words_b = clean_words(existing)
        if not words_b:
            continue

        intersection = words_a & words_b
        if len(intersection) < 2:
            continue

        jaccard = len(intersection) / len(words_a | words_b)
        # Общие «трейлер/сериал/подпись канала» сами по себе не делают
        # новости одинаковыми: нужен хотя бы один значимый общий смысл.
        significant = (words_a - GENERIC_NEWS_WORDS) & (words_b - GENERIC_NEWS_WORDS)
        if jaccard >= threshold and (len(significant) >= 2 or jaccard >= 0.8):
            return f"Жаккар {jaccard:.2f} с «{existing[:60]}»"

        quotes_b = {quote_key(quote) for quote in QUOTE_RE.findall(existing)}
        quotes_b.discard("")
        if quotes_a & quotes_b and jaccard >= 0.25:
            return f"общий тайтл + Жаккар {jaccard:.2f} с «{existing[:60]}»"

        # Одна и та же новость, пересказанная разными словами: в первых
        # предложениях совпадает заметная часть значимых слов.
        lead_b = lead_words(existing)
        shared_lead = lead_a & lead_b
        smallest = min(len(lead_a), len(lead_b))
        if len(shared_lead) >= 3 and smallest and len(shared_lead) / smallest >= 0.25:
            # Совпало только длинное название: статья о дате премьеры
            # не должна подтверждать оценку того же фильма на Rotten Tomatoes.
            titles_a, site_a = _title_info(text)
            titles_b, site_b = _title_info(existing)
            if site_a != site_b and any(shared_lead <= set(t.split()) for t in titles_a & titles_b):
                continue
            common = ", ".join(sorted(shared_lead)[:3])
            return f"общий сюжет ({common}) с «{existing[:60]}»"

    return None


def is_duplicate(text: str, existing_texts, threshold: float = 0.5) -> bool:
    """Похожесть по Жаккару + совпадение названий в «кавычках»."""
    return duplicate_reason(text, existing_texts, threshold) is not None


# Завершающая пунктуация вокруг ссылки; парная закрывающая скобка —
# наоборот, часть адреса (Wikipedia, IMDb).
URL_TRAILING_PUNCT = ".,;:!?)]}\"'»"
BRACKET_PAIRS = {")": "(", "]": "[", "}": "{"}


def trim_url_punctuation(url: str) -> str:
    """Срезает хвостовую пунктуацию, не отрезая парную закрывающую скобку.

    «…/wiki/Dune_(2021_film)» — скобка часть адреса, а «(https://youtu.be/x)» —
    пунктуация вокруг ссылки.
    """
    url = (url or "").strip()
    while url and url[-1] in URL_TRAILING_PUNCT:
        char = url[-1]
        opening = BRACKET_PAIRS.get(char)
        if opening and url.count(opening) >= url.count(char):
            break
        url = url[:-1]
    return url


def without_urls(text: str) -> str:
    """Убирает адреса, но оставляет пунктуацию после них.

    URL_RE съедает «).» в конце ссылки, и без этого первое предложение
    сливалось со вторым: «Два боевика… старте проката (url). «Призрачный
    солдат» собрал…» становилось одним предложением, а тема новости
    считалась по чужому факту из второй фразы.
    """
    def keep_tail(match: re.Match) -> str:
        raw = match.group(0)
        url = trim_url_punctuation(raw)
        return raw[len(url):] or " "

    text = URL_RE.sub(keep_tail, text)
    text = re.sub(r"\(\s*\)", "", text)
    return re.sub(r"\s+([.,;:!?…])", r"\1", text)


# Трекинг в query не опознаёт статью, а ?id=1 и ?id=2 — разные новости.
TRACKING_QUERY_PARAMS = frozenset({"fbclid", "gclid", "yclid"})
TRACKING_QUERY_PREFIXES = ("utm_",)


def _is_tracking_param(name: str) -> bool:
    lower = name.lower()
    return lower.startswith(TRACKING_QUERY_PREFIXES) or lower in TRACKING_QUERY_PARAMS


def _query_key(query: str) -> str:
    """Query без трекинга; порядок параметров сохраняется."""
    pairs = [
        (name, value)
        for name, value in urllib.parse.parse_qsl(query, keep_blank_values=True)
        if not _is_tracking_param(name)
    ]
    return "?" + urllib.parse.urlencode(pairs) if pairs else ""


def canonical_url(url: str) -> str:
    """Оставляет от ссылки только то, что опознаёт статью.

    Убирает протокол, www, трекинг-метки и хвостовую пунктуацию, но
    сохраняет остальную query: на многих сайтах статья задаётся ?id=.
    Для YouTube сводит youtu.be/ID и youtube.com/watch?v=ID к одному ключу.
    """
    url = trim_url_punctuation(url)
    if not url:
        return ""
    try:
        parsed = urllib.parse.urlsplit(url if "://" in url else "https://" + url)
        host = (parsed.hostname or "").lower()
    except (ValueError, TypeError):
        # Битая ссылка в источнике («https://[bad/x») не должна ронять
        # кластеризацию: она просто не опознаёт статью.
        return ""
    if host.startswith("www."):
        host = host[4:]
    if not host:
        return ""

    path = parsed.path.rstrip("/")
    # Ссылки на Telegram — обычно подпись канала («Подписаться», t.me/+…),
    # общая для всех его постов. Историю опознаёт только ссылка на пост.
    if host in {"t.me", "telegram.me"}:
        return f"t.me{path}" if re.fullmatch(r"/[A-Za-z0-9_]+/\d+", path) else ""
    if host == "youtu.be":
        video = path.lstrip("/")
        return f"youtube:{video}" if video else host
    if host.endswith("youtube.com"):
        video = urllib.parse.parse_qs(parsed.query).get("v", [""])[0]
        return f"youtube:{video}" if video else f"{host}{path}{_query_key(parsed.query)}"
    return f"{host}{path}{_query_key(parsed.query)}"


# Слово, к которому естественно привязать ссылку на ролик.
TRAILER_WORD_RE = re.compile(r"\b(?:тизер|трейлер)\w*", re.IGNORECASE)
TITLE_RE = re.compile(r"«[^»]{2,}»")
PLATFORM_SUFFIX_RE = re.compile(r"\s+(?:Disney\+|Apple TV\+?|Netflix|Prime Video|HBO Max)[.!?]?$", re.I)
TRAILER_PREVIEW_RE = re.compile(
    r"\b(?:жд[её]м|завтра|скоро|выйдет|покажут|представят)\b.{0,35}\b(?:тизер|трейлер)"
    r"|\b(?:тизер|трейлер)\w*.{0,65}\b(?:выйдет|покажут|представят|показать) (?:завтра|скоро|сегодня)\b",
    re.I,
)
TRAILER_STAT_RE = re.compile(
    r"\bрекорд\w*.{0,35}\bпросмотр\w*|\bпросмотр\w*.{0,35}\bрекорд\w*|"
    r"\b\d[\d., ]*\s*(?:тыс|млн|млрд|миллион\w*|миллиард\w*)?\.?\s*просмотр\w*",
    re.I,
)
_ORDINAL = r"\d+|втор|трет|четв[её]рт|пят|шест|седьм|восьм|девят|десят"
TRAILER_STAGE_RE = re.compile(rf"\b({_ORDINAL}|финальн)[-\w]*\s+(?:тизер|трейлер)", re.I)
TRAILER_SEASON_RE = re.compile(rf"\b({_ORDINAL})[-\w]*\s+сезон\w*", re.I)
_ORDINALS = {word: str(i) for i, word in enumerate(
    ("втор", "трет", "четверт", "пят", "шест", "седьм", "восьм", "девят", "десят"), 2
)}


def _ordinal(pattern: re.Pattern, text: str) -> str:
    match = pattern.search(text)
    if not match:
        return ""
    token = match[1].lower().replace("ё", "е")
    return _ORDINALS.get(token, token) if token != "1" else ""


class ViewCount(NamedTuple):
    number: str
    unit: str
    first_day: bool


VIEW_COUNT_RE = re.compile(
    r"\b(\d+(?:[.,]\d+)?)\s*(тыс|тысяч\w*|млн|миллион\w*|млрд|миллиард\w*)\.?"
    r"(?:\s+просмотр\w*|(?=\s*$))", re.I,
)
FIRST_DAY_RE = re.compile(r"\bза (?:первые )?(?:сутки|24 часа)\b", re.I)


def view_count(text: str) -> ViewCount | None:
    """Сопоставляем число вместе с масштабом и сроком, а не с датой релиза."""
    match = VIEW_COUNT_RE.search(text)
    if not match:
        return None
    # RSS иногда обрывается сразу после «ролик набрал 45 миллионов».
    if "просмотр" not in match[0].lower() and not re.search(
        r"\b(?:набрал|собрал)\w*\s*$", text[:match.start()], re.I
    ):
        return None
    scale = match[2].lower()
    unit = "тыс" if scale.startswith("тыс") else "млрд" if scale.startswith(("млрд", "миллиард")) else "млн"
    context = text[max(0, match.start() - 55):match.end() + 25]
    return ViewCount(match[1].replace(".", ","), unit, bool(FIRST_DAY_RE.search(context)))


@lru_cache(maxsize=1024)
def trailer_views(text: str) -> ViewCount | None:
    if _trailer_event(text) == ("просмотры",):
        return view_count(without_urls(text))
    return None


@lru_cache(maxsize=1024)
def _trailer_event(text: str) -> tuple[str, ...]:
    lead = lead_sentence(text)
    marker = TRAILER_WORD_RE.search(lead)
    if not marker:
        return ()
    if TRAILER_STAT_RE.search(lead):
        return ("просмотры",)
    if TRAILER_PREVIEW_RE.search(lead):
        return ("анонс",)
    return (
        "тизер" if marker[0].lower().startswith("тизер") else "трейлер",
        _ordinal(TRAILER_STAGE_RE, lead),
        _ordinal(TRAILER_SEASON_RE, lead),
    )


def distinct_trailer_facts(a: str, b: str) -> bool:
    """Не подтверждать выпуск ролика статистикой и две разные цифры друг другом."""
    first, second = _trailer_event(a), _trailer_event(b)
    if not first or not second:
        return False
    if first == second == ("просмотры",):
        left, right = trailer_views(a), trailer_views(b)
        return bool(left and right and left[:2] != right[:2])
    if len(first) == 1 or len(second) == 1:
        return first != second
    # Внутри дня один канал может опустить номер сезона или слово «финальный».
    return any(x and y and x != y for x, y in zip(first[1:], second[1:]))


# Только проверенные варианты целого названия. По одному слову «Зельда»
# нельзя склеивать разные игры, фильмы и продолжения.
TRAILER_ALIASES = {
    quote_key("The Legend of Zelda"): quote_key("Легенда о Зельде"),
    **{quote_key(name): quote_key("Anything But Ghosts") for name in (
        "Кто угодно, кроме призраков", "Что угодно, кроме призраков",
        "Всё, кроме призраков", "Только не призраки",
    )},
}
PART_RE = re.compile(r"\b(втор|треть)(?:ого|его|ой|ей)\s+(?:части\s+)?$", re.IGNORECASE)
BARE_TITLE_RE = re.compile(
    r"^(?:[Тт]рейлер|[Тт]изер)\s+(?:(?:адаптации|фильма|сериала|мини-сериала)\s+)?([А-ЯЁA-Z][^.!?]+)[.!?]?$"
    r"|^([А-ЯЁA-Z][^.!?]+?)\s+получил[аои]?\s+(?:первый\s+)?(?:трейлер|тизер)\b"
)


@lru_cache(maxsize=1024)
def trailer_titles(text: str) -> frozenset[str]:
    """Главное название рядом со словом «трейлер», без ссылок на другие фильмы."""
    lead = lead_sentence(text)
    marker = TRAILER_WORD_RE.search(lead)
    if not marker or TRAILER_PREVIEW_RE.search(lead):
        return frozenset()
    quotes = list(QUOTED_TITLE_RE.finditer(lead))
    if quotes:
        title = next((q for q in quotes if q.start() >= marker.end()), quotes[-1])
        key = quote_key(title[0])
        part = PART_RE.search(lead[:title.start()])
        if part and not key[-1:].isdigit():
            key += " 2" if part[1].lower() == "втор" else " 3"
        # «Мстителей». «Доктор Дум» ... → также «Мстители: Доктор Дум».
        if lead[title.end():] == ".":
            subtitle = QUOTED_TITLE_RE.match(without_urls(text)[len(lead):].lstrip())
            if subtitle:
                return frozenset((key, key + " " + quote_key(subtitle[0])))
    else:
        # В RSS заголовки бывают без кавычек: «Трейлер Освальда Disney+».
        lead = PLATFORM_SUFFIX_RE.sub("", lead)
        # Не принимаем подзаголовок или номер другой части за базовое название.
        match = BARE_TITLE_RE.match(lead[marker.start():]) or BARE_TITLE_RE.match(lead)
        if not match:
            return frozenset()
        key = quote_key(match[1] or match[2])
    return frozenset((TRAILER_ALIASES.get(key, key),)) if key else frozenset()


def story_link(text: str) -> str | None:
    """Первая ссылка, которая опознаёт материал (не подпись канала)."""
    for url in URL_RE.findall(text):
        url = trim_url_punctuation(url)
        if canonical_url(url):
            return url
    return None


def attach_link(text: str, url: str) -> str:
    """Вставляет «(url)» в первое предложение: после «тизер/трейлер»,
    иначе после названия в «ёлочках», иначе в конец предложения.

    Так ссылка из соседнего пересказа той же истории попадает в текст
    в том же виде, в каком её оставляет разбор канала: «слово (URL)».
    """
    end = next(sentence_ends(text), None) or len(text)
    head = text[:end]
    match = TRAILER_WORD_RE.search(head) or TITLE_RE.search(head)
    if match:
        cut = match.end()
    else:
        cut = len(head.rstrip(".!?…»\" "))
    return f"{text[:cut]} ({url}){text[cut:]}"


def remove_links(text: str) -> str:
    """Убирает все ссылки и скобки от них, не ломая предложение.

    Нужно, чтобы в пост не попадали адреса перепечаток из каналов
    и новостных сайтов: разрешённую ссылку на первоисточник потом
    прикрепляет attach_link.
    """
    out: list[str] = []
    pos = 0
    for match in URL_RE.finditer(text):
        start, end = match.span()
        raw = match.group(0)
        url = trim_url_punctuation(raw)
        tail = raw[len(url):]
        prefix = text[pos:start]
        # «слово (url)»: заодно убираем открывающую скобку, иначе остаётся «( ».
        stripped = prefix.rstrip(" \t")
        if stripped.endswith("(") and tail.startswith(")"):
            prefix = stripped[:-1]
            tail = tail[1:]
        out.append(prefix)
        out.append(tail)
        pos = end
    out.append(text[pos:])
    text = "".join(out)
    text = re.sub(r"\(\s*\)", "", text)
    text = re.sub(r"[ \t]{2,}", " ", text)
    text = re.sub(r"\s+([.,;:!?…])", r"\1", text)
    return text.strip()


def canonical_urls(text: str) -> set[str]:
    return {
        key
        for key in (canonical_url(url) for url in URL_RE.findall(text))
        if key
    }


# Имена, студии и издания: «Джеймс Ганн», «DC Studios», «The Wrap».
# Нужны, чтобы склеивать одну историю, даже когда её пересказывают разными словами.
ENTITY_RE = re.compile(
    r"\b([A-ZА-ЯЁ][A-Za-zА-Яа-яЁё0-9\-]+(?:\s+[A-ZА-ЯЁ][A-Za-zА-Яа-яЁё0-9\-]+)+)\b"
)


ENTITY_STOP_PREFIXES = frozenset(
    {
        "издание", "новый", "новая", "новые", "согласно", "подробнее", "компания",
        "студия", "сериал", "фильм", "премьера", "первые", "главные", "новости",
        "тяжело", "занятой", "приехали", "сейчас", "источник",
    }
)


def story_entities_ordered(text: str) -> list[str]:
    """Имена, названия и студии в порядке появления — без падежных окончаний."""
    entities: list[str] = []
    for match in ENTITY_RE.finditer(without_urls(text)):
        words = match.group(1).split()
        if words[0].lower() in ENTITY_STOP_PREFIXES:
            continue
        entity = " ".join(stem_token(word.lower()) for word in words)
        if entity not in entities:
            entities.append(entity)
    return entities


def story_entities(text: str) -> set[str]:
    """Возвращает имена, названия и студии в тексте — без падежных окончаний."""
    return set(story_entities_ordered(text))


# Слух, который подтвердился, — новая новость, а не повтор вчерашней.
# 17.11 из-за «общих имён» (джеймс бонд, роберт паттинсон) отбросили
# подтверждение «Паттинсон официально стал Бондом»: 15.11 писали, что он
# «главный претендент». Улика вчерашнего дня — «претендент/может/слух»,
# нынешняя новость — «официально/утвердили/подтвердили».
ESCALATION_RE = re.compile(
    r"\bофициально\b|\bутверд\w*|\bподтверд\w*|\bобъявил\w*|\bназначен\w*|"
    r"\bстал[аи]?\s+нов\w+\b|\bподписал\w*",
    re.IGNORECASE,
)

SPECULATION_RE = re.compile(
    r"\bпретендент\w*|\bкандидат\w*|\bможет\b|\bмогут\b|\bслух\w*|\bякобы\b|"
    r"\bрассматрива\w*|\bобсужда\w*|\bпереговор\w*|\bпланиру\w*",
    re.IGNORECASE,
)


def is_escalation(new_text: str, previous_text: str) -> bool:
    """История не повторилась, а продвинулась: слух → подтверждение."""
    return bool(
        ESCALATION_RE.search(lead_sentence(new_text))
        and SPECULATION_RE.search(lead_sentence(previous_text))
    )


def repeat_reason(new_text: str, previous_news) -> str | None:
    """Почему новость повторяет прошлый кинодень.

    Сначала проверяем ссылки: один и тот же материал не должен выйти дважды.
    Затем — имена и названия: вчерашняя сага про DC остаётся той же сагой,
    даже если сегодня пересказана другими словами. И только потом — общий
    текст пересказа. Исключение — развитие истории: если вчера был слух или
    претендент, а сегодня подтверждение, это новая новость.
    """
    previous = [text for text in previous_news if text]
    if not previous:
        return None

    urls = canonical_urls(new_text)
    for text in previous:
        shared_urls = urls & canonical_urls(text)
        if shared_urls:
            return f"та же ссылка: {sorted(shared_urls)[0]}"

    # Исключение относится к конкретной паре. В архиве рядом со слухом
    # уже может быть подтверждение. Совпавшая ссылка выше остаётся дублем.
    comparable = []
    event = _trailer_event(new_text)
    audience = _audience_stat(new_text)
    for text in previous:
        if is_escalation(new_text, text) or different_stories(new_text, text):
            continue
        if audience and audience == _audience_stat(text):
            return "те же зрители за тот же период: " + audience[0]
        other = _trailer_event(text)
        if event and other:
            # Сходство слов не должно отсеять событие следующего дня.
            if event != other:
                continue
            titles, previous_titles = trailer_titles(new_text), trailer_titles(text)
            common = titles & previous_titles
            if common and event == ("просмотры",):
                if trailer_views(new_text) and trailer_views(text) and not distinct_trailer_facts(new_text, text):
                    return "те же просмотры ролика: " + min(common)
            elif common:
                return "тот же ролик: " + min(common)
            elif titles and previous_titles:
                continue
        comparable.append(text)
    previous = comparable
    entities = story_entities(new_text)
    for text in previous:
        shared_entities = entities & story_entities(text)
        if len(shared_entities) >= 2:
            common = ", ".join(sorted(shared_entities)[:3])
            return f"общие имена: {common}"
        # Вчера писали про того же человека, и сегодня совпадает не только
        # имя, но и суть истории («уволили» → «причины увольнения»).
        if len(shared_entities) == 1:
            shared_words = (
                (clean_words(new_text) - GENERIC_NEWS_WORDS)
                & (clean_words(text) - GENERIC_NEWS_WORDS)
            )
            if len(shared_words) >= 4:
                return f"имя и общий сюжет: {next(iter(shared_entities))}"

    return duplicate_reason(new_text, previous)


def visible_length(text: str) -> int:
    """Telegram считает UTF-16 code units, поэтому emoji весит 2.

    После снятия тегов раскрываем HTML-сущности: «&amp;» — один видимый
    символ, а не пять, иначе пост ложно превышает лимит 1024/4096.
    """
    visible = html.unescape(re.sub(r"<[^>]+>", "", text))
    return len(visible.encode("utf-16-le")) // 2
