from __future__ import annotations

import logging
from typing import Callable

from app.constants import APP_NAME
from app.core.explorer_api import ExplorerApiClient
from app.core.telegram_bot import TelegramBotClient
from app.models import AlertEvent, TelegramConfig

logger = logging.getLogger("zanowatcher.notifier")


def show_windows_toast(title: str, message: str) -> bool:
    try:
        from winotify import Notification

        toast = Notification(app_id=APP_NAME, title=title[:120], msg=message[:240])
        toast.show()
        return True
    except Exception as exc:
        logger.debug("Windows toast failed: %s", exc)
        return False


class Notifier:
    def __init__(
        self,
        get_telegram_config: Callable[[], TelegramConfig],
        on_alert_recorded: Callable[[AlertEvent], None] | None = None,
    ):
        self._get_telegram_config = get_telegram_config
        self._on_alert_recorded = on_alert_recorded

    def dispatch(self, event: AlertEvent) -> None:
        if self._on_alert_recorded is not None:
            try:
                self._on_alert_recorded(event)
            except Exception:
                pass

        if event.notify_windows:
            toast_body = event.message
            if event.amount_display:
                toast_body = f"{event.amount_display} — {event.message}"
            show_windows_toast(event.title, toast_body)

        tg_cfg = self._get_telegram_config()
        if (
            event.notify_telegram
            and tg_cfg.enabled
            and tg_cfg.is_paired
            and tg_cfg.authorized_chat_id is not None
        ):
            client = TelegramBotClient(tg_cfg.bot_token)
            html_msg = self.format_telegram_event(event)
            ok = client.send_message(tg_cfg.authorized_chat_id, html_msg)
            if not ok:
                logger.warning("Failed to deliver Telegram alert for %s", event.wallet_label)

    @staticmethod
    def format_telegram_event(event: AlertEvent) -> str:
        esc = TelegramBotClient.escape
        lines = [
            f"<b>{esc(event.title)}</b>",
            f"Wallet: <code>{esc(event.wallet_label)}</code>",
        ]
        if event.amount_display:
            usd_part = f" ({esc(event.usd_display)})" if event.usd_display else ""
            lines.append(f"Amount: <b>{esc(event.amount_display)}</b>{usd_part}")
        if event.message:
            lines.append(esc(event.message))
        if event.tx_hash:
            tx_url = ExplorerApiClient.get_tx_url(event.tx_hash)
            lines.append(f"🔗 <a href='{tx_url}'>View on Zano Explorer</a>")
        return "\n".join(lines)
