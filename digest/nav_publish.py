"""Отправка и правка служебных постов навигации через Telegram Bot API.

Токен лежит в адресе запроса, поэтому ошибки здесь описываются только текстом
ответа Telegram и `describe_error`, но не адресом.
"""

from __future__ import annotations

import json
import time
from types import SimpleNamespace

from .constants import LOG
from .http import post_request, tg_url

MAX_RETRY_AFTER = 120
RETRIES = 3


class NavTelegramError(RuntimeError):
    """Telegram отклонил запрос навигации."""


def _description(response) -> str:
    try:
        return str(response.json().get("description") or response.text)[:200]
    except (ValueError, AttributeError):
        return str(getattr(response, "text", ""))[:200]


def _retry_after(body: dict) -> int:
    """Пауза из Retry-After ответа Telegram; нечисловое значение — по умолчанию."""
    try:
        seconds = int((body.get("parameters") or {}).get("retry_after", 5))
    except (TypeError, ValueError):
        return 5
    return min(max(seconds, 0) + 1, MAX_RETRY_AFTER)


class Publisher:
    """Пост, правка и закреп в одном канале. Все посты уходят без уведомления."""

    def __init__(self, token: str, chat_id: str, *, pause: float = 1.0) -> None:
        self._bot = SimpleNamespace(tg_token=token)
        self.chat_id = chat_id
        self.pause = pause

    def _call(self, method: str, data: dict) -> dict:
        """Вызов метода; 429 пережидает по Retry-After. Возвращает JSON ответа."""
        last = ""
        for attempt in range(RETRIES):
            response = post_request(tg_url(self._bot, method), data=data, timeout=30)
            try:
                body = response.json()
            except ValueError:
                body = {}
            if response.status_code == 200 and body.get("ok") is True:
                return body
            last = f"HTTP {response.status_code}: {_description(response)}"
            if response.status_code == 429 and attempt + 1 < RETRIES:
                wait = _retry_after(body)
                LOG.info("Навигация: Telegram просит подождать %s с (429), жду", wait)
                time.sleep(wait)
                continue
            break
        raise NavTelegramError(f"{method}: {last}")

    def _text_data(self, text: str) -> dict:
        return {
            "chat_id": self.chat_id,
            "text": text,
            "parse_mode": "HTML",
            "link_preview_options": json.dumps({"is_disabled": True}),
        }

    def send(self, text: str) -> int:
        data = {**self._text_data(text), "disable_notification": "true"}
        body = self._call("sendMessage", data)
        if self.pause:
            time.sleep(self.pause)
        return int(body["result"]["message_id"])

    def edit(self, message_id: int, text: str) -> str:
        """«edited», «same» (Telegram: message is not modified) или «missing» (сообщение удалили)."""
        data = {**self._text_data(text), "message_id": message_id}
        try:
            self._call("editMessageText", data)
        except NavTelegramError as exc:
            reason = str(exc)
            if "message is not modified" in reason:
                return "same"
            if "message to edit not found" in reason or "MESSAGE_ID_INVALID" in reason:
                return "missing"
            raise
        if self.pause:
            time.sleep(self.pause)
        return "edited"

    def pin(self, message_id: int) -> None:
        self._call(
            "pinChatMessage",
            {"chat_id": self.chat_id, "message_id": message_id, "disable_notification": "true"},
        )


def send_admin(token: str, admin_chat_id: str | None, text: str) -> bool:
    """Сообщение админу в чат бота. Без TELEGRAM_ADMIN_CHAT_ID остаётся только лог."""
    if not admin_chat_id:
        LOG.info("TELEGRAM_ADMIN_CHAT_ID не задан — сообщение админу только в логе:\n%s", text)
        return False
    try:
        Publisher(token, admin_chat_id, pause=0)._call(
            "sendMessage", {"chat_id": admin_chat_id, "text": text, "disable_web_page_preview": "true"}
        )
    except Exception as exc:  # noqa: BLE001
        LOG.warning("Навигация: не удалось отправить сообщение админу: %s", exc)
        return False
    return True
