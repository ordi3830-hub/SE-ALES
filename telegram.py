"""Envío de mensajes a Telegram (fase 3). Sin claves de BingX: solo Telegram."""
import logging
import time

import requests

log = logging.getLogger("telegram")


class Telegram:
    def __init__(self, token: str, chat_id: str):
        self.token = (token or "").strip()
        self.chat_id = (chat_id or "").strip()
        self.enabled = bool(self.token and self.chat_id)
        if not self.enabled:
            log.warning("Telegram desactivado (faltan TELEGRAM_BOT_TOKEN o TELEGRAM_CHAT_ID)")

    def send(self, text: str) -> bool:
        if not self.enabled:
            log.info("[TG OFF] %s", text.replace("\n", " | ")[:300])
            return False
        url = f"https://api.telegram.org/bot{self.token}/sendMessage"
        for intento in (1, 2):
            try:
                r = requests.post(url, json={
                    "chat_id": self.chat_id, "text": text[:4000],
                    "parse_mode": "HTML", "disable_web_page_preview": True,
                }, timeout=15)
                if r.ok:
                    return True
                if r.status_code == 429 and intento == 1:
                    try:
                        espera = int(r.json()["parameters"]["retry_after"])
                    except Exception:
                        espera = 3
                    time.sleep(espera)
                    continue
                log.error("Telegram %s: %s", r.status_code, r.text[:200])
                return False
            except requests.RequestException as exc:
                log.error("Telegram error de red: %s", exc)
                return False
        return False