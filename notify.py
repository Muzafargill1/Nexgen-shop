"""Owner ko alert: email (SMTP) aur WhatsApp (CallMeBot, sirf apne number par). Dono optional."""
import smtplib
from email.message import EmailMessage

import requests

from common import env


def send_email(subject, body):
    user, pw = env("SMTP_USER"), env("SMTP_PASS")
    if not (user and pw):
        return False
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = subject, user, env("REPORT_EMAIL_TO", user)
    msg.set_content(body)
    with smtplib.SMTP_SSL(env("SMTP_HOST", "smtp.gmail.com"), int(env("SMTP_PORT", "465")), timeout=30) as s:
        s.login(user, pw)
        s.send_message(msg)
    return True


def send_whatsapp(text):
    phone, key = env("CALLMEBOT_PHONE"), env("CALLMEBOT_APIKEY")
    if not (phone and key):
        return False
    r = requests.get("https://api.callmebot.com/whatsapp.php",
                     params={"phone": phone, "text": text[:1200], "apikey": key}, timeout=30)
    return r.status_code == 200


def notify(subject, body):
    """Sab available channels par bhejo. Koi fail ho to baaki chalte rahein."""
    sent = []
    for name, fn, arg in (("email", send_email, (subject, body)), ("whatsapp", send_whatsapp, (subject + "\n" + body,))):
        try:
            if fn(*arg):
                sent.append(name)
        except Exception as e:
            print(f"notify {name} fail: {e}")
    return sent
