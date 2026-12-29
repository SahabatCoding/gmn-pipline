"""Kirim ke alamat PIC melalui SMTP dengan STARTTLS wajib."""

import smtplib
import ssl
from email.message import EmailMessage


def send(settings, config, message):
    mail = EmailMessage()
    mail["From"] = settings["SMTP_FROM"]
    mail["To"] = settings["SMTP_TO"]
    mail["Subject"] = "ETL trans_gadai - " + message.split(" | ", 1)[0]
    mail.set_content(message)
    with smtplib.SMTP(settings["SMTP_HOST"], config.port, timeout=config.timeout) as client:
        client.starttls(context=ssl.create_default_context())
        client.login(settings["SMTP_USER"], settings["SMTP_PASSWORD"])
        if client.send_message(mail):
            raise RuntimeError("SMTP menolak penerima")
