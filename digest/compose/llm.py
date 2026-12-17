"""Провайдеры модели: Gemini и Yandex AI Studio, ретраи, перебор моделей, `_llm_attempt`."""

from __future__ import annotations

import re
import time
from ..config import Config
from ..constants import GEMINI_API, LOG
from ..http import describe_error, post_request
from ..text import visible_length
from .budget import POST_LIMIT
from .links import report_link_gaps
from .render import build_digest, fallback_line
from .validate import parse_llm_news_lenient


def call_gemini(cfg: Config, prompt: str) -> str | None:
    headers = {"x-goog-api-key": cfg.gemini_key, "Content-Type": "application/json"}
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.35, "maxOutputTokens": 1200},
    }

    for model in cfg.models:
        for attempt in range(2):
            started = time.monotonic()
            try:
                response = post_request(
                    f"{GEMINI_API}/models/{model}:generateContent",
                    headers=headers,
                    json=payload,
                    timeout=25,
                )
            except Exception as exc:  # noqa: BLE001
                error = describe_error(exc)
                LOG.warning("Gemini %s: %s", model, error)
                # Таймаут повторять бессмысленно: модель медленная, ждать ещё 25 с
                # хуже, чем сразу спросить следующую. Кратковременную сетевую
                # ошибку (сброс соединения) — повторяем ту же модель.
                if "timeout" in error.lower() or "timeout" in type(exc).__name__.lower():
                    break
                if attempt == 0:
                    time.sleep(2 ** attempt)
                    continue
                break

            if response.status_code == 200:
                try:
                    data = response.json()
                    candidates = data.get("candidates") or []
                    first = candidates[0] if candidates else {}
                    if not isinstance(first, dict):
                        first = {}
                    content = first.get("content")
                    parts = content.get("parts") if isinstance(content, dict) else None
                    # API иногда присылает text: null или не строку — такой
                    # ответ считаем пустым, а не роняем весь запуск.
                    text = "".join(
                        part["text"]
                        for part in (parts or [])
                        if isinstance(part, dict) and isinstance(part.get("text"), str)
                    ).strip()
                    finish = first.get("finishReason")
                except (ValueError, IndexError, AttributeError, TypeError):
                    text, finish = "", None
                if finish == "MAX_TOKENS":
                    LOG.warning("Gemini %s: ответ оборван по лимиту токенов", model)
                    break
                if text:
                    LOG.info("Gemini %s ответил за %.1f с", model, time.monotonic() - started)
                    return text.replace("```html", "").replace("```", "").strip()
                LOG.warning("Gemini %s: пустой ответ", model)
                break

            if response.status_code in (400, 403, 404):
                LOG.warning("Gemini %s: HTTP %s (модель недоступна)", model, response.status_code)
                break

            LOG.warning("Gemini %s: HTTP %s", model, response.status_code)
            if response.status_code == 429:
                retry_after = response.headers.get("Retry-After", "")
                if retry_after.isdigit() and int(retry_after) <= 10 and attempt == 0:
                    time.sleep(int(retry_after))
                    continue
                # Квота модели кончилась — следующая модель, а не повтор.
                break
            time.sleep(2 ** attempt)

    return None


def yandex_model_uri(folder: str, name: str) -> str:
    """Полный URI модели: короткое имя дополняем каталогом, полный URI не трогаем."""
    return name if "://" in name else f"gpt://{folder}/{name}"


def _message_text(content) -> str:
    """Текст ответа OpenAI-совместимого API: строка или список частей."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(
            part.get("text", "")
            for part in content
            if isinstance(part, dict) and isinstance(part.get("text"), str)
        )
    return ""


def _call_yandex_model(
    cfg: Config, model_name: str, prompt: str
) -> tuple[str | None, bool]:
    """Одна модель Yandex AI Studio. Возвращает (текст | None, ошибка авторизации)."""
    model = yandex_model_uri(cfg.yandex_folder, model_name)
    headers = {
        "Authorization": f"Api-Key {cfg.yandex_key}",
        "x-folder-id": cfg.yandex_folder,
        "Content-Type": "application/json",
    }
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.35,
        "max_tokens": 1200,
    }
    # DeepSeek по умолчанию включает режим рассуждений и съедает весь лимит
    # токенов на размышления, оставляя пустой content. Для дайджеста
    # рассуждения не нужны — просим обычный режим.
    if "deepseek" in model_name.lower():
        payload["thinking"] = {"type": "disabled"}
        payload["reasoning_effort"] = "none"
        payload["max_tokens"] = 2000

    for attempt in range(2):
        try:
            response = post_request(
                f"{cfg.yandex_base_url}/chat/completions",
                headers=headers,
                json=payload,
                timeout=30,
            )
        except Exception as exc:  # noqa: BLE001
            LOG.warning("Yandex AI Studio [%s]: %s", model_name, describe_error(exc))
            time.sleep(2 ** attempt)
            continue

        if response.status_code == 200:
            try:
                data = response.json()
                choice = data["choices"][0]
                message = choice["message"]
                text = _message_text(message.get("content")).strip()
            except Exception:  # noqa: BLE001
                data = {}
                choice = {}
                message = {}
                text = ""
            if text and choice.get("finish_reason") == "length":
                LOG.warning("Yandex AI Studio [%s]: ответ оборван по лимиту токенов", model_name)
                return None, False
            if text:
                return text.replace("```html", "").replace("```", "").strip(), False
            LOG.warning(
                "Yandex AI Studio [%s]: пустой ответ (finish_reason=%s, usage=%s, поля=%s)",
                model_name,
                choice.get("finish_reason"),
                data.get("usage"),
                sorted(message),
            )
            return None, False

        if response.status_code == 401:
            LOG.warning(
                "Yandex AI Studio [%s]: HTTP 401 (ключ или каталог недоступны)",
                model_name,
            )
            return None, True

        if response.status_code == 403:
            # 403 бывает запретом конкретной модели, а не ключа: пробуем следующую.
            LOG.warning(
                "Yandex AI Studio [%s]: HTTP 403 (модель запрещена)",
                model_name,
            )
            return None, False

        if response.status_code in (400, 404):
            LOG.warning(
                "Yandex AI Studio [%s]: HTTP %s (модель недоступна)",
                model_name,
                response.status_code,
            )
            return None, False

        LOG.warning("Yandex AI Studio [%s]: HTTP %s", model_name, response.status_code)
        time.sleep(2 ** attempt)

    return None, False


def call_yandex(cfg: Config, prompt: str) -> str | None:
    """Резервный генератор: Yandex AI Studio (OpenAI-совместимый API).

    Пробуем модели по порядку из YANDEX_MODELS. Если первая отключена или
    недоступна в каталоге, переходим к следующей.
    """
    if not cfg.yandex_key or not cfg.yandex_folder:
        return None

    for model_name in cfg.yandex_models:
        text, auth_error = _call_yandex_model(cfg, model_name, prompt)
        if text:
            LOG.info("Yandex AI Studio: ответила модель %s", model_name)
            return text
        if auth_error:
            break

    return None


def _llm_attempt(
    cfg,
    caller,
    prompt,
    now,
    selected_news,
    celebrities,
    premieres,
    budgets,
):
    """Один вызов модели с проверкой: (готовый пост | None, причины брака | None).

    Строки проверяются по отдельности: не прошедшая строка заменяется
    пересказом источника, остальные остаются от модели. Нумерация и число
    строк по-прежнему строгие — иначе ответ не разобрать.
    """
    text = caller(cfg, prompt)
    if not text:
        return None, None
    lines, reasons = parse_llm_news_lenient(text, selected_news, budgets)
    if lines is None:
        LOG.info("Ответ модели, который отбракован:\n%s", text.strip()[:1500])
        return None, reasons
    if all(line is None for line in lines):
        LOG.info("Все строки модели не прошли проверку:\n%s", text.strip()[:1500])
        return None, reasons
    if reasons:
        LOG.info(
            "Часть строк модели не прошла проверку, беру источник: %s",
            "; ".join(reasons),
        )
    result: list[str] = []
    for index, (line, source, budget) in enumerate(
        zip(lines, selected_news, budgets), 1
    ):
        if line is None:
            line = fallback_line(source, budget)
            LOG.info("Новость %s: строка модели не прошла, беру источник", index)
        LOG.info("Пересказ %s: %s ← %s", index, re.sub(r"<[^>]+>", "", line)[:120], source[:80])
        result.append(line)
    report_link_gaps(result, selected_news)
    digest = build_digest(now, result, celebrities, premieres)
    length = visible_length(digest)
    if length > POST_LIMIT:
        # Не отбраковываем: publish отправит пост текстом без коллажа.
        LOG.warning(
            "Пост %s символов > %s — уйдёт текстом без коллажа", length, POST_LIMIT
        )
    return digest, None


def _rotate_models(items: tuple[str, ...], offset: int) -> tuple[str, ...]:
    """Сдвиг списка моделей: перегенерация начинает со следующей модели."""
    if not items or not offset:
        return items
    offset %= len(items)
    return items[offset:] + items[:offset]
