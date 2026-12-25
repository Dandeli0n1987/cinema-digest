"""Общие константы: время, источники по умолчанию, адреса API, пороги отбора."""

from __future__ import annotations

import datetime as dt
import logging

from PIL import Image


LOG = logging.getLogger("cinema-digest")


MSK = dt.timezone(dt.timedelta(hours=3))


MONTHS_RU = {
    1: "января", 2: "февраля", 3: "марта", 4: "апреля",
    5: "мая", 6: "июня", 7: "июля", 8: "августа",
    9: "сентября", 10: "октября", 11: "ноября", 12: "декабря",
}


MONTHS_EN = {
    1: "January", 2: "February", 3: "March", 4: "April",
    5: "May", 6: "June", 7: "July", 8: "August",
    9: "September", 10: "October", 11: "November", 12: "December",
}


DEFAULT_CHANNEL_URL = "https://t.me/s/kinopoisk_soon"


DEFAULT_CHANNEL_URLS = (DEFAULT_CHANNEL_URL, "https://t.me/s/qewbsnews")


# Канал, куда публикуется дайджест. Новости прошлого кинодня берём отсюда:
# пост мог быть отредактирован вручную, и сравнивать нужно с тем, что
# реально увидели читатели, а не с тем, что когда-то отправил бот.
DEFAULT_DIGEST_URL = "https://t.me/s/vestnikkino"


# Ссылки в посте — только на первоисточник. Перепечатки из телеграм-каналов
# и русских новостных сайтов (film.ru, kinonews, kg-portal, intermedia) не
# ставим: автор копирует оттуда новости, ссылаться на них не нужно. Deadline,
# THR, Variety и т.п. — сами источник новости, их можно.
PRIMARY_SOURCE_HOSTS = frozenset(
    """
    deadline.com hollywoodreporter.com variety.com screendaily.com
    indiewire.com thewrap.com ew.com empireonline.com rollingstone.com
    reuters.com apnews.com bbc.com bbc.co.uk nytimes.com theguardian.com
    boxofficemojo.com the-numbers.com
    """.split()
)


# Официальные площадки студий и сервисов: их страница — тоже первоисточник
# (ролик, анонс, дата выхода), в отличие от пересказа в новостном канале.
OFFICIAL_SOURCE_HOSTS = frozenset(
    """
    youtube.com youtu.be netflix.com disney.com disneyplus.com warnerbros.com
    sonypictures.com universalpictures.com paramount.com paramountplus.com
    apple.com primevideo.com amazon.com hbomax.com max.com hulu.com a24films.com
    lionsgate.com pixar.com marvel.com dc.com focusfeatures.com
    searchlightpictures.com 20thcenturystudios.com wbd.com peacocktv.com
    x.com twitter.com instagram.com threads.net
    """.split()
)


# Страницы тайтлов на кино-порталах и в онлайн-кинотеатрах: не первоисточник,
# но и не пересказ — по такой ссылке читатель видит сам фильм/сериал и ролик.
# 18.11 тизер «Голицына» ушёл без ссылки: в посте была только страница на
# Кинопоиске, а её в списках не было, и ролик остался без клика.
TITLE_PAGE_HOSTS = frozenset(
    """
    kinopoisk.ru kino.mail.ru ivi.ru wink.ru okko.tv start.ru kion.ru more.tv
    premier.one
    """.split()
)


# Сколько предложений допустимо в строке новости. Обычная новость и мнение —
# одно: «слишком большой и мудрёный текст» из отзыва 16.11. Второе короткое
# предложение — только у мажора и трейлера, где без него теряется факт.
NEWS_MAX_SENTENCES = {
    "мажор": 2,
    "трейлер": 2,
    "реакция": 1,
    "обычная": 1,
    "кастинг/мнение": 1,
}


# Сколько новостей максимум брать с одного канала, чтобы пост не был монологом.
MAX_NEWS_PER_CHANNEL = 2


# RSS-источники не отдают просмотры. Даже «средний» материал ленты — это
# пересказ, а не первоисточник, поэтому он весит меньше медианного поста
# канала: рейтинг 0.8, а не 1.0.
RSS_RELATIVE_SCORE = 0.8


# Русские перепечатки: у каждого свой адрес, поэтому голос считался по URL и
# четыре перепечатки одного сюжета давали «4 независимых источника» и бонус
# до +1.0 (18.11 кастинг обошёл трейлеры). Для подтверждения это один голос.
REPRINT_SOURCES = frozenset({"intermedia.ru", "kinonews.ru", "film.ru", "kg-portal.ru"})


# Окно свежести. 24 часа теряли посты, вышедшие прямо перед запуском:
# сегодня у них ещё нет просмотров, а завтра они уже «старые». Повторы
# прошлого кинодня отсекаются отдельно, поэтому окно можно взять шире.
DEFAULT_NEWS_MAX_AGE_HOURS = 36


# Просмотры копятся со временем, поэтому пост часовой давности нельзя
# сравнивать с постом 20-часовой давности напрямую. Считаем, что к возрасту
# t пост набрал долю t / (t + VIEWS_HALF_AGE_HOURS) своих итоговых
# просмотров: половину — за 4 часа. Моложе часа возраст не берём,
# чтобы свежий пост с горсткой просмотров не получал десятикратный буст.
VIEWS_HALF_AGE_HOURS = 4.0


VIEWS_MIN_AGE_HOURS = 1.0


# Порог качества: две новости в посте есть всегда (если нашлись), третья —
# только если её вес не ниже порога. 1.0 — медианный пост канала с
# нейтральной темой: третья новость должна быть не слабее обычной.
# В тихий день лучше две сильные новости, чем три с «добивкой».
# Выше поднимать нельзя: на снимке 16.11 третья новость (премия «Оскар»
# Гленн Клоуз и Ридли Скотту) весит 1.38, и автор считает её нужной.
MIN_NEWS = 2


DEFAULT_MIN_NEWS_WEIGHT = 1.0


# Новость от модели — одно предложение, максимум два коротких с конкретикой.
# Длиннее — значит, модель склеила факты или не дописала. После отзыва 13.11
# («новости слишком кратки») лимит подняли со 150 до 240; отзыв 14.11
# («слишком длинные») — баланс в 190.
MAX_NEWS_SENTENCE_CHARS = 190


# Порядок важен: сначала пробуем более качественные модели.
# Быстрые lite-модели первыми: по логам запусков 3.8/3.6-flash почти всегда
# отвечают таймаутом 25 с, 429 или 503, а 3.5-flash-lite — за ~3 с. Пересказать
# новость одним предложением lite-модель умеет, а ответ всё равно проверяется.
DEFAULT_MODELS = (
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-3.6-flash",
    "gemini-3.8-flash",
)


TMDB_API = "https://api.themoviedb.org/3"


GEMINI_API = "https://generativelanguage.googleapis.com/v1beta"


WDQS_URL = "https://query.wikidata.org/sparql"


# Резервный SPARQL-эндпоинт: WDQS регулярно отдаёт 60-секундные таймауты,
# а QLever отвечает за секунды и тоже умеет wikibase:sitelinks.
QLEVER_URL = "https://qlever.cs.uni-freiburg.de/api/wikidata"


WIKIDATA_API = "https://www.wikidata.org/w/api.php"


MIN_POPULARITY = 0.5


# known_for с меньшим числом голосов — это уже не «чем известен», а случайный
# телепроект вроде «Голос. Дети». Такие работы берём только как последний резерв.
KNOWN_FOR_MIN_VOTES = 500


MAX_PHOTO_BYTES = 8 * 1024 * 1024


MAX_IMAGE_PIXELS = 40_000_000


# Индекс известности: TMDB popularity — это «текущий хайп», а не слава.
# 45% — просмотры русской статьи за 30 дней (что реально ищет наша аудитория),
# 35% — число языковых версий статьи (мировая известность),
# 20% — популярность в TMDB (свежие релизы дают лёгкий буст).
FAME_WEIGHTS = (0.45, 0.35, 0.20)


# Российская Федерация и СССР: для второго запроса к Wikidata.
RU_COUNTRY_IDS = ("Q159", "Q15180")


RUWIKI_URL = "https://ru.wikipedia.org/w/api.php"


RUWIKI_PAGEVIEWS_DAYS = 30


# Квота РФ — только для «супермегазвёзд»: иначе в пост попадают телеведущие
# и нишевые актёры, которых аудитория не знает.
RU_QUOTA_MIN_FAME = 2.4


RU_QUOTA_MIN_RU_VIEWS = 15000

# «Мегазвезда РФ» обязана иметь кино-след: хотя бы одна роль в фильме
# с заметным числом голосов TMDB. Иначе квоту забирают суперизвестные
# не-актёры (14.11: Лолита Милявская — ru-wiki 20449, а лучшие роли
# по 55 и 19 голосов).
MIN_RU_QUOTA_MOVIE_VOTES = 100


# Порог известности для именинников: ниже него в пост попадают актёры,
# которых аудитория не знает (нишевые сериалы, второстепенные роли).
# Лучше показать двух человек, чем добивать список до четырёх ноунеймами.
MIN_ACTOR_FAME = 2.3


# Именинник — кинозвезда, а не просто знаменитость: нужна заметная кинороль.
# Кино-вес = голоса фильма × место в титрах. 23.11 в блок попала Келли Брук
# (модель, «Пираньи 3D» 4-й строкой — вес 1752), а Майли Сайрус с весом 3432
# прошла: она играет главные роли в кино. Озвучки и камео в вес не идут.
MIN_ACTOR_CINEMA_VOTES = 2500


MIN_ACTORS = 2


# Премьеры дня: только реально крупные релизы, иначе рубрика превращается
# в список инди-фестивалей. popularity в TMDB — дневной индекс интереса.
PREMIERE_MIN_POPULARITY = 35.0


PREMIERE_MIN_VOTES = 10


MAX_PREMIERES = 3


# Не больше двух роликов в дневном посте: пост из трёх трейлеров подряд —
# не дайджест дня, а подборка роликов (27.11: Sonnental, «Ландыши»,
# «Каменская. Перезагрузка» заняли все три пункта). В недельном выпуске
# такой же потолок — `weekly.WEEKLY_MAX_TRAILERS`.
MAX_TRAILERS_PER_POST = 2

# 25.12 все три пункта заняли закрытия сериалов и отмена фильма.
MAX_CANCELLATIONS_PER_POST = 2


# Yandex AI Studio (Алиса) — резерв, когда все модели Gemini лежат.
# OpenAI-совместимый эндпоинт, поэтому формат запроса почти как у Gemini.
YANDEX_BASE_URL = "https://llm.api.cloud.yandex.net/v1"


YANDEX_DEFAULT_MODEL = "yandexgpt/latest"


Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS


def get_msk_now() -> dt.datetime:
    return dt.datetime.now(MSK)
