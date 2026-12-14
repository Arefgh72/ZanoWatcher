from __future__ import annotations

import html
import secrets
import time
from typing import Any

import requests

from app.constants import TELEGRAM_API_BASE


class TelegramError(RuntimeError):
    pass


class TelegramBotClient:
    def __init__(self, bot_token: str, timeout: float = 12.0):
        self.bot_token = bot_token.strip()
        self.timeout = timeout
        self.base_url = f"{TELEGRAM_API_BASE}/bot{self.bot_token}"

    @staticmethod
    def generate_pairing_code() -> str:
        return f"ZANO-{secrets.token_hex(2).upper()}-{secrets.token_hex(2).upper()}"

    def verify_token(self) -> dict[str, Any]:
        if not self.bot_token or ":" not in self.bot_token:
            raise TelegramError("Invalid bot token format.")
        try:
            resp = requests.get(f"{self.base_url}/getMe", timeout=self.timeout)
            body = resp.json()
        except Exception as exc:
            raise TelegramError(f"Failed to contact Telegram API: {exc}") from exc

        if not body.get("ok"):
            raise TelegramError(str(body.get("description", "Invalid bot token.")))
        return body["result"]

    def flush_updates(self) -> int:
        try:
            resp = requests.get(
                f"{self.base_url}/getUpdates",
                params={"timeout": 0},
                timeout=self.timeout,
            )
            body = resp.json()
            updates = body.get("result") or []
            if updates:
                return int(updates[-1]["update_id"]) + 1
        except Exception:
            pass
        return 0

    def poll_for_pairing(
        self, expected_code: str, offset: int, poll_timeout: int = 3
    ) -> tuple[dict[str, Any] | None, int]:
        """Single poll step; returns (auth_info, next_offset) if matched in private chat."""
        try:
            resp = requests.get(
                f"{self.base_url}/getUpdates",
                params={"offset": offset, "timeout": poll_timeout},
                timeout=self.timeout + poll_timeout,
            )
            body = resp.json()
            if not body.get("ok"):
                return None, offset

            for upd in body.get("result") or []:
                offset = int(upd["update_id"]) + 1
                msg = upd.get("message") or {}
                chat = msg.get("chat") or {}
                text = (msg.get("text") or "").strip()

                if chat.get("type") == "private" and secrets.compare_digest(
                    text, expected_code
                ):
                    auth_info = {
                        "chat_id": int(chat["id"]),
                        "username": str(chat.get("username") or ""),
                        "first_name": str(chat.get("first_name") or ""),
                    }
                    self.send_message(
                        auth_info["chat_id"],
                        "✅ <b>ZanoWatcher Pairing Successful!</b>\n"
                        "This Telegram account is now locked as the sole authorized "
                        "receiver for alerts and remote commands.",
                    )
                    return auth_info, offset
        except Exception:
            pass
        return None, offset

    def send_message(self, chat_id: int, html_text: str) -> bool:
        if not self.bot_token:
            return False
        payload = {
            "chat_id": chat_id,
            "text": html_text[:4090],
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        for attempt in range(2):
            try:
                resp = requests.post(
                    f"{self.base_url}/sendMessage",
                    json=payload,
                    timeout=self.timeout,
                )
                body = resp.json()
                if body.get("ok"):
                    return True
                if resp.status_code == 429 and attempt == 0:
                    retry_after = min(
                        10, int((body.get("parameters") or {}).get("retry_after", 2))
                    )
                    time.sleep(retry_after)
                    continue
                return False
            except Exception:
                return False
        return False

    def poll_authorized_commands(
        self, authorized_chat_id: int, offset: int
    ) -> tuple[list[str], int]:
        commands: list[str] = []
        try:
            resp = requests.get(
                f"{self.base_url}/getUpdates",
                params={"offset": offset, "timeout": 0},
                timeout=self.timeout,
            )
            body = resp.json()
            if not body.get("ok"):
                return commands, offset

            for upd in body.get("result") or []:
                offset = int(upd["update_id"]) + 1
                msg = upd.get("message") or {}
                chat = msg.get("chat") or {}
                chat_id = chat.get("id")
                if chat_id != authorized_chat_id:
                    continue
                text = (msg.get("text") or "").strip().split()[0].lower() if msg.get("text") else ""
                if text in ("/status", "/balances", "/check", "/help", "/start"):
                    commands.append(text)
        except Exception:
            pass
        return commands, offset

    @staticmethod
    def escape(value: str) -> str:
        return html.escape(value, quote=False)
