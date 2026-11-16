"""Отправка поста в Telegram."""

from __future__ import annotations

import html
import json
import re

from .config import (
    Config,
)
from .constants import (
    LOG,
)
from .http import (
    post_request,
    tg_ok,
    tg_url,
)
from .text import (
    visible_length,
)


def _message_id(response) -> int | None:
    try:
        return int(response.json()["result"]["message_id"])
    except (ValueError, KeyError, TypeError):
        return None


def send_to_telegram(cfg: Config, text: str, collage) -> int | None:
    """Публикует пост; возвращает message_id в канале (для архива), если Telegram его дал."""
    if not text.strip():
        raise RuntimeError("Пустой текст дайджеста")

    length = visible_length(text)
    LOG.info("Длина видимого текста: %s символов", length)
    if length > 4096:
        raise RuntimeError(f"Текст слишком длинный для Telegram: {length} символов")

    if collage is not None and length <= 1024:
        response = post_request(
            tg_url(cfg, "sendPhoto"),
            data={"chat_id": cfg.tg_chat_id, "caption": text, "parse_mode": "HTML"},
            files={"photo": ("collage.jpg", collage, "image/jpeg")},
            timeout=40,
        )
        if tg_ok(response):
            LOG.info("Дайджест опубликован с коллажем")
            return _message_id(response)
        LOG.warning("sendPhoto: HTTP %s %s", response.status_code, response.text[:200])

    response = post_request(
        tg_url(cfg, "sendMessage"),
        data={
            "chat_id": cfg.tg_chat_id,
            "text": text,
            "parse_mode": "HTML",
            "link_preview_options": json.dumps({"is_disabled": True}),
        },
        timeout=30,
    )
    if tg_ok(response):
        LOG.info("Дайджест опубликован текстом")
        return _message_id(response)

    LOG.warning("sendMessage: HTTP %s %s", response.status_code, response.text[:200])
    plain = html.unescape(re.sub(r"<[^>]+>", "", text))
    response = post_request(
        tg_url(cfg, "sendMessage"),
        data={
            "chat_id": cfg.tg_chat_id,
            "text": plain,
            "link_preview_options": json.dumps({"is_disabled": True}),
        },
        timeout=30,
    )
    if not tg_ok(response):
        raise RuntimeError(
            f"Telegram отклонил пост: HTTP {response.status_code} {response.text[:200]}"
        )
    LOG.warning("Дайджест опубликован без разметки: все ссылки потеряны")
    return _message_id(response)
