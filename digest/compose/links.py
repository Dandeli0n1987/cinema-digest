"""Ссылки в строке новости: поиск URL, привязка подписи к ссылке, проверка пропусков."""

from __future__ import annotations

import html
import re
from ..constants import LOG
from ..text import TRAILER_WORD_RE, URL_RE, canonical_url, quote_key, stem_token, trim_url_punctuation
from .accuracy import news_sentence_ends


# Ссылка в тексте новости после разбора канала: «слово (https://...)».
# Название в «ёлочках» целиком тоже может быть подписью ссылки.
# Название из двух латинских слов («Rotten Tomatoes») — тоже целиком.
INLINE_LINK_RE = re.compile(
    r"(«[^»]+»|[A-Z][A-Za-z0-9&.-]*\s+[A-Z][A-Za-z0-9&.-]*|[^\s()]+)\s*\((https?://[^\s)]+)\)"
)


ANCHOR_WORD_RE = re.compile(r"[\wЁё-]+|«[^»]+»")


MARKDOWN_LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")


# Имя собственное — латиницей или кириллицей с заглавной: «Иван», «Pixar».
PROPER_NOUN_RE = re.compile(r"[A-ZА-ЯЁ][A-Za-zА-Яа-яЁё0-9&.-]{2,}")


HTML_LINK_RE = re.compile(r"<a\s+href=", re.IGNORECASE)
PLACEHOLDER_RE = re.compile(
    r'(?P<bracket>\(\s*)?<a\s+href="(?P<url>[^"]+)">\s*(?:ссылка|источник|здесь|тут)\s*</a>'
    r'(?(bracket)\s*\))'
    r'|\(\s*ссылка\s*\)', re.IGNORECASE,
)


def source_news_links(source: str) -> list[tuple[str, str]]:
    """Все ссылки источника: «слово (адрес)», Markdown-ссылки и голые адреса.

    Раньше учитывалась только форма «слово (https://...)». Если источник
    ставит адрес отдельно («Подробности: https://...»), ссылка молча
    выбрасывалась, и пост уходил без неё.
    """
    links: list[tuple[str, str]] = []
    seen: set[str] = set()

    def add(label: str, url: str) -> None:
        url = trim_url_punctuation(url)
        key = canonical_url(url)
        if not key or key in seen:
            return
        seen.add(key)
        links.append((label.strip(), url))

    for label, url in INLINE_LINK_RE.findall(source):
        add(label, url)
    for label, url in MARKDOWN_LINK_RE.findall(source):
        add(label, url)
    for url in URL_RE.findall(source):
        add("", url)
    return links


def _anchor_for_label(label: str, tokens: list[re.Match]) -> tuple[int, int] | None:
    """Где в строке стоит подпись ссылки из источника (с учётом словоформ)."""
    if not label:
        return None
    if label.startswith("«"):
        key = quote_key(label)
        for token in tokens:
            word = token.group(0)
            if word.startswith("«") and key and quote_key(word) == key:
                return token.span()
        return None
    key = stem_token(label.lower())
    if len(key) < 3:
        return None
    for token in tokens:
        word = token.group(0)
        if not word.startswith("«") and stem_token(word.lower()) == key:
            return token.span()
    return None


def whole_video_anchor(sentence: str) -> str:
    """Под ссылкой всё слово «тизер-трейлер», какой бы фрагмент ни выбрала модель."""
    sentence = re.sub(r'\b([Тт]изер-)(<a href="[^"]+">)(трейлер\w*</a>)', r'\2\1\3', sentence)
    return re.sub(r'(<a href="[^"]+">[Тт]изер)</a>(-трейлер\w*)', r'\1\2</a>', sentence)


def ensure_news_link(sentence: str, source: str) -> str:
    """Готовая строка новости (HTML) обязательно со ссылкой, если она есть в источнике.

    Модель иногда выбрасывает ссылку, а запасной вариант берёт только первое
    предложение. Тогда привязываем ссылку источника к слову строки: к той же
    подписи, что в источнике («тизер», «Rotten Tomatoes»), иначе к слову
    «тизер/трейлер», иначе к названию в «ёлочках», иначе к первому имени
    собственному. Совсем без зацепки — приписываем «(источник)», но ссылку
    всё равно не теряем.
    """
    # У модели бывает «Название» (<a ...>ссылка</a>). Сохраняем адрес
    # именно этой ссылки, а подпись выбираем из слов самого предложения.
    placeholder = PLACEHOLDER_RE.search(sentence)
    if placeholder:
        sentence = PLACEHOLDER_RE.sub("", sentence)
        sentence = re.sub(r"[ \t]+([.,;:!?…)])", r"\1", re.sub(r" {2,}", " ", sentence)).strip()
    if HTML_LINK_RE.search(sentence):
        return whole_video_anchor(sentence)
    links = source_news_links(source)
    if not links:
        return sentence
    if placeholder and placeholder["url"]:
        target = canonical_url(html.unescape(placeholder["url"]))
        links = [(label, url) for label, url in links if canonical_url(url) == target] or links

    tokens = list(ANCHOR_WORD_RE.finditer(sentence))
    span = None
    url = links[0][1]
    for label, candidate in links:
        found = _anchor_for_label(label, tokens)
        if found is None and " " in label and not label.startswith("«"):
            phrase = re.search(re.escape(html.escape(label)), sentence, re.IGNORECASE)
            found = phrase.span() if phrase else None
        if found:
            span, url = found, candidate
            break
    if span is None:
        trailer = next((t for t in tokens if TRAILER_WORD_RE.fullmatch(t.group(0))), None)
        span = trailer.span() if trailer else None
    if span is None:
        title = next((t for t in tokens if t.group(0).startswith("«")), None)
        span = title.span() if title else None
    if span is None:
        noun = next((m for m in PROPER_NOUN_RE.finditer(sentence) if m.start() > 0), None)
        span = noun.span() if noun else None

    href = html.escape(html.unescape(url), quote=True)
    if span is None:
        body = sentence.rstrip()
        if body.endswith("."):
            body = body[:-1]
        LOG.warning("Ссылка новости привязана к слову «источник»: %s", sentence[:80])
        return f'{body} (<a href="{href}">источник</a>).'
    start, end = span
    return whole_video_anchor(
        f'{sentence[:start]}<a href="{href}">{sentence[start:end]}</a>{sentence[end:]}'
    )


def news_link_gaps(lines, sources) -> list[int]:
    """Номера новостей, у которых ссылка источника не попала в строку поста."""
    gaps: list[int] = []
    for number, (line, source) in enumerate(zip(lines, sources), 1):
        if not source_news_links(source):
            continue
        if HTML_LINK_RE.search(line):
            continue
        gaps.append(number)
    return gaps


def report_link_gaps(lines, sources) -> list[int]:
    """Пишет в лог (и в сводку здоровья) новости, которые ушли без ссылки."""
    gaps = news_link_gaps(lines, sources)
    for number in gaps:
        line = re.sub(r"<[^>]+>", "", lines[number - 1])
        LOG.warning("Ссылка новости потерялась в посте (новость %s): %s", number, line[:80])
    return gaps


def fallback_news_sentence(text: str, max_sentences: int = 2) -> str:
    """Первые предложения новости в HTML: ссылка остаётся кликабельной.

    Ссылки нормализуются так же, как в ответе модели: «слово (url)»,
    Markdown [слово](url) и голый адрес превращаются в тег <a>.
    `max_sentences` — сколько предложений брать: обычной новости хватает
    одного, мажору и трейлеру можно два.
    """
    text = text.strip()
    links: list[str] = []

    def add_link(url: str, label: str) -> str:
        links.append(
            f'<a href="{html.escape(url, quote=True)}">{html.escape(label)}</a>'
        )
        return f"\x00{len(links) - 1}\x00"

    def stash(match: re.Match) -> str:
        return add_link(match.group(2), match.group(1))

    def stash_markdown(match: re.Match) -> str:
        return add_link(match.group(2), match.group(1))

    def stash_bare(match: re.Match) -> str:
        raw = match.group(0)
        url = raw.rstrip(".,;:!?»\"'")
        return add_link(url, url) + raw[len(url):]

    text = MARKDOWN_LINK_RE.sub(stash_markdown, text)
    text = INLINE_LINK_RE.sub(stash, text)
    text = URL_RE.sub(stash_bare, text)
    ends = list(news_sentence_ends(text))
    if max_sentences >= 2:
        # Меньше двух найденных концов — текст (с ссылкой) не дописан,
        # берём его целиком, чтобы не потерять адрес.
        end = ends[1] if len(ends) >= 2 else None
    else:
        end = ends[0] if ends else None
    first = text[:end].strip() if end else text
    first = html.escape(first)
    for index, link in enumerate(links):
        first = first.replace(f"\x00{index}\x00", link)
    return first
