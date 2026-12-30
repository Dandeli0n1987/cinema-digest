"""Тема новости: базовая значимость и поправки — вся «политика тем» в одном месте.

Здесь живут правила продукта о том, насколько новость значима:

- базовая тема (`base_rating`): мнение, справка, мажор, трейлер, кастинг,
  рецензия/касса, нейтральная новость;
- поправки (`rate_story`): российский контент, слух без подтверждения,
  перепечатка, дневной потолок для сборов, «не первый ролик» в пересказе;
- недельная тема (`week_rating`): рецензии в недельном итоге весят меньше.

Каждое сработавшее правило возвращается в `ThemeVerdict.hits` с машинным id
(`RuleHit.rule`). Поэтому журнал и режим объяснений показывают не только
итоговый вес, но и цепочку «какие правила его сделали». Новое правило — это
новый id здесь и тест в tests/test_policy.py; вызывающий код (ranking, news,
weekly) менять не нужно.

Сеть и состояние здесь не нужны: только текст, источники и пересказы.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from ..constants import REPRINT_SOURCES
from ..text import AUDIENCE_COUNT_RE, FILM_REVIEW_SITE_PATTERN, REVIEW_SITE_RE, lead_sentence, second_sentence
from .voices import independent_voices


@dataclass(frozen=True)
class RuleHit:
    """Одно сработавшее правило темы.

    `rule` — стабильный машинный id («theme.trailer», «cap.russian»);
    `before`/`after` — тема до и после правила (у базового правила before=None);
    `effect` — короткая человекочитаемая формулировка поправки;
    `note` — почему правило сработало.
    """

    rule: str
    effect: str
    before: float | None
    after: float
    note: str = ""


@dataclass(frozen=True)
class ThemeVerdict:
    """Итог оценки темы и цепочка правил, которые к нему привели."""

    theme: float
    hits: tuple[RuleHit, ...] = ()

    @property
    def rules(self) -> tuple[str, ...]:
        return tuple(hit.rule for hit in self.hits)


# Тема как множитель рейтинга: мажор выше трейлера, трейлер выше
# нейтрального, минор (кастинг, интервью, кадры) — заметно ниже. Жёсткого
# «класса минор» больше нет: кастинг, который подхватили все каналы, может
# обойти вялую нейтральную новость, но обычный вирусный кастинг (рейтинг 3.0
# × 0.5 = 1.5) проигрывает рядовому трейлеру (1.1 × 1.4 = 1.54).
MAJOR_THEME = 1.6
TRAILER_THEME = 1.4
TRAILER_DIRECTOR_THEME = 1.6
NEUTRAL_THEME = 1.0
MINOR_THEME = 0.5

# Мнение-новость («актёр хочет ещё один фильм», «считает себя правым») —
# не событие. Она не заполняет минимум поста и проходит только с весом
# уровня трейлера: 14.11 «Маки хочет второй сольник» (2 канала, вес 2.04)
# занял второй пункт и разочаровал читателя.
OPINION_MIN_WEIGHT = 1.4

# Слух без второго источника — не событие, но и не мусор: понижаем тему,
# а не выбрасываем.
RUMOR_THEME = 0.7

# Явно российские новости проходят только при весе не ниже 1.4 (issue #9).
RUSSIAN_NEWS_MIN_WEIGHT = 1.4

# Дневная тема сборов: в недельном выпуске касса остаётся 1.4 (решение 15.11),
# а в ежедневном это рядовая новость, а не событие уровня трейлера. 16.11
# автор удивился, что сборы — «самое интересное» в подборке.
BOX_OFFICE_DAILY_THEME = 1.0

# Рецензии и оценки критиков — мнение, а не событие. Дневному посту такая
# новость нужна (1.4, как трейлер), но в недельном итоге «50% на Rotten
# Tomatoes» проигрывает и роликам, и прокатным вехам. Касса остаётся 1.4:
# «собрал 100 млн при бюджете 44» — это факт.
WEEKLY_CRITICS_THEME = 1.2


# --- Базовая тема -----------------------------------------------------------

# Насколько событие крупное. Мажор — увольнения, отмены, провалы, скандалы,
# сделки; минор — трейлеры, кастинг, ремейки, интервью. Вес темы умножается
# на популярность кластера, чтобы вирусный кастинг не обгонял смену
# руководства студии.
# «Закрыли сериал» и «сериал закрыт» равнозначны. Для активного глагола
# нужен контекст проекта, иначе сюда попадёт «закрыли фестиваль».
CANCELLATION_RE = re.compile(
    r"\bотмен(?!н)\w*|\bне продл\w*|"
    r"\bзакрыт(?:ь|ься|а|о|ы|ие|ия|ию|ием|ии|ий)?\b|"
    r"\bзакрыл[аио]?\s+(?:(?:сериал|проект|шоу|спин-офф)\b|после\b[^.!?]{0,35}\bсезон\w*)",
    re.IGNORECASE,
)
SCHEDULE_REMOVAL_RE = re.compile(
    r"\b(?:убрал[аои]?|снял[аои]?|исключил[аои]?)\b.{0,80}?\b(?:из расписания|из графика|с проката)\b",
    re.IGNORECASE,
)
SIGNIFICANCE_MAJOR = (CANCELLATION_RE,) + tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"\bувол",
        r"\bубрал\w* из руководств",
        r"\bсмен\w* руководств",
        r"\bпокин\w* (?:пост|студи)",
        r"\bназначен\w* (?:глав|руковод)",
        r"\bпрекрат",
        r"\bзамороз",
        r"\bпровал(?!ьн)\w*",
        r"\bне окуп",
        r"\bубыт",
        r"\bсуд\b",
        r"\bиск\b",
        r"\bскандал",
        r"\bарест",
        r"\bкупил",
        r"\bприобр",
        r"\bпродал",
        r"\bслияни",
    )
)


# Трейлер — не просто «ещё одна новость»: его смотрят, и он приводит
# зрителей в кино. Поэтому он выше кастинга и интервью, но ниже отмен и
# увольнений. Если в тексте назван известный режиссёр, вес ещё выше.
SIGNIFICANCE_TRAILER = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"\bтрейлер",
        r"\bтизер",
    )
)


# Имена — с границами и падежными окончаниями: «Вильнёва» и «Нолана»
# матчатся, а «Бойлер» и «Маликов» — нет.
DIRECTOR_RE = re.compile(
    r"\b(?:Нолан|Спилберг|Тарантино|Скорсезе|Вильнёв|Вильнев|Бойл|Финчер|"
    r"Кэмерон|Гервиг|Лантимос|Аронофски|Коппола|Джармуш|Дель Торо|"
    r"Пак Чхан|Эдгар Райт|Мэттью Вон|Гай Ричи|Уэс Андерсон|Пол Томас|"
    r"Снайдер|Малик|Иньярриту|Миядзаки|Звягинцев|Балагов|Серебренников|"
    r"Бекмамбетов|Бондарчук)(?:а|у|ом|е|ым|ых)?\b",
    re.IGNORECASE,
)


# Реакция критиков и деньги — то, ради чего читают канал: «53% на Rotten
# Tomatoes», «собрал 14,5 млн в первый день». Весят как трейлер (12.11:
# «Как ограбить банк» с весом 1.0 уступил вирусному мнению Грилло).
# Упоминание площадки в календаре, списке или карточке фильма не оценка.
# Год, номер серии и «топ-10» тоже не являются баллами.
FILM_REVIEW_SITE_RE = re.compile(FILM_REVIEW_SITE_PATTERN, re.IGNORECASE)
SITE_SCORE_RE = re.compile(
    r"\b(?:оценк[аиу]|отзыв\w*|рецензи\w*|свежест\w*)\b|"
    r"\b\d{1,3}(?:[.,]\d+)?\s*(?:балл\w*|(?:/|из)\s*(?:10|100)\b)|"
    r"\b\d[.,]\d{1,2}\b(?!\s*(?:млн|млрд|тыс|миллион|миллиард))",
    re.IGNORECASE,
)
PERCENT_BEFORE_SITE_RE = re.compile(
    r"\b\d{1,3}\s*%\s*(?:\w+\s+){0,2}(?:на|по версии|от)\s*$", re.IGNORECASE
)
SCORE_AFTER_SITE_RE = re.compile(
    r"^\s*(?:[:—–-]\s*(?!1[.)])(?:100|\d{1,2})\b(?=\s*([.,;!?]|$))|"
    r"(?:у\s+\S+\s+)?(?:[:—–-]\s*)?\d{1,3}\s*%)", re.IGNORECASE
)
SITE_FORECAST_RE = re.compile(r"\bесли\b.{0,80}\b(?:будет|получит)\b", re.IGNORECASE)


def has_site_review(lead: str, *, film_only: bool = False) -> bool:
    """В одном предложении указаны и агрегатор, и оценка работы."""
    site = (FILM_REVIEW_SITE_RE if film_only else REVIEW_SITE_RE).search(lead)
    if not site or SITE_FORECAST_RE.search(lead):
        return False
    # Проценты привязываем к площадке: «бюджет вырос на 25%» не оценка.
    return bool(
        SITE_SCORE_RE.search(lead)
        or PERCENT_BEFORE_SITE_RE.search(lead[:site.start()])
        or SCORE_AFTER_SITE_RE.match(lead[site.end():])
    )


CRITIC_PATTERN = r"\bсвежест\w*|оценк\w* критик|рецензи\w*"
RECEPTION_RE = re.compile(
    rf"{CRITIC_PATTERN}|"
    r"\bотзыв\w*|"
    r"\bкассов\w*|\bсбор(?:ы|ов|ам|ах)\b|\bсобрал[аои]?\b|\bзаработал\w*",
    re.IGNORECASE,
)


# Не первый ролик фильма: «выпустили новый тизер», «ещё один трейлер».
# Первый трейлер — событие, очередной — обычная новость (12.11: «новый тизер»
# «Оружейного барона 2», а первый читатели видели неделей раньше).
# «Финальный трейлер» сюда не входит: его ждут.
REPEAT_TRAILER_RE = re.compile(
    r"\b(?:нов\w+|ещё одн\w+|еще одн\w+|очередн\w+|втор\w+|трет\w+|свеж\w+|"
    r"дублированн\w+)\s+(?:\w+\s+)?(?:тизер|трейлер)"
    # «трейлер в дубляже» — перевод уже вышедшего ролика, а не новый
    r"|(?:тизер|трейлер)\w*\s+(?:«[^»]+»\s+)?в\s+(?:русском\s+)?дубляже",
    re.IGNORECASE,
)

# Трейлер мультфильма — событие, только если за ним крупная студия или автор
# (12.11: «Три богатыря и гуси-лебеди» обогнал трейлеры больших фильмов).
ANIMATION_RE = re.compile(r"\bмульт\w*|\bанимаци\w*|\bаниме\b", re.IGNORECASE)
BIG_ANIMATION_RE = re.compile(
    r"Pixar|Пиксар|Disney|Дисне|DreamWorks|Дримворкс|Ghibli|Гибли|Миядзак|Illumination|"
    r"Иллюминейшн|Sony Pictures Animation|Aardman|Бёрд|Берд|Человек-паук|Spider-Verse|Тартаковск",
    re.IGNORECASE,
)

# Чьё-то мнение о событии — не событие, даже если в нём есть «увольнение»
# или «заморозка» (12.11: «Фрэнсис Лоуренс обвинил Джеймса Ганна в постоянных
# заморозках «Константина 2»» получил вес мажора 1.6). Проверяется до мажора.
# «Обвинили в …» (мн. ч., суд/скандал) сюда не входит — только «обвинил(а)».
OPINION_RE = re.compile(
    r"\bвступил\w* за|\bзаступил\w*|\bподдержал\w*|\bпрокомментировал\w*|"
    r"\bраскритиковал\w*|\bвысказал\w*|\bпохвалил\w*|"
    r"\bответил\w* (?:на|критик|хейтер)|"
    r"\bобвинил\b|\bобвинила\b|\bсчита(?:ю|ешь|ет|ем|ете|ют|л|ла|ло|ли)\b|\bуверен\w*|\bполага\w*|"
    r"\bдума(?:ет|ют|л\w*|ть)\b|"
    r"\bнаде(?:ем|ешь|ет|ют|я|ю)\w*|\bхоч\w*|\bхот(?:ел\w*|им|ите|еть|еться)|\bмечта\w*|"
    r"\bнамерен(?:а|о|ы)?\s+(?:\w+\s+)?снять\b|"
    r"\bпланир\w*\s+(?:\w+\s+)?снять\b|\bспросил\w*|"
    r"\bпросит\b|\b(?:по)?просил\w*|"
    r"\bпризнал(?:ся|ась)\b|\bрассказал\w*|\bпорассуждал\w*|"
    r"\bзаявил\w*|\bобъяснил\w*|\bобъясня\w*|\bотреагировал\w*|"
    # Интервью-подача: «поделился эмоциями», «припомнил», «вспомнил».
    # 18.11 выпуск 13:39: «Дени Вильнёв припомнил свои эмоции перед назначением
    # на пост режиссёра „Джеймса Бонда“» — это интервью о назначении, а не
    # назначение; из-за слова «назначением» рядом с «Бондом» новость получала
    # тему события 1.4 и шла первым пунктом.
    r"\bподелил(?:ся|ась|ись)\b|\bприпомнил\w*|\bвспомнил\w*|"
    r"\bразоткровенничал\w*|\bоткровенничал\w*|\bпоностальгировал\w*|"
    r"\bпо (?:его|её|ее|их) (?:словам|мнению)",
    re.IGNORECASE,
)

# «Оценила провал», «оценил подход» — мнение. Но «критики оценили фильм» и
# «оценили на 87% на Rotten Tomatoes» — рецензия, а она весит как событие
# (1.4): 03.12 шаблон мнений (issue #14, «оценила») начал глушить и её.
EVAL_OPINION_RE = re.compile(r"\bоценил(?:а|и)?\b", re.IGNORECASE)
# Критики и рецензенты в первом предложении снимают подозрение «это чьё-то
# мнение» с глагола «оценил»: «критики оценили фильм» — рецензия, а не мнение.
CRITICS_RE = re.compile(r"\bкритик\w*|\bрецензент\w*", re.IGNORECASE)
INTERVIEW_RE = re.compile(r"\bв (?:\w+ )?интервью\b", re.IGNORECASE)
INTERVIEW_SPEECH_RE = re.compile(r"\bсообщил[аио]?\b", re.IGNORECASE)
# Не заменяем самостоятельное событие комментарием к нему.
FACT_LEAD_RE = re.compile(
    r"\b(?:выш(?:ел|л[аои])|выйд\w*|премьер\w*|дат\w* выхода|стартовал\w*|"
    r"подтвердил\w*|объявил\w*|снимут|снимет|продлил\w*)\b", re.IGNORECASE
)

RUSSIAN_PRODUCTION_RE = re.compile(
    r"\b(?:российск\w*|отечественн\w*|русск\w*)\s+"
    r"(?:фильм\w*|сериал\w*|акт[её]р\w*|актрис\w*|режисс[её]р\w*|"
    r"кинематограф\w*|проект\w*)|"
    r"\b(?:фильм\w*|сериал\w*|проект\w*)[^.]{0,40}\bиз России\b|"
    r"\b(?:акт[её]р\w*|актрис\w*|режисс[её]р\w*)[^.]{0,40}\bиз России\b",
    re.IGNORECASE,
)

RUSSIAN_SERIES_RE = re.compile(
    r"\b(?:сериал\w*|сезон\w*|эпизод\w*)\b", re.IGNORECASE
)

RUSSIAN_PLATFORM_RE = re.compile(
    # «Start» — с заглавной: строчное «start» в английском обороте («production
    # start») делало иностранный сериал-трейлер «российским».
    r"\b(?:PREMIER|Wink|(?-i:Start)|Kion|Иви|Okko|more\.tv)\b|"
    r"\b(?:Первый канал|Россия-1|ТНТ|СТС)\b",
    re.IGNORECASE,
)


# Не новость, а справка: возрастной рейтинг, хронометраж, корпоративный
# календарь. 18.11 такими пунктами и был заполнен пост — «Доктор Дум получил
# PG-13» (1.58), «День инвесторов Disney пройдёт в мае 2027» (1.51), —
# а три трейлера с темой 1.4 остались за бортом.
TRIVIA_RE = re.compile(
    r"\bвозрастн\w*\s+рейтинг\w*|\bрейтинг\w*\s+(?:PG-?13|PG|NC-17|R)\b|"
    r"\bPG-?13\b|\bNC-17\b|\bхронометраж\w*|"
    r"\bдлительност\w*\s+(?:фильма|ленты|сериала|эпизода)|"
    r"\bдень\s+инвесторов\b|\bинвесторск\w*\s+день\b|\bдне\s+инвесторов\b|"
    # Где будут снимать — логистика, а не событие. 22.11 пункт поста:
    # «Новый фильм о Джеймсе Бонде … планируют снять на британской киностудии
    # Pinewood» — переговоры ведутся, решения нет, читателю это ни о чём.
    r"\b(?:снять|снимать|снимут|съёмк\w*|съемк\w*)\b[^.]{0,60}"
    r"\b(?:киностуди\w*|павильон\w*|локаци\w*|площадк\w*|pinewood|shepperton)\b|"
    r"\bкиностуди\w*\b[^.]{0,40}\b(?:съёмк|съемк)\w*",
    re.IGNORECASE,
)

# Рубрика канала капсом перед двоеточием: «ВОТ И НОВЫЙ ПРОВАЛ:», «ЖДЁМ В СЕТИ:».
# Это подача, а не факт: «провал» в ней не значит провал в прокате.
CAPS_HEADING_RE = re.compile(r"^\s*[A-ZА-ЯЁ0-9 !?.,«»\"'-]{4,}:\s*")


SIGNIFICANCE_MINOR = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        # Чужое мнение о событии — не событие (12.11: «Фрэнк Грилло вступился
        # за Джеймса Ганна» с четырьмя источниками стал главной новостью).
        r"\bвступил\w* за",
        r"\bзаступил\w*",
        r"\bподдержал\w*",
        r"\bпрокомментировал\w*",
        r"\bраскритиковал\w*",
        r"\bвысказал\w*",
        r"\bпохвалил\w*",
        r"\bответил\w* (?:на|критик|хейтер)",
        r"\bпостер",
        r"\bкадр",
        r"\bфото",
        # «Снимки», но не «снимет»/«снимут»: «Нолан снимет фильм» — не минор.
        r"\bсним(?:ок|ки|ков|ках|ками)\b",
        # «Снимутся/снимается» — это кастинг, а «снимет/снимут» — новость
        # о производстве. 18.11: «Крис Пайн и Николас Кейдж снимутся»
        # с четырьмя перепечатками шло нейтральным весом и обошло трейлеры.
        r"\bсним(?:ется|утся|ается|аются|ешься)\b",
        r"\bсыгра\w*",
        r"\bисполнит роль",
        r"\bсыграет роль",
        r"\bутвержд\w* (?:на|в) роль",
        # Подбор актёров, поданный без «сыграет»: «Кейт Бишоп в исполнении
        # Хейли Стайнфелд» (23.11) получала тему 1.0 и шла первым пунктом.
        r"\bв исполнении\b",
        r"\bверн\w* в роли\b",
        r"\bпояви\w* в роли\b",
        r"\bкастинг",
        r"\bприсоедин\w*",
        r"\bремейк",
        r"\bпереснимут",
        r"\bинтервью",
        r"\bпризнался",
        r"\bрассказал",
        r"\bпорассуждал",
        r"\bмнение",
        r"\bвряд ли",
        r"\bне смотрел",
        r"\bне планирует",
        r"\bне хочет",
        r"\bне собирается",
        r"\bна премьере\b",
        r"\bюбилей",
        r"\bдень рождения",
        r"\bпоздрав",
    )
)


# Прогноз вместо факта: «не окупится», «может провалиться», «по прогнозам».
# Прошедшее время («не окупился», «провалился») остаётся мажором.
FORECAST_RE = re.compile(
    r"\bне окупится|\bне окупятся|\bможет\b|\bмогут\b|\bрискует|\bрискуют|"
    r"\bпрогноз|\bожида\w+|\bвероятно|\bскорее всего|\bпо слухам|\bякобы|"
    r"\bвозможно|\bгрозит|\bсуляще|\bпредсказ",
    re.IGNORECASE,
)


# Опровержение: событие как раз не произошло. Только формы отрицания
# («отрицает», «отрицание»), но не «отрицательные отзывы»: обычная новость
# об отмене или провале — не опровержение.
DENIAL_RE = re.compile(
    r"\bотрица(?:ет|ют|л|ла|ли|ть|я|ющ\w*|вш\w*|ни\w*)\b|"
    r"\bопроверг\w*|\bопровер\w*|\bне (?:был\w* )?(?:отмен|закры)",
    re.IGNORECASE,
)


# «Смотрим кадры из первого трейлера» — это кадры, а не ролик: слово
# «трейлер» в такой строке раньше поднимало тему до 1.4 (18.11).
STILLS_OF_TRAILER_RE = re.compile(
    r"\b(?:кадр|постер|фото|снимк)\w*\s+(?:из|в)\s+(?:\w+\s+){0,3}(?:трейлер|тизер)",
    re.IGNORECASE,
)


# Подбор актёра бывает во втором предложении, а тема считается по первому:
# 23.11 новость «…появится Кейт Бишоп. Героиню вновь сыграла Хейли
# Стайнфелд» получала 1.0 и шла первым пунктом поста. Проверка идёт после
# трейлера и мажора, поэтому ролик с упоминанием актёров не задевает.
CASTING_HINT_RE = re.compile(
    r"\bв исполнении\b|\bверн\w* в роли\b|\bпояви\w* в роли\b|"
    r"\b(?:вновь|снова|опять)\s+сыгра\w*",
    re.IGNORECASE,
)


# Слух без второго источника — не событие, но и не мусор: понижаем тему,
# а не выбрасываем. «Ганн опроверг слухи» — это факт-опровержение, его
# DENIAL_RE исключает из слухов.
RUMOR_RE = re.compile(
    r"\bпо слухам\b|\bслух(?:и|ов|ам|ах|ом|а)?\b|\bякобы\b|"
    r"\bинсайдер\w*\b|\bговорят\b|\bне подтвержд\w*",
    re.IGNORECASE,
)


# «Слух подтвердился» — уже факт, а не слух. Но «не подтвердился» — наоборот.
CONFIRMED_RE = re.compile(r"(?<!не )\bподтверд\w*", re.IGNORECASE)


# Главная роль в культовой франшизе: новый Бонд, новый Бэтмен, новый
# Человек-паук. Подтверждённое назначение — событие уровня трейлера, а не
# рядовой кастинг: инвариант «трейлер важнее кастинга» держится (1.4, не 1.6).
# 17.11 «Паттинсон официально стал Бондом» весило 0.5 и в пост не шло.
ICONIC_ROLE_RE = re.compile(
    r"\b(?:джеймс\w*\s+)?бонд\w*|\b007\b|бэтмен\w*|супермен\w*|человек\w*-паук\w*|"
    r"мстител\w*|джеда\w*|звёздн\w*\s+войн\w*|гарри\s+поттер\w*|хогвартс\w*|"
    r"\bдюн[аеуы]\b|аватар\w*|форсаж\w*|голодн\w*\s+игр\w*|терминатор\w*|"
    r"\bматриц\w*|индиан\w*\s+джонс\w*|властелин\w*\s+колец|хоббит\w*",
    re.IGNORECASE,
)

# Подтверждённое назначение, а не слух и не «может сыграть». Только глаголы
# назначения: «длиться 2 часа» рядом с «официально» событием не становится.
CONFIRMED_CAST_RE = re.compile(
    r"\bутвержд(?:ён|ен)\w*\b|\bутвердил\w*\b|\bназначен\w*\b|"
    r"\bстал[аи]?\s+нов\w+\b|\bподписа\w*\s+контракт\b|\bисполнит\b",
    re.IGNORECASE,
)


# Сборы и касса: в одном посте допустима только одна такая новость.
# 16.11 в пост попали и «два боевика на старте проката», и «Скрудж» —
# автор назвал это недопустимым. Провал/убытки — мажор, его лимит не трогает.
_REVENUE_TERMS = r"\bкассов\w*|\bбокс-офис\w*|\bсбор(?:ы|ов|ам|ах|а|у|е)?\b"
_BOX_OFFICE_TERMS = (
    _REVENUE_TERMS + r"|"
    r"\b(?:миров\w*|домашн\w*|стартов\w*|старт\w*)\s+(?:касс\w*|сбор\w*|прокат\w*)|"
    r"\bлидер\w*\s+прокат"
)
BOX_OFFICE_RE = re.compile(
    _BOX_OFFICE_TERMS + r"|"
    r"\b(?:собрал|заработал)\w*[^.]{0,30}?(?:\d|млн|млрд|тыс)|"
    r"(?:\d|млн|млрд|тыс)[^.]{0,30}?\b(?:собрал|заработал)\w*",
    re.IGNORECASE,
)
_EXPLICIT_REVENUE_RE = re.compile(
    _REVENUE_TERMS + r"|[$€₽]|\b(?:доллар\w*|рубл\w*|евро|заработал\w*)\b|"
    r"\d[\d., ]*\s*(?:млн|млрд|тыс|миллион\w*|миллиард\w*|тысяч\w*)\s+в прокате\b",
    re.IGNORECASE,
)


# Рецензии для недельного итога: «отзывы» и «касса» сюда не входят —
# в недельном выпуске касса это факт (1.4), а не мнение.
WEEKLY_CRITICS_RE = re.compile(CRITIC_PATTERN, re.IGNORECASE)


def _critics_review(lead: str) -> bool:
    return bool(WEEKLY_CRITICS_RE.search(lead) or has_site_review(lead))


def theme_lead(text: str) -> str:
    """Первое предложение для определения темы — без рубрики капсом."""
    lead = lead_sentence(text)
    stripped = CAPS_HEADING_RE.sub("", lead)
    return stripped if len(stripped) >= 15 else lead


def is_trailer_lead(text: str) -> bool:
    """В первом предложении новости речь о ролике (трейлер, тизер)."""
    lead = lead_sentence(text)
    return any(pattern.search(lead) for pattern in SIGNIFICANCE_TRAILER)


def is_repeat_trailer(text: str) -> bool:
    """«Новый / второй / ещё один тизер» — не первый ролик фильма."""
    lead = theme_lead(text)
    return bool(REPEAT_TRAILER_RE.search(lead)) and any(
        pattern.search(lead) for pattern in SIGNIFICANCE_TRAILER
    )


def is_russian_news(text: str) -> bool:
    """Опознаёт российский контент по явной атрибуции или локальной платформе."""
    if RUSSIAN_PRODUCTION_RE.search(text):
        return True
    return bool(
        is_trailer_lead(text)
        and RUSSIAN_SERIES_RE.search(text)
        and RUSSIAN_PLATFORM_RE.search(text)
    )


def is_rumor(text: str) -> bool:
    """Новость ссылается на слух, а не сообщает о случившемся."""
    lead = theme_lead(text)
    if DENIAL_RE.search(lead) or CONFIRMED_RE.search(lead):
        return False
    return bool(RUMOR_RE.search(lead))


def is_box_office_news(text: str) -> bool:
    """Новость о кассе и сборах, а не о крупном событии вокруг проката."""
    lead = theme_lead(text)
    if any(pattern.search(lead) for pattern in SIGNIFICANCE_MAJOR):
        return False
    if not BOX_OFFICE_RE.search(lead):
        return False
    # «Собрал 46,8 млн зрителей» — аудитория. В смешанной новости оставляем
    # кассовый лимит только при отдельном указании на выручку.
    if AUDIENCE_COUNT_RE.search(lead):
        return bool(_EXPLICIT_REVENUE_RE.search(lead))
    return True


def is_cancellation_news(text: str) -> bool:
    """Снятие с графика похоже на отмену для отбора, но не повышает тему."""
    lead = theme_lead(text)
    return bool(
        (CANCELLATION_RE.search(lead) or SCHEDULE_REMOVAL_RE.search(lead))
        and not FORECAST_RE.search(lead)
        and not DENIAL_RE.search(lead)
        and not OPINION_RE.search(lead)
    )


def _verdict(rule: str, theme: float, effect: str, note: str = "") -> ThemeVerdict:
    """Итог базового правила: одна тема и один RuleHit в цепочке."""
    hit = RuleHit(rule=rule, effect=effect, before=None, after=theme, note=note)
    return ThemeVerdict(theme=theme, hits=(hit,))


def base_rating(text: str) -> ThemeVerdict:
    """Базовая тема новости и правило, которое её назначило.

    Тему задаёт первое предложение: смерть или скандал в подробностях
    не должны превращать кастинг в мажорную новость. Прогноз крупного
    события («не окупится») — это мнение, а не событие: минор.
    Опровержение («отрицает, что сериал отменён») — нейтральная новость.
    """
    lead = theme_lead(text)
    if OPINION_RE.search(lead):
        return _verdict(
            "theme.opinion.lead", MINOR_THEME, "мнение → тема 0.5",
            "в первом предложении кто-то высказал мнение",
        )
    reception = RECEPTION_RE.search(lead) or has_site_review(lead)
    if EVAL_OPINION_RE.search(lead) and not (reception or CRITICS_RE.search(lead)):
        # «Оценил(а) …» — мнение, если это не рецензия: критики оценивают
        # фильм на свежесть и кассу, и это реакция, а не чьё-то мнение.
        return _verdict(
            "theme.opinion.eval", MINOR_THEME, "оценка → тема 0.5",
            "«оценил» без рецензии и критиков — чьё-то мнение",
        )
    if TRIVIA_RE.search(lead):
        # Возрастной рейтинг, хронометраж, корпоративный календарь — справка.
        return _verdict(
            "theme.trivia", MINOR_THEME, "справка → тема 0.5",
            "возрастной рейтинг, хронометраж, календарь или место съёмок",
        )
    if any(pattern.search(lead) for pattern in SIGNIFICANCE_MAJOR):
        if FORECAST_RE.search(lead):
            return _verdict(
                "theme.major.forecast", MINOR_THEME, "прогноз → тема 0.5",
                "крупное событие только в прогнозе, а не произошло",
            )
        if DENIAL_RE.search(lead):
            return _verdict(
                "theme.major.denial", NEUTRAL_THEME, "опровержение → тема 1.0",
                "крупное событие опровергнуто",
            )
        return _verdict(
            "theme.major", MAJOR_THEME, "мажор → тема 1.6",
            "увольнение, отмена, провал, скандал или сделка",
        )
    if ICONIC_ROLE_RE.search(lead) and CONFIRMED_CAST_RE.search(lead):
        # Новый Бонд, новый Бэтмен — событие, а не рядовой кастинг.
        return _verdict(
            "theme.iconic_role", TRAILER_THEME, "роль во франшизе → тема 1.4",
            "подтверждённое назначение на главную роль культовой франшизы",
        )
    if STILLS_OF_TRAILER_RE.search(lead):
        # «Кадры из первого трейлера» — кадры, а не ролик.
        return _verdict(
            "theme.trailer.stills", MINOR_THEME, "кадры из ролика → тема 0.5",
            "кадры или постер, а не сам ролик",
        )
    if any(pattern.search(lead) for pattern in SIGNIFICANCE_TRAILER):
        if DIRECTOR_RE.search(lead):
            if REPEAT_TRAILER_RE.search(lead):
                return _verdict(
                    "theme.trailer.director.repeat", TRAILER_THEME,
                    "повторный ролик режиссёра → тема 1.4",
                    "ролик известного режиссёра, но не первый",
                )
            # Ролик известного режиссёра — событие, даже если не первый.
            return _verdict(
                "theme.trailer.director", TRAILER_DIRECTOR_THEME,
                "ролик известного режиссёра → тема 1.6",
                "в первом предложении назван известный режиссёр",
            )
        if ANIMATION_RE.search(lead) and not BIG_ANIMATION_RE.search(lead):
            return _verdict(
                "theme.trailer.animation", NEUTRAL_THEME,
                "ролик мультфильма без крупной студии → тема 1.0",
                "анимация вне Pixar/Disney/Ghibli и других крупных студий",
            )
        # Не первый ролик — как кадры и постеры: вечер 12.11 «второй тизер»
        # «Оружейного барона 2» с весом 1.0 и тремя источниками снова обогнал
        # первый трейлер «Вершины».
        if REPEAT_TRAILER_RE.search(lead):
            return _verdict(
                "theme.trailer.repeat", MINOR_THEME,
                "повторный ролик → тема 0.5",
                "новый/второй/очередной тизер или дубляж",
            )
        return _verdict(
            "theme.trailer", TRAILER_THEME, "трейлер → тема 1.4",
            "первый ролик или тизер",
        )
    if any(pattern.search(lead) for pattern in SIGNIFICANCE_MINOR):
        return _verdict(
            "theme.minor", MINOR_THEME, "минор → тема 0.5",
            "кастинг, кадры, интервью или другое рутинное событие",
        )
    if CASTING_HINT_RE.search(text) and not reception:
        # Актёра назвали не в первом предложении: «…появится Кейт Бишоп.
        # Героиню вновь сыграла Хейли Стайнфелд» — это кастинг, а не событие.
        # Рецензии и кассу не трогаем: там «в исполнении роли» — обычный
        # оборот, а не подбор актёра.
        return _verdict(
            "theme.casting.hint", MINOR_THEME, "кастинг во втором предложении → тема 0.5",
            "подбор актёра описан вне первого предложения",
        )
    if reception:
        return _verdict(
            "theme.reception", TRAILER_THEME, "рецензия или касса → тема 1.4",
            "реакция критиков, сборы или касса",
        )
    # Уточняем только нейтральную подводку. Дальше второго предложения
    # обычно уже справка о фильме или предыдущих работах.
    critics = CRITICS_RE.search(lead)
    if (critics or INTERVIEW_RE.search(text)) and not FACT_LEAD_RE.search(lead):
        second = second_sentence(text)
        if critics and _critics_review(second):
            return _verdict(
                "theme.reception.critics", TRAILER_THEME, "рецензия → тема 1.4",
                "в начале речь о критиках, во втором предложении оценки или рецензии",
            )
        if INTERVIEW_RE.search(second) and (
            OPINION_RE.search(second) or INTERVIEW_SPEECH_RE.search(second)
        ):
            return _verdict(
                "theme.opinion.interview", MINOR_THEME, "интервью → тема 0.5",
                "во втором предложении пересказано высказывание из интервью",
            )
    return _verdict(
        "theme.neutral", NEUTRAL_THEME, "нейтральная новость → тема 1.0",
        "ни одно правило темы не сработало",
    )


def significance_factor(text: str) -> float:
    """Базовая тема новости числом (без поправок на источники и потолки)."""
    return base_rating(text).theme


def _cap(
    hits: list[RuleHit],
    theme: float,
    rule: str,
    new_theme: float,
    effect: str,
    note: str,
) -> float:
    """Применить потолок/множитель: записать RuleHit, только если тема изменилась."""
    if new_theme == theme:
        return theme
    hits.append(
        RuleHit(rule=rule, effect=effect, before=theme, after=new_theme, note=note)
    )
    return new_theme


def reprint_theme_cap(theme: float, text: str, sources) -> float:
    """Перепечатка не поднимает тему до уровня события.

    Русские ленты пересказывают чужую рецензию, и тема 1.4 (как у трейлера)
    давала «Рецензии на сериалы» проходной вес. Трейлеры и мажор не трогаем:
    «второй тизер» из перепечатки всё равно остаётся тем, чем был.
    """
    if theme <= NEUTRAL_THEME:
        return theme
    if not sources or any(str(name) not in REPRINT_SOURCES for name in sources):
        return theme
    lead = theme_lead(text)
    if any(pattern.search(lead) for pattern in SIGNIFICANCE_TRAILER):
        return theme
    if any(pattern.search(lead) for pattern in SIGNIFICANCE_MAJOR):
        return theme
    return NEUTRAL_THEME


def _core_rating(
    text: str,
    sources=(),
    posts: list[dict] | None = None,
) -> ThemeVerdict:
    """База + потолок российского контента + штраф за слух без подтверждения."""
    base = base_rating(text)
    hits = list(base.hits)
    theme = base.theme
    if is_russian_news(text):
        theme = _cap(
            hits, theme, "cap.russian", min(theme, NEUTRAL_THEME),
            "российский контент → потолок 1.0",
            "явные признаки российского производства или платформы",
        )
    if is_rumor(text):
        if posts is not None:
            independent = independent_voices(posts)
        else:
            independent = 1 if set(map(str, sources)) & REPRINT_SOURCES else len(sources)
        if independent < 2:
            theme = _cap(
                hits, theme, "cap.rumor", round(theme * RUMOR_THEME, 3),
                f"слух без подтверждения ×{RUMOR_THEME}",
                f"независимых источников {independent} < 2",
            )
    return ThemeVerdict(theme=theme, hits=tuple(hits))


def theme_for_cluster(text: str, sources, posts: list[dict] | None = None) -> float:
    """Тема истории с поправкой на слух без подтверждения.

    Слух остаётся в подборке, но до второго независимого источника весит
    меньше: «по слухам, Ганна уволили» — не то же самое, что увольнение.
    Независимость считается по ссылкам: две перепечатки одной статьи —
    один источник. Опровержение слуха — факт, его significance_factor и так
    делает нейтральным, повторно не понижаем.
    """
    return _core_rating(text, sources, posts).theme


def rate_story(
    text: str,
    *,
    sources=(),
    posts: list[dict] | None = None,
) -> ThemeVerdict:
    """Полная дневная оценка темы истории — одна точка входа для отбора.

    Порядок поправок сохранён с 13–27.11: база → российский потолок →
    слух без подтверждения → потолок перепечатки → дневной потолок сборов →
    «не первый ролик» хотя бы в одном пересказе.
    """
    core = _core_rating(text, sources, posts)
    hits = list(core.hits)
    theme = core.theme

    # Русская перепечатка пересказывает чужую рецензию: тема 1.4 (уровень
    # трейлера) давала «Рецензии на сериалы» проходной вес.
    theme = _cap(
        hits, theme, "cap.reprint", reprint_theme_cap(theme, text, sources),
        "перепечатка → потолок 1.0",
        "все источники — русские перепечатки, а это не трейлер и не мажор",
    )
    # Сборы в ежедневном посте — рядовая новость, а не «самое интересное
    # за день»: тема 1.0 вместо 1.4. Иначе касса с тремя перепечатками
    # обгоняла трейлеры и крупные события (16.11).
    if is_box_office_news(text) and theme > BOX_OFFICE_DAILY_THEME:
        theme = _cap(
            hits, theme, "cap.box_office_daily", BOX_OFFICE_DAILY_THEME,
            "сборы в дневном посте → потолок 1.0",
            "касса и сборы — рядовая новость дня",
        )
    # Не первый ролик: достаточно, чтобы это сказал хоть один пересказ
    # (12.11: intermedia — «в трейлере», kg-portal — «второй тизер»).
    if theme == TRAILER_THEME and any(
        is_repeat_trailer(post["text"]) for post in posts or ()
    ):
        theme = _cap(
            hits, theme, "cap.repeat_trailer", MINOR_THEME,
            "повторный ролик в одном из пересказов → тема 0.5",
            "хотя бы один пересказ говорит «второй/новый тизер»",
        )
    return ThemeVerdict(theme=theme, hits=tuple(hits))


def week_rating(text: str) -> ThemeVerdict:
    """Тема для «Главного за неделю»: база и поправка на рецензии.

    Та же тема, что и в дневном отборе, кроме одного случая: рецензии и оценки
    критиков тема считает как трейлер (1.4), а для недели это мнение, а не
    событие. Касса и сборы остаются 1.4 — это факт.
    """
    base = base_rating(text)
    if "theme.reception.critics" in base.rules or (
        "theme.reception" in base.rules and _critics_review(theme_lead(text))
    ):
        hit = RuleHit(
            rule="weekly.critics", effect="рецензии в недельном итоге → тема 1.2",
            before=base.theme, after=WEEKLY_CRITICS_THEME,
            note="рецензии и оценки критиков в недельном выпуске — мнение",
        )
        return ThemeVerdict(theme=WEEKLY_CRITICS_THEME, hits=base.hits + (hit,))
    return base


# Реестр id правил. Тест `tests/test_policy.py` сверяет, что любой RuleHit
# из rate_story/week_rating использует id из этого набора: опечатка в id
# нового правила не пройдёт незамеченной, а документация ниже не разъедется
# с кодом. BASE_RULES — базовые темы, CAP_RULES — поправки к ним.
BASE_RULES = (
    "theme.opinion.lead",
    "theme.opinion.eval",
    "theme.opinion.interview",
    "theme.trivia",
    "theme.major.forecast",
    "theme.major.denial",
    "theme.major",
    "theme.iconic_role",
    "theme.trailer.stills",
    "theme.trailer.director",
    "theme.trailer.director.repeat",
    "theme.trailer.animation",
    "theme.trailer.repeat",
    "theme.trailer",
    "theme.minor",
    "theme.casting.hint",
    "theme.reception",
    "theme.reception.critics",
    "theme.neutral",
)
CAP_RULES = (
    "cap.russian",
    "cap.rumor",
    "cap.reprint",
    "cap.box_office_daily",
    "cap.repeat_trailer",
)
WEEKLY_RULES = ("weekly.critics",)
RULE_IDS = frozenset(BASE_RULES + CAP_RULES + WEEKLY_RULES)
