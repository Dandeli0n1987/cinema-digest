"""Регрессионные снимки: реальные страницы каналов и RSS на конкретный момент.

Каждый снимок — папка в tests/regression/<имя>/:
    meta.json      — когда снят, какие источники, какие файлы каким URL отвечают
    *.html / *.xml — страницы как есть
    expected.json  — какие новости должны попасть в пост (проверено человеком)

Снимки делает tools/snapshot.py. Здесь — общая часть: прогнать отбор
по снимку без сети и сравнить с ожиданием.
"""

from __future__ import annotations

import datetime as dt
import json
import re
import sys
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import main as m  # noqa: E402
from digest import state as state_mod  # noqa: E402
from digest.text import strip_emoji  # noqa: E402

REGRESSION_DIR = ROOT / "tests" / "regression"

# Сравниваем новости по началу текста: этого хватает, чтобы отличить
# одну историю от другой, и не ломается от мелких правок обрезки.
PREFIX_CHARS = 80


def news_key(text: str) -> str:
    # Ссылки не учитываем: бот может вставить в текст ссылку соседнего
    # пересказа, а новость от этого другой не становится.
    text = re.sub(r"\s*\(https?://[^)\s]+\)", "", str(text))
    # Эмодзи — украшение канала, а не новость: с 21.11 они вычищаются из
    # текста, эталоны старых снимков записаны вместе с ними.
    text = strip_emoji(text)
    text = re.sub(r"\s+", " ", text).strip().lower()
    return text[:PREFIX_CHARS]


def same_news(actual: str, expected: str) -> bool:
    """Та же новость: начала текстов совпадают (эталон можно записать короче)."""
    a, e = news_key(actual), news_key(expected)
    return bool(a and e) and (a.startswith(e) or e.startswith(a))


def compare(actual: list[str], expected: list) -> tuple[list[str], list[str]]:
    """Сравнивает выбор с эталоном без учёта порядка.

    Пункт эталона — строка или список допустимых вариантов (одна история
    из разных каналов). Возвращает (чего не хватает, что лишнее).
    """
    left = list(actual)
    missing: list[str] = []
    for item in expected:
        options = item if isinstance(item, list) else [item]
        hit = next((a for a in left if any(same_news(a, o) for o in options)), None)
        if hit is None:
            missing.append(" | ".join(options))
        else:
            left.remove(hit)
    return missing, left


def check_expected(actual: list[str], expected: dict) -> tuple[list[str], list[str]]:
    """(чего не хватает, что лишнее) для эталона.

    Полный эталон — "selected": ровно эти новости, в любом порядке.
    Частичный — "required" (обязаны попасть) и "forbidden" (не должны);
    остальные места свободны: удобно, когда человек сказал, что точно нужно
    и что точно нет, но не назвал замену.
    """
    if "selected" in expected:
        return compare(actual, expected["selected"])
    missing, _ = compare(actual, expected.get("required", []))
    extra = [
        item for item in actual
        if any(
            same_news(item, option)
            for bad in expected.get("forbidden", [])
            for option in (bad if isinstance(bad, list) else [bad])
        )
    ]
    return missing, extra


def make_cfg(meta: dict) -> m.Config:
    return m.Config(
        tg_token="", tg_chat_id="", gemini_key="", tmdb_key="",
        admin_chat_id=None, allowed_user_ids=frozenset(),
        channel_urls=tuple(meta["channels"]), rss_urls=tuple(meta.get("rss", [])),
        models=(), state_file=Path("state-regression.json"),
        force=False, dry_run=True,
        min_news_views=int(meta.get("min_news_views", 0)),
        news_max_age_hours=int(meta.get("news_max_age_hours", m.DEFAULT_NEWS_MAX_AGE_HOURS)),
        min_news_weight=float(meta.get("min_news_weight", m.DEFAULT_MIN_NEWS_WEIGHT)),
        digest_url=meta["digest_url"],
        ru_quota=0, ru_quota_min_fame=2.4, min_actor_fame=2.3,
        premiere_min_popularity=35, premiere_min_votes=10,
        yandex_key="", yandex_folder="", yandex_models=(), yandex_base_url="",
    )


def fake_session_get(case_dir: Path, meta: dict):
    """SESSION.get, который отвечает файлами снимка, а не сетью."""
    pages = meta["pages"]

    def get(url, *args, **kwargs):
        page = pages.get(url)
        if page is None:
            raise OSError(f"нет в снимке: {url}")
        content = (case_dir / page["file"]).read_bytes()
        encoding = page.get("encoding") or "utf-8"
        response = mock.Mock()
        response.status_code = 200
        response.content = content
        response.encoding = page.get("encoding")
        response.text = content.decode(encoding, errors="replace")
        response.raise_for_status = mock.Mock()
        return response

    return get


def run_case(case_dir: Path) -> list[str]:
    """Отбор новостей по снимку: те же шаги, что в main(), без сети и модели."""
    meta = json.loads((case_dir / "meta.json").read_text(encoding="utf-8"))
    cfg = make_cfg(meta)
    now_utc = dt.datetime.fromisoformat(meta["captured_at"])
    day = now_utc.astimezone(m.MSK).date()

    # Автоснимки запусков хранят то, что бот видел: прошлый кинодень
    # (мог прийти и из state.json) и новости, присланные боту.
    user_news = list(meta.get("user_news", []))[:3]
    with mock.patch.object(m.SESSION, "get", side_effect=fake_session_get(case_dir, meta)), \
            mock.patch.object(state_mod, "load_state", return_value={}):
        if "previous_news" in meta:
            previous_news = list(meta["previous_news"])
        else:
            previous_news = m.load_previous_news(cfg, day)
        if len(user_news) >= 3:
            return []
        picked = m.get_top_channel_news(
            cfg,
            exclude_news=user_news,
            previous_news=previous_news,
            limit=3 - len(user_news),
            min_count=max(0, m.MIN_NEWS - len(user_news)),
            now_utc=now_utc,
        )
    chosen = list(user_news)
    result = []
    for post in picked:
        if not m.is_duplicate(post, chosen):
            chosen.append(post)
            result.append(post)
    return result


def load_expected(case_dir: Path) -> dict:
    return json.loads((case_dir / "expected.json").read_text(encoding="utf-8"))


def case_dirs() -> list[Path]:
    if not REGRESSION_DIR.is_dir():
        return []
    return sorted(
        path for path in REGRESSION_DIR.iterdir()
        if (path / "meta.json").is_file() and (path / "expected.json").is_file()
    )
