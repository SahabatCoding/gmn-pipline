"""Kirim langsung melalui HTTPS tanpa mengikuti pengalihan URL."""

import json
from html import escape
from http.client import HTTPSConnection


def send(settings, config, message):
    client = HTTPSConnection("api.telegram.org", timeout=config.timeout)
    try:
        lines = escape(message).split("\n")
        lines[0] = f"<b>{lines[0]}</b>"
        for i, line in enumerate(lines):
            if line.startswith("ID eksekusi  "):
                lines[i] = f"ID eksekusi  <code>{line[13:]}</code>"
        payload = json.dumps({"chat_id": settings["TELEGRAM_CHAT_ID"],
                              "parse_mode": "HTML", "text": "\n".join(lines)})
        client.request("POST", "/bot" + settings["TELEGRAM_BOT_TOKEN"] + "/sendMessage",
                       payload, {"Content-Type": "application/json"})
        response = client.getresponse()
        if response.status != 200 or not json.loads(response.read()).get("ok"):
            raise RuntimeError("Telegram menolak pengiriman")
    finally:
        client.close()
