"""A ping when a ticket arrives from the public request page.

The channel is a Telegram bot, because that is the shortest setup that actually
reaches a phone: the admin creates a bot with @BotFather, pastes the token and
the chat id into a settings page on his own server, and that is the whole job.

Nothing about it is in the repository: both values live in `app_meta` next to
the rest of the site's settings, an empty token means "off", and every failure -
no network, a wrong token, Telegram down - is swallowed and logged. A request
page that cannot notify still has to take the ticket.
"""

import json
import threading
import urllib.parse
import urllib.request

TOKEN_KEY = "alert_telegram_token"
CHAT_KEY = "alert_telegram_chat"
ENABLED_KEY = "alert_enabled"

TIMEOUT = 6
API = "https://api.telegram.org/bot%s/sendMessage"


def empty():
    return {"token": "", "chat": "", "enabled": False}


def _read(conn):
    try:
        rows = conn.execute(
            "SELECT key, value FROM app_meta WHERE key IN (?, ?, ?)",
            (TOKEN_KEY, CHAT_KEY, ENABLED_KEY),
        ).fetchall()
    except Exception:
        return {}
    return {row["key"]: (row["value"] or "") for row in rows}


def get(conn):
    """The current settings, with the token never sent back to a page."""
    meta = _read(conn)
    token = meta.get(TOKEN_KEY, "").strip()
    return {
        "token": token,
        "chat": meta.get(CHAT_KEY, "").strip(),
        "enabled": meta.get(ENABLED_KEY, "").strip() == "1",
        "token_hint": ("••••" + token[-4:]) if len(token) >= 8 else ("••••" if token else ""),
    }


def configured(info):
    return bool(info["token"] and info["chat"])


def save(conn, token, chat, enabled):
    """Store the settings. An empty token keeps the stored one."""
    _write(conn, CHAT_KEY, (chat or "").strip()[:64])
    _write(conn, ENABLED_KEY, "1" if enabled else "0")
    if (token or "").strip():
        _write(conn, TOKEN_KEY, (token or "").strip()[:120])
    conn.commit()


def clear(conn):
    _write(conn, TOKEN_KEY, "")
    _write(conn, CHAT_KEY, "")
    _write(conn, ENABLED_KEY, "0")
    conn.commit()


def send(token, chat, text, timeout=TIMEOUT):
    """Post one message. Returns (ok, detail); never raises."""
    if not token or not chat:
        return False, "التنبيهات مش مظبوطة"
    payload = urllib.parse.urlencode(
        {"chat_id": chat, "text": text, "disable_web_page_preview": "true"}
    ).encode("utf-8")
    request = urllib.request.Request(API % token, data=payload, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read().decode("utf-8", "replace")
    except Exception as error:  # network down, wrong token, blocked, timeout
        return False, str(error)

    try:
        parsed = json.loads(body)
    except ValueError:
        return False, "رد غير مفهوم من تيليجرام"
    if not parsed.get("ok"):
        return False, str(parsed.get("description") or "تيليجرام رفض الرسالة")
    return True, "تم الإرسال"


def request_message(ticket):
    """The line that lands on his phone."""
    lines = [
        "🎫 تذكرة جديدة من صفحة الطلبات",
        f"{ticket.get('ref', '')} · {ticket.get('subject', '')}",
        f"من: {ticket.get('name', '')}" + (f" — {ticket['department']}" if ticket.get("department") else ""),
    ]
    if ticket.get("device"):
        lines.append(f"الجهاز: {ticket['device']}")
    if ticket.get("due"):
        lines.append(f"الاستحقاق: {ticket['due']}")
    return "\n".join(lines)


def notify_new_request(conn, ticket, logger=None):
    """Fire the alert in the background so the request page never waits.

    Returns True when an alert was actually started. Nothing is raised: an
    unconfigured or broken channel must not cost the ticket.
    """
    try:
        info = get(conn)
    except Exception:
        return False
    if not (info["enabled"] and configured(info)):
        return False

    text = request_message(ticket)
    token, chat = info["token"], info["chat"]

    def run():
        try:
            ok, detail = send(token, chat, text)
        except Exception as error:  # a bug here must not take the thread down loudly
            ok, detail = False, str(error)
        if logger is not None:
            if ok:
                logger.info("New-request alert sent to Telegram")
            else:
                logger.warning("New-request alert failed: %s", detail)

    try:
        threading.Thread(target=run, name="notify-request", daemon=True).start()
    except Exception:
        return False
    return True


def _write(conn, key, value):
    conn.execute(
        "CREATE TABLE IF NOT EXISTS app_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)"
    )
    conn.execute("INSERT OR REPLACE INTO app_meta (key, value) VALUES (?, ?)", (key, value))
