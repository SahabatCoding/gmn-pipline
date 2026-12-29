"""Kirim langsung melalui HTTPS tanpa mengikuti pengalihan URL."""

import json
from http.client import HTTPSConnection


def send(settings, config, message):
    client = HTTPSConnection("api.telegram.org", timeout=config.timeout)
    try:
        payload = json.dumps({"chat_id": settings["TELEGRAM_CHAT_ID"], "text": message})
        client.request("POST", "/bot" + settings["TELEGRAM_BOT_TOKEN"] + "/sendMessage",
                       payload, {"Content-Type": "application/json"})
        response = client.getresponse()
        if response.status != 200 or not json.loads(response.read()).get("ok"):
            raise RuntimeError("Telegram menolak pengiriman")
    finally:
        client.close()
