"""Навигация «Киновестника»: оглавления рубрик и закреп, которые бот обновляет сам.

Отдельная точка входа, в `main()` дайджеста не встроена. Канал читается с
публичной страницы t.me/s/<канал>, а не через getUpdates: обновления бота
забирает и подтверждает дайджест.

    python nav.py --dry-run     # прочитать канал и показать тексты, ничего не отправляя
    python nav.py --full-scan   # пролистать канал целиком

Переменные окружения: TELEGRAM_BOT_TOKEN, TELEGRAM_ADMIN_CHAT_ID (необязательно),
NAV_CHANNEL (по умолчанию канал из nav_config.json; для проверки — тестовый),
NAV_CONFIG, NAV_STATE_FILE, DRY_RUN, FULL_SCAN.
"""

from __future__ import annotations

import argparse
import logging
import os
import re
from pathlib import Path

from digest.constants import LOG
from digest.nav_publish import send_admin
from digest.nav_run import NavSettings, run_navigation
from digest.navigation import load_config

MAX_ADMIN_WARNINGS = 8


class WarningCollector(logging.Handler):
    """Копит предупреждения «Навигация: …», чтобы в конце запуска отправить их админу."""

    def __init__(self) -> None:
        super().__init__(level=logging.WARNING)
        self.messages: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        try:
            message = record.getMessage()
        except Exception:  # noqa: BLE001
            return
        if message.startswith("Навигация:") and message not in self.messages:
            self.messages.append(message)


def env_flag(name: str) -> bool:
    return os.getenv(name, "").strip().lower() in {"1", "true", "yes", "on"}


def channel_name(raw: str) -> str:
    """'@vestnikkino', 't.me/s/vestnikkino' или 'vestnikkino' → 'vestnikkino'."""
    raw = (raw or "").strip().rstrip("/")
    match = re.search(r"t\.me/(?:s/)?([A-Za-z0-9_]+)", raw, re.IGNORECASE)
    name = match.group(1) if match else raw.lstrip("@")
    if not re.fullmatch(r"[A-Za-z0-9_]{4,}", name):
        raise SystemExit(f"NAV_CHANNEL «{raw}» не похож на публичный канал (нужно имя вида @name)")
    return name


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Навигация Киновестника")
    parser.add_argument("--dry-run", action="store_true", help="ничего не отправлять, показать тексты")
    parser.add_argument("--full-scan", action="store_true", help="пролистать канал целиком")
    parser.add_argument("--initialize", action="store_true", help="создать оглавления для нового канала")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    collector = WarningCollector()
    LOG.addHandler(collector)

    config = load_config(Path(os.getenv("NAV_CONFIG", "").strip() or "nav_config.json"))
    dry_run = args.dry_run or env_flag("DRY_RUN")
    raw_channel = os.getenv("NAV_CHANNEL", "").strip()
    if not raw_channel and not dry_run:
        # Публикация в настоящий канал — только по явному решению: переменная задаётся руками.
        raise SystemExit(
            "NAV_CHANNEL не задан: публикация в канал по умолчанию отключена. "
            "Укажи канал явно (например, @имя_тестового_канала); для «Киновестника» это отдельный шаг."
        )
    settings = NavSettings(
        channel=channel_name(raw_channel or config["channel"]),
        token=os.getenv("TELEGRAM_BOT_TOKEN", "").strip() or None,
        admin_chat_id=os.getenv("TELEGRAM_ADMIN_CHAT_ID", "").strip() or None,
        state_file=Path(os.getenv("NAV_STATE_FILE", "").strip() or "nav_state.json"),
        dry_run=dry_run,
        full_scan=args.full_scan or env_flag("FULL_SCAN"),
        initialize=args.initialize,
    )
    result = run_navigation(settings, config)

    if collector.messages and not settings.dry_run:
        shown = collector.messages[:MAX_ADMIN_WARNINGS]
        text = "⚠️ Навигация: предупреждения запуска\n\n" + "\n".join(f"• {line}" for line in shown)
        if len(collector.messages) > len(shown):
            text += f"\n…и ещё {len(collector.messages) - len(shown)}"
        send_admin(settings.token or "", settings.admin_chat_id, text)
    return 1 if result.errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
