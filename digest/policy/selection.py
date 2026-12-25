"""Ограничения отбора в пост: именованные правила, почему история не взята.

Отбор (`ranking.select_top_clusters`) сортирует кластеры по весу и зовёт
`SelectionState.try_add(cluster, profile, channel_limit)`. Профиль кандидата
(текст, вес, тип, ссылка, франшиза, человек) считает ranking — там механика
ссылок и сущностей; здесь — только правила продукта и их порядок:

1. `select.russian_min_weight` — российская новость ниже порога хайпа 1.4;
2. `select.video_without_link` — ролик без единой допустимой ссылки;
3. `select.trailer_cap` — роликов уже `max_trailers` (по умолчанию 2);
4. `select.channel_limit` — канал занял свою квоту (общая история её не тратит);
5. `select.franchise_duplicate` — франшиза уже в подборке;
6. `select.subject_duplicate` — про этого человека уже есть новость;
7. `select.below_threshold` — вес ниже порога (для мнения — свой порог 1.4);
8. `select.box_office_duplicate` — новость про сборы уже есть;
9. `select.cancellation_duplicate` — закрытие этого проекта уже выбрано;
10. `select.cancellation_cap` — достигнут лимит новостей об отменах или закрытиях.

Первый проход — с лимитом канала `MAX_NEWS_PER_CHANNEL`, второй (если слотов
не хватило) — с лимитом на один больше. Другие ограничения сохраняются.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .themes import OPINION_MIN_WEIGHT, RUSSIAN_NEWS_MIN_WEIGHT

SELECTION_RULES = (
    "select.russian_min_weight",
    "select.video_without_link",
    "select.trailer_cap",
    "select.channel_limit",
    "select.franchise_duplicate",
    "select.subject_duplicate",
    "select.below_threshold",
    "select.box_office_duplicate",
    "select.cancellation_duplicate",
    "select.cancellation_cap",
)


@dataclass(frozen=True)
class SelectionRejection:
    """Почему кандидат не взят: id правила, причина и подробность для лога."""

    rule: str
    reason: str
    detail: str = ""


@dataclass
class SelectionState:
    """Состояние одной подборки: что уже выбрано и какие лимиты действуют."""

    limit: int
    min_weight: float = 0.0
    min_count: int = 0
    max_trailers: int | None = None
    selected: list[dict] = field(default_factory=list)
    per_channel: dict[str, int] = field(default_factory=dict)
    used_franchises: set[str] = field(default_factory=set)
    used_subjects: set[str] = field(default_factory=set)
    used_box_office: bool = False
    trailers: int = 0
    below: dict[int, dict] = field(default_factory=dict)
    # Последняя причина отказа по каждому кандидату (id(cluster) → отказ):
    # нужно для режима объяснений и разбора «почему не взяли».
    rejections: dict[int, SelectionRejection] = field(default_factory=dict)
    max_cancellations: int | None = None
    cancellations: int = 0
    cancelled_titles: set[str] = field(default_factory=set)

    def good_enough(self, profile: dict) -> bool:
        """Проходит ли кандидат порог веса.

        Мнение-новость не заполняет минимум поста и идёт только с весом
        уровня трейлера (`OPINION_MIN_WEIGHT`), как и раньше.
        """
        weight = profile["weight"]
        if profile.get("opinion"):
            return weight >= OPINION_MIN_WEIGHT
        return len(self.selected) < self.min_count or weight >= self.min_weight

    def rejection(
        self,
        cluster: dict,
        profile: dict,
        channel_limit: int | None,
    ) -> SelectionRejection | None:
        """Первое нарушенное правило или None, если кандидата можно взять."""
        hidden = cluster["text"][:90]
        if profile["russian"] and profile["weight"] < RUSSIAN_NEWS_MIN_WEIGHT:
            return SelectionRejection(
                "select.russian_min_weight",
                f"российская новость ниже порога хайпа {RUSSIAN_NEWS_MIN_WEIGHT:.1f}: {hidden}",
            )
        # Ролик без ссылки не выпускаем: смотреть его негде, а «если новость
        # важная — ссылка бы нашлась» (решение автора 18.11). Обычная новость
        # без первоисточника выходит как есть, без ссылки.
        if profile["video_without_link"]:
            return SelectionRejection(
                "select.video_without_link", f"ролик без ссылки: {hidden}"
            )
        if (
            self.max_trailers is not None
            and profile["trailer"]
            and self.trailers >= self.max_trailers
        ):
            return SelectionRejection(
                "select.trailer_cap",
                f"роликов уже {self.trailers} (потолок {self.max_trailers}): {hidden}",
            )
        # Лимит на канал нужен, чтобы большой канал не занял все слоты.
        # История, которую подтвердили несколько источников, — не его
        # «монополия», поэтому квоту канала она не тратит.
        if (
            channel_limit is not None
            and not profile["shared"]
            and self.per_channel.get(profile["channel"], 0) >= channel_limit
        ):
            return SelectionRejection(
                "select.channel_limit",
                f"лимит канала {channel_limit} для @{profile['channel']}",
            )
        key = profile["franchise"]
        if key and key in self.used_franchises:
            return SelectionRejection(
                "select.franchise_duplicate", f"франшиза «{key}» уже в подборке"
            )
        subject = profile["subject"]
        if subject and subject in self.used_subjects:
            return SelectionRejection(
                "select.subject_duplicate",
                f"уже есть новость про «{subject}»",
                detail=subject,
            )
        if not self.good_enough(profile):
            return SelectionRejection(
                "select.below_threshold",
                f"вес {profile['weight']:.2f} ниже порога",
            )
        if profile["box_office"] and self.used_box_office:
            return SelectionRejection(
                "select.box_office_duplicate", "новость про сборы уже есть"
            )
        if profile.get("cancellation_title") in self.cancelled_titles:
            return SelectionRejection(
                "select.cancellation_duplicate", "закрытие этого проекта уже в подборке"
            )
        if (
            profile.get("cancellation")
            and self.max_cancellations is not None
            and self.cancellations >= self.max_cancellations
        ):
            return SelectionRejection(
                "select.cancellation_cap", f"уже выбрано отмен и закрытий: {self.cancellations}",
            )
        return None

    def try_add(
        self,
        cluster: dict,
        profile: dict,
        channel_limit: int | None,
    ) -> SelectionRejection | None:
        """Попробовать взять кандидата.

        None — взят (состояние обновлено); иначе правило-причина. Кандидаты
        ниже порога дополнительно запоминаются в `below` для итогового лога.
        """
        rejection = self.rejection(cluster, profile, channel_limit)
        if rejection is not None:
            if rejection.rule == "select.below_threshold":
                self.below.setdefault(id(cluster), cluster)
            self.rejections[id(cluster)] = rejection
            return rejection
        self.rejections.pop(id(cluster), None)
        self.selected.append(cluster)
        if profile["trailer"]:
            self.trailers += 1
        if profile.get("cancellation"):
            self.cancellations += 1
            if profile.get("cancellation_title"):
                self.cancelled_titles.add(profile["cancellation_title"])
        if not profile["shared"]:
            self.per_channel[profile["channel"]] = (
                self.per_channel.get(profile["channel"], 0) + 1
            )
        if profile["franchise"]:
            self.used_franchises.add(profile["franchise"])
        if profile["subject"]:
            self.used_subjects.add(profile["subject"])
        if profile["box_office"]:
            self.used_box_office = True
        return None
