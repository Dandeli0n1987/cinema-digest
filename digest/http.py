"""HTTP-сессия с ретраями и обёртки над Telegram Bot API."""

from __future__ import annotations

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from .config import (
    Config,
)


def build_session(retries: int = 2) -> requests.Session:
    session = requests.Session()
    session.headers.update(
        {"User-Agent": "CinemaDigestBot/2.0 (+https://github.com/Dandeli0n1987/cinema-digest)"}
    )
    retry = Retry(
        total=retries,
        connect=retries,
        read=retries,
        status=retries,
        backoff_factor=0.8,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=frozenset({"GET"}),
        respect_retry_after_header=True,
        raise_on_status=False,
    )
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    return session


SESSION = build_session()


# Тяжёлый WDQS иногда отвечает по 60 секунд; для необязательного запроса
# (россияне) лучше быстро сдаться, чем растягивать запуск на несколько минут.
WDQS_ONCE = build_session(retries=0)


def describe_error(exc: BaseException) -> str:
    """Короткое описание ошибки без URL: в URL лежат токены."""
    # Свои RuntimeError бот собирает сам и без URL — их текст и есть суть
    # («Сетевая ошибка: ReadTimeout»), иначе в логе остаётся голое «RuntimeError».
    if type(exc) is RuntimeError and str(exc):
        return str(exc)
    response = getattr(exc, "response", None)
    status = getattr(response, "status_code", None)
    return type(exc).__name__ + (f" (HTTP {status})" if status else "")


def get_json(url: str, *, session=None, **kwargs):
    response = (session or SESSION).get(url, **kwargs)
    response.raise_for_status()
    return response.json()


def post_request(url: str, **kwargs) -> requests.Response:
    """POST с «безопасной» ошибкой: requests кладёт URL с токеном в текст."""
    try:
        return SESSION.post(url, **kwargs)
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"Сетевая ошибка: {describe_error(exc)}") from None


def tg_url(cfg: Config, method: str) -> str:
    return f"https://api.telegram.org/bot{cfg.tg_token}/{method}"


def tg_ok(response: requests.Response) -> bool:
    try:
        return response.status_code == 200 and response.json().get("ok") is True
    except ValueError:
        return False
