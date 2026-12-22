"""IT Helpdesk & Asset Manager.

A small self-hosted helpdesk: employees report problems as tickets, technicians
work them against an SLA, and every computer, printer and network device in the
company is tracked as an asset that can be assigned to a person.

Run locally:
    pip install -r requirements.txt
    python seed.py        # creates helpdesk.db with demo data
    python app.py         # http://127.0.0.1:5000
"""

import hmac
import json
import os
import re
import secrets
import tempfile
import time
from datetime import datetime, timedelta
from functools import wraps
from io import BytesIO

from flask import (
    Flask,
    abort,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

import avatars
import branding
import db
import notify
import employee_import
import export
import settings

# --------------------------------------------------------------------------- #
# Domain vocabulary.
# Keys are stored in the database, values are the Arabic labels shown in the UI.
# --------------------------------------------------------------------------- #
TICKET_STATUSES = {
    "new": "جديد",
    "in_progress": "قيد التنفيذ",
    "waiting": "بانتظار رد",
    "resolved": "تم الحل",
    "closed": "مغلق",
}
OPEN_STATUSES = ("new", "in_progress", "waiting")
CLOSED_STATUSES = ("resolved", "closed")

PRIORITIES = {"urgent": "عاجل", "high": "عالي", "medium": "متوسط", "low": "منخفض"}

# How long a ticket may stay open, per priority, before it breaches its SLA.
SLA_HOURS = {"urgent": 4, "high": 8, "medium": 24, "low": 72}

CATEGORIES = {
    "hardware": "هاردوير",
    "software": "برامج",
    "network": "شبكة وإنترنت",
    "account": "حسابات ودخول",
    "printer": "طابعات",
    "other": "أخرى",
}

ASSET_TYPES = {
    "laptop": "لابتوب",
    "desktop": "كمبيوتر مكتبي",
    "printer": "طابعة",
    "network": "جهاز شبكة",
    "monitor": "شاشة",
    "phone": "هاتف IP",
    "ups": "UPS",
    "other": "جهاز آخر",
}

# Chassis numbers from SMBIOS (Win32_SystemEnclosure.ChassisTypes). The asset
# agent sends the number and the server turns it into an asset type, so the
# guess can be corrected in one place.
LAPTOP_CHASSIS = {8, 9, 10, 14, 30, 31, 32}
DESKTOP_CHASSIS = {3, 4, 5, 6, 7, 13, 15, 16, 17, 23, 24}
# Types the agent may set. A printer or a switch someone entered by hand is
# never turned into a "desktop" by a report.
HARDWARE_TYPES = ("laptop", "desktop", "other")

# BIOS serials that are not serial numbers at all. They come from white-box
# machines and virtual machines, and keying on one of them would merge every
# such PC into a single asset, so they are treated as "no serial".
PLACEHOLDER_SERIALS = {
    "",
    "-",
    "0",
    "1",
    "none",
    "n/a",
    "na",
    "null",
    "unknown",
    "not specified",
    "not applicable",
    "invalid",
    "oem",
    "serial",
    "serial number",
    "no serial",
    "default string",
    "to be filled by o.e.m.",
    "to be filled by oem",
    "system serial number",
    "chassis serial number",
    "base board serial number",
    "0123456789",
    "1234567890",
    "00000000",
    "0000000000",
}

ASSET_STATUSES = {
    "in_use": "قيد الاستخدام",
    "in_stock": "في المخزن",
    "repair": "تحت الصيانة",
    "retired": "مستبعد",
}

# Whether the employee has taken the device and signed for it. A device that is
# assigned but not handed over still shows on the employee, with the state, so
# it is clear which receipts are still missing.
HANDOVER_STATES = {
    "received": "مستلم",
    "not_received": "لم يتم التسليم",
}


# What state the device came back in when the employee returned it. Recorded
# with the return, so the page can say a laptop came back with a cracked
# screen, and so the store knows what to do with it next.
RETURN_CONDITIONS = {
    "good": "سليم",
    "faulty": "به عيب",
    "broken": "تالف",
}


# Where a device goes back to when the person recording the return does not
# name a place: the store. It is only the default in the form; the field stays
# editable, because a branch may have its own store.
DEFAULT_RETURN_LOCATION = "المخزن الرئيسي"


# What a maintenance entry is. The four cover what an IT desk actually records
# on a device: a repair, a part swapped out, software or hardware installed, and
# a check-up that found nothing to fix.
MAINTENANCE_KINDS = {
    "repair": "إصلاح",
    "part": "استبدال قطعة",
    "install": "تركيب",
    "inspection": "فحص",
}


# Why a device moved. The four cover what an IT desk records: a transfer
# between branches, a trip to a repair shop, a device coming back, and anything
# else worth a line.
MOVEMENT_REASONS = {
    "transfer": "نقل بين الفروع",
    "repair": "إرسال للصيانة",
    "returned": "رجع للفرع",
    "other": "أخرى",
}


# What the activity log points at, and what it can say happened. The log answers
# "who changed what" for an admin; it is written inside the same transaction as
# the change, so a change can never land without its line.
ROLE_LABELS = {
    "admin": "مدير النظام",
    "technician": "فني دعم",
}

# The shortest password the app will store. Long enough to be worth hashing,
# short enough that nobody writes it on a sticky note.
MIN_PASSWORD_LENGTH = 8

ACTIVITY_TYPES = {
    "user": "مستخدم",
    "asset": "جهاز",
    "employee": "موظف",
    "ticket": "تذكرة",
    "handover": "عهدة",
    "return": "استلام عهدة",
    "maintenance": "صيانة",
    "movement": "حركة",
}

ACTIVITY_ACTIONS = {
    "created": "إضافة",
    "edited": "تعديل",
    "deleted": "حذف",
    "restored": "تراجع",
}

# Field names in the app's own words, for the "what changed" column. The log
# names the fields that changed, never their before and after values.
ACTIVITY_FIELD_LABELS = {
    "asset_tag": "الكود",
    "name": "الاسم",
    "type": "النوع",
    "serial": "السيريال",
    "employee_id": "الحائز",
    "location": "الموقع",
    "status": "الحالة",
    "purchase_date": "تاريخ الشراء",
    "notes": "ملاحظات",
    "delivered_at": "تاريخ التسليم",
    "handover_state": "حالة التسليم",
    "returned_at": "تاريخ الاستلام",
    "returned_by": "اللي رجّعها",
    "condition": "حالة الجهاز",
    "reversed_at": "ملغية",
    "full_name": "الاسم",
    "department": "القسم",
    "email": "الإيميل",
    "phone": "التليفون",
    "employee_number": "رقم الموظف",
    "job_title": "المسمى الوظيفي",
    "branch": "الفرع",
    "subject": "الموضوع",
    "description": "الوصف",
    "category": "التصنيف",
    "priority": "الأولوية",
    "technician_id": "الفني",
    "cost": "التكلفة",
    "part": "القطعة",
    "performed_by": "مين عمل الشغل",
    "performed_at": "التاريخ",
    "kind": "نوع الشغل",
    "ticket_id": "التذكرة",
    "reason": "السبب",
    "moved_at": "التاريخ",
    "from_label": "من",
    "to_label": "إلى",
    "to_branch": "الفرع",
    "to_employee_id": "الموظف",
    "note": "ملاحظة",
    "job_title": "المسمى الوظيفي",
    "username": "اسم المستخدم",
    "role": "الدور",
    "is_active": "الحساب شغال",
    "photo": "الصورة",
    "password_hash": "كلمة المرور",
}


# How many volumes and physical disks one report may carry. A PC with more than
# this is not a PC.
MAX_VOLUMES = 16
MAX_DISKS = 8

# The two themes the app ships. The value lives on the user's row so the choice
# follows the account and survives a logout, and a browser it never ran in.
THEMES = ("light", "dark")
DEFAULT_THEME = "light"


# --------------------------------------------------------------------------- #
# Small helpers
# --------------------------------------------------------------------------- #
def now():
    """Current time without microseconds (the format we store)."""
    return datetime.now().replace(microsecond=0)


def saved_theme_of(user):
    """The theme saved on the account, or None when it never chose one.

    A database created before the theme column existed is migrated at start-up,
    but a row read from somewhere else may still lack it, so a missing value is
    read as "no choice yet" rather than raising.
    """
    if user is None:
        return None
    try:
        value = user["theme"]
    except (IndexError, KeyError):
        return None
    value = (value or "").strip().lower()
    return value if value in THEMES else None


def theme_of(user):
    """The theme to render this page in: the saved choice, else light."""
    return saved_theme_of(user) or DEFAULT_THEME


def fmt_dt(value):
    """'2026-12-20 09:14:00' -> '2026-12-20 09:14' for display.

    The timestamp is wrapped in Unicode isolates so a right-to-left page does
    not reorder the date and time parts.
    """
    if not value:
        return "—"
    try:
        text = datetime.fromisoformat(str(value)).strftime("%Y-%m-%d\u00a0%H:%M")
    except ValueError:
        return str(value)
    return f"\u2066{text}\u2069"


def human_duration(value):
    """A bare Arabic duration ('3 ساعات') that templates compose with a prefix."""
    if not value:
        return ""
    try:
        then = datetime.fromisoformat(str(value))
    except ValueError:
        return ""
    seconds = abs((now() - then).total_seconds())
    if seconds < 60:
        return "أقل من دقيقة"
    if seconds < 3600:
        n = int(seconds // 60)
        if n == 1:
            return "دقيقة"
        if n == 2:
            return "دقيقتين"
        return f"{n} دقائق" if n <= 10 else f"{n} دقيقة"
    if seconds < 86400:
        n = int(seconds // 3600)
        if n == 1:
            return "ساعة"
        if n == 2:
            return "ساعتين"
        return f"{n} ساعات" if n <= 10 else f"{n} ساعة"
    n = int(seconds // 86400)
    if n == 1:
        return "يوم"
    if n == 2:
        return "يومين"
    return f"{n} أيام" if n <= 10 else f"{n} يوم"


def login_required(view):
    """Every page except the login screen requires a session."""

    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            return redirect(url_for("login", next=request.path))
        return view(*args, **kwargs)

    return wrapped


def admin_required(view):
    """Asset and employee management is restricted to the admin role."""

    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            return redirect(url_for("login", next=request.path))
        if g.user["role"] != "admin":
            abort(403)
        return view(*args, **kwargs)

    return wrapped


def clean_text(value):
    """Collapse whitespace: '  Ali   Khaled ' becomes 'Ali Khaled'."""
    return " ".join((value or "").split())


ARABIC_FOLDING = (("أ", "ا"), ("إ", "ا"), ("آ", "ا"), ("ٱ", "ا"), ("ى", "ي"), ("ة", "ه"))


def normalise_arabic(text):
    """Fold Arabic the way people type it: no diacritics, أ/إ/آ -> ا, ة -> ه."""
    text = (text or "").lower()
    for mark in ("\u064b", "\u064c", "\u064d", "\u064e", "\u064f", "\u0650",
                 "\u0651", "\u0652", "\u0670", "\u0640"):
        text = text.replace(mark, "")
    for source, target in ARABIC_FOLDING:
        text = text.replace(source, target)
    return " ".join(text.split())


def sql_normalise(column):
    """The same folding, done by SQLite, so a search runs inside the query."""
    expression = f"lower({column})"
    for source, target in ARABIC_FOLDING:
        expression = f"replace({expression}, '{source}', '{target}')"
    return expression


def log_activity(conn, action, record_type, record_id, label, fields=None, user_name=None):
    """Write one line in the activity log, inside the caller's transaction."""
    if action not in ACTIVITY_ACTIONS or record_type not in ACTIVITY_TYPES:
        return
    user = getattr(g, "user", None)
    if user_name is None:
        user_name = user["full_name"] if user else "النظام"
    names = [name for name in (fields or []) if name]
    conn.execute(
        """
        INSERT INTO activity_log
            (at, user_id, user_name, action, record_type, record_id, record_label, fields)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            now().isoformat(sep=" "),
            user["id"] if user else None,
            user_name,
            action,
            record_type,
            record_id,
            clean_text(label)[:160] or "—",
            ("، ".join(names))[:300] or None,
        ),
    )


def changed_fields(before, after):
    """The field names that really changed, in the app's own words."""
    names = []
    for key, value in after.items():
        if key not in before:
            continue
        old_value = before[key] if before[key] is not None else ""
        new_value = value if value is not None else ""
        if str(old_value) != str(new_value):
            names.append(ACTIVITY_FIELD_LABELS.get(key, key))
    return names


def search_everything(conn, query, per_group=5):
    """The quick search: devices, employees and tickets, grouped, in one pass.

    Each group is one indexed query over its own table with a LIMIT, so a
    keystroke never scans a whole table and never touches another one.
    """
    text = clean_text(query)
    if len(text) < 1:
        return []
    # A typed % or _ is a character, not a wildcard: drop them, and a query made
    # only of them is not a query at all.
    typed = normalise_arabic(text).replace("%", "").replace("_", "").strip()
    if not typed:
        return []
    needle = f"%{typed}%"

    groups = []

    devices = conn.execute(
        f"""
        SELECT id, asset_tag, name, type, serial, hostname, status FROM assets
        WHERE {sql_normalise('asset_tag')} LIKE ?
           OR {sql_normalise('name')} LIKE ?
           OR {sql_normalise("COALESCE(serial, '')")} LIKE ?
           OR {sql_normalise("COALESCE(hostname, '')")} LIKE ?
        ORDER BY asset_tag
        LIMIT ?
        """,
        (needle, needle, needle, needle, per_group),
    ).fetchall()
    if devices:
        groups.append(
            {
                "type": "asset",
                "label": ACTIVITY_TYPES["asset"],
                "items": [
                    {
                        "id": row["id"],
                        "title": f"{row['asset_tag']} · {row['name']}",
                        "subtitle": " · ".join(
                            part
                            for part in (
                                row["serial"] or "",
                                ASSET_TYPES.get(row["type"], ""),
                                ASSET_STATUSES.get(row["status"], ""),
                            )
                            if part
                        ),
                        "url": url_for("asset_detail", asset_id=row["id"]),
                    }
                    for row in devices
                ],
            }
        )

    employees = conn.execute(
        f"""
        SELECT id, full_name, department, branch, employee_number FROM employees
        WHERE {sql_normalise('full_name')} LIKE ?
           OR {sql_normalise('department')} LIKE ?
           OR {sql_normalise("COALESCE(email, '')")} LIKE ?
           OR {sql_normalise("COALESCE(employee_number, '')")} LIKE ?
        ORDER BY full_name
        LIMIT ?
        """,
        (needle, needle, needle, needle, per_group),
    ).fetchall()
    if employees:
        groups.append(
            {
                "type": "employee",
                "label": ACTIVITY_TYPES["employee"],
                "items": [
                    {
                        "id": row["id"],
                        "title": row["full_name"],
                        "subtitle": " · ".join(
                            part
                            for part in (row["department"], row["branch"], row["employee_number"])
                            if part
                        ),
                        "url": url_for("employee_detail", employee_id=row["id"]),
                    }
                    for row in employees
                ],
            }
        )

    tickets = conn.execute(
        f"""
        SELECT id, ref, subject, status, priority FROM tickets
        WHERE {sql_normalise('ref')} LIKE ?
           OR {sql_normalise('subject')} LIKE ?
           OR {sql_normalise("COALESCE(reported_name, '')")} LIKE ?
        ORDER BY id DESC
        LIMIT ?
        """,
        (needle, needle, needle, per_group),
    ).fetchall()
    if tickets:
        groups.append(
            {
                "type": "ticket",
                "label": ACTIVITY_TYPES["ticket"],
                "items": [
                    {
                        "id": row["id"],
                        "title": f"{row['ref']} · {row['subject']}",
                        "subtitle": " · ".join(
                            part
                            for part in (
                                TICKET_STATUSES.get(row["status"], ""),
                                PRIORITIES.get(row["priority"], ""),
                            )
                            if part
                        ),
                        "url": url_for("ticket_detail", ticket_id=row["id"]),
                    }
                    for row in tickets
                ],
            }
        )

    return groups


def subject_from(description, limit=70):
    """A short ticket subject taken from the first line the employee typed."""
    text = description.strip()
    if not text:
        return "طلب دعم فني"
    first = text.splitlines()[0].strip()
    if len(first) > limit:
        first = first[: limit - 1].rstrip() + "…"
    return first or "طلب دعم فني"


# Delivery dates arrive from a browser date field, and that field is not as
# predictable as it looks: the native control posts YYYY-MM-DD when a date is
# picked from the calendar, but typing into its segments on a non-English
# Windows produces a different, sometimes valid and wrong, date. The field is a
# text box instead, and every shape below is read, so what a person types is
# either understood or reported - never silently turned into another day.
DATE_FORMATS = (
    "%Y-%m-%d",
    "%d/%m/%Y",
    "%d-%m-%Y",
    "%d.%m.%Y",
    "%Y/%m/%d",
    "%d%m%Y",
    "%Y%m%d",
    "%m/%d/%Y",
    "%d/%m/%y",
    "%d-%m-%y",
)

# Arabic-Indic and Persian digits, so "٢٠/١٢/٢٠٢٦" is the same as "20/12/2026".
DIGIT_TRANSLATION = str.maketrans(
    "٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789"
)


def parse_delivery_date(value, label="تاريخ التسليم"):
    """A delivery date as YYYY-MM-DD, or (None, message when it cannot be read)."""
    text = (value or "").strip()
    if not text:
        return None, None
    text = text.translate(DIGIT_TRANSLATION).strip()
    # A date that carries a time ("2026-12-20 14:30", "2026-12-20T14:30").
    text = text.replace("T", " ").split(" ")[0].strip()
    for fmt in DATE_FORMATS:
        try:
            parsed = datetime.strptime(text, fmt).date()
        except ValueError:
            continue
        if not (1990 <= parsed.year <= 2099):
            return None, f"{label} مش منطقي: {text}"
        return parsed.isoformat(), None
    return None, f"{label} مش مفهوم. اكتبه كده: 2026-12-20 أو 20/12/2026"


def fmt_size(gb):
    """A size kept in GB shown in GB or TB: 476 GB, 953 GB, 1.5 TB."""
    if gb is None:
        return "—"
    try:
        value = float(gb)
    except (TypeError, ValueError):
        return "—"
    if value <= 0:
        return "—"
    if value >= 1000:
        text = f"{value / 1000:.2f}".rstrip("0").rstrip(".")
        return f"{text} TB"
    if value >= 10:
        return f"{value:.0f} GB"
    return f"{value:.1f} GB"


def fmt_money(value):
    """A cost in EGP: 1250 -> '1,250 ج.م', 1250.5 -> '1,250.50 ج.م', 0 -> '0 ج.م'."""
    if value is None or value == "":
        return "—"
    try:
        amount = float(value)
    except (TypeError, ValueError):
        return "—"
    if amount == int(amount):
        return f"{int(amount):,} ج.م"
    return f"{amount:,.2f} ج.م"


def parse_cost(value):
    """A cost as a number, or (None, message). Empty means 'not recorded'."""
    text = (value or "").strip().translate(DIGIT_TRANSLATION)
    text = text.replace(",", "").replace("٫", ".").strip()
    if not text:
        return None, None
    try:
        amount = float(text)
    except ValueError:
        return None, "التكلفة لازم تكون رقم، مثال: 250"
    if amount < 0:
        return None, "التكلفة مش ممكن تكون بالسالب"
    if amount > 10_000_000:
        return None, "التكلفة كبيرة بشكل مش منطقي"
    return round(amount, 2), None


def parse_maintenance_date(value):
    """A date for the maintenance log: empty means today."""
    text = (value or "").strip()
    if not text:
        return now().date().isoformat(), None
    parsed, error = parse_delivery_date(text)
    if error:
        return None, "التاريخ مش مفهوم. اكتبه كده: 2026-12-20 أو 20/12/2026"
    return parsed, None


def maintenance_values(conn, asset, form):
    """Read and check one maintenance entry. Returns (values, error)."""
    performed_at, error = parse_maintenance_date(form.get("performed_at"))
    if error:
        return None, error

    kind = (form.get("kind") or "repair").strip()
    if kind not in MAINTENANCE_KINDS:
        return None, "نوع الشغل مش معروف"

    description = clean_text(form.get("description"))[:400]
    if not description:
        return None, "اكتب عملت إيه في الجهاز"

    cost, cost_error = parse_cost(form.get("cost"))
    if cost_error:
        return None, cost_error

    performed_by = clean_text(form.get("performed_by"))[:120] or g.user["full_name"]

    # Only a ticket that is open and names this device may be attached.
    ticket_id = (form.get("ticket_id") or "").strip()
    allowed = {str(row["id"]) for row in open_tickets_for(conn, asset)}
    if ticket_id and ticket_id not in allowed:
        ticket_id = ""

    return (
        {
            "performed_at": performed_at,
            "kind": kind,
            "description": description,
            "part": clean_text(form.get("part"))[:120] or None,
            "cost": cost,
            "performed_by": performed_by,
            "ticket_id": int(ticket_id) if ticket_id else None,
        },
        None,
    )


def maintenance_summary(conn, asset_id):
    """The two numbers the device header shows, plus the count."""
    row = conn.execute(
        """
        SELECT COUNT(*) AS entries,
               SUM(CASE WHEN cost IS NULL THEN 0 ELSE cost END) AS total,
               MAX(performed_at) AS last_at
        FROM asset_maintenance WHERE asset_id = ?
        """,
        (asset_id,),
    ).fetchone()
    return {
        "entries": row["entries"] or 0,
        "total": row["total"] or 0,
        "last_at": row["last_at"],
    }


def open_tickets_for(conn, asset):
    """Open tickets that name this device in their free-text device field."""
    keys = {
        (asset["asset_tag"] or "").strip().lower(),
        (asset["hostname"] or "").strip().lower(),
        (asset["name"] or "").strip().lower(),
    }
    keys.discard("")
    placeholders = ",".join("?" for _ in OPEN_STATUSES)
    rows = conn.execute(
        f"""SELECT id, ref, subject, device_label FROM tickets
            WHERE status IN ({placeholders}) ORDER BY id DESC""",
        OPEN_STATUSES,
    ).fetchall()
    return [row for row in rows if (row["device_label"] or "").strip().lower() in keys]


def asset_state_label(asset):
    """Where the device is and who holds it, in one line: 'الفرع الأول · أحمد علي'."""
    parts = []
    if asset["location"]:
        parts.append(str(asset["location"]).strip())
    if asset["employee_id"]:
        name = asset["employee_name"] if "employee_name" in asset.keys() else None
        if not name:
            name = asset["employee_id"]
        parts.append(str(name).strip())
    parts = [part for part in parts if part]
    return " · ".join(parts) if parts else "—"


def movement_values(conn, asset, form):
    """Read and check one movement entry. Returns (values, error).

    The entry keeps a snapshot of both ends ("من" and "إلى") so the log still
    reads correctly years later, when the device has moved on again.
    """
    moved_at, error = parse_maintenance_date(form.get("moved_at"))
    if error:
        return None, error

    reason = (form.get("reason") or "transfer").strip()
    if reason not in MOVEMENT_REASONS:
        return None, "سبب الحركة مش معروف"

    current_label = asset_state_label(asset)
    from_label = clean_text(form.get("from_label"))[:160] or current_label

    # Where it goes: a branch (free text), a holder, or both. An empty holder
    # choice keeps whoever holds it now, and "none" takes the device off them.
    to_branch = clean_text(form.get("to_branch"))[:120]
    holder_choice = (form.get("to_employee_id") or "").strip()
    holder_id = asset["employee_id"]
    holder_name = asset["employee_name"] if "employee_name" in asset.keys() else None
    if holder_choice == "none":
        holder_id, holder_name = None, None
    elif holder_choice:
        if not holder_choice.isdigit():
            return None, "الموظف مش معروف"
        row = conn.execute(
            "SELECT id, full_name, branch FROM employees WHERE id = ?", (int(holder_choice),)
        ).fetchone()
        if row is None:
            return None, "الموظف مش معروف"
        holder_id, holder_name = row["id"], row["full_name"]
        # A move to a person without a branch named lands in that person's branch.
        if not to_branch and row["branch"]:
            to_branch = row["branch"]

    if not to_branch:
        to_branch = asset["location"] or ""

    parts = [part for part in (to_branch.strip(), (holder_name or "").strip()) if part]
    to_label = " · ".join(parts) if parts else "—"

    note = clean_text(form.get("note"))[:300] or None

    if to_label == from_label and holder_id == asset["employee_id"] and not note:
        return None, "مفيش تغيير في السطر ده: اختار فرع أو موظف تاني، أو اكتب ملاحظة"

    return (
        {
            "moved_at": moved_at,
            "reason": reason,
            "from_label": from_label,
            "to_label": to_label,
            "to_branch": to_branch or None,
            "to_employee_id": holder_id,
            "note": note,
        },
        None,
    )


def apply_movement(conn, asset_id, values):
    """Put the device where the entry says it went: its branch and its holder."""
    conn.execute(
        "UPDATE assets SET location = ?, employee_id = ?, updated_at = ? WHERE id = ?",
        (values["to_branch"], values["to_employee_id"], now().isoformat(sep=" "), asset_id),
    )


def return_values(conn, asset, form):
    """Read and check one return (استلام العهدة). Returns (values, error).

    The device comes back from the person holding it, so the entry keeps the
    name of whoever brought it, the place it landed and the condition it came
    back in. The holder is read from the device, not from the form: the return
    is the end of that handover, and the undo puts it back.
    """
    returned_at, error = parse_delivery_date(form.get("returned_at"), "تاريخ الاستلام")
    if error:
        return None, error
    if not returned_at:
        returned_at = now().date().isoformat()

    condition = (form.get("condition") or "good").strip()
    if condition not in RETURN_CONDITIONS:
        return None, "حالة الجهاز مش معروفة"

    location = clean_text(form.get("location"))[:120]
    if not location:
        return None, "اكتب المكان اللي الجهاز رجع له"

    # Who brought it back: someone on the employee list, or a name typed by
    # hand for a driver, a storekeeper or anyone else not in the list.
    choice = (form.get("returned_by_employee_id") or "").strip()
    typed = clean_text(form.get("returned_by"))[:120]
    employee_id, returned_by = None, typed
    if choice:
        if not choice.isdigit():
            return None, "الموظف مش معروف"
        row = conn.execute(
            "SELECT id, full_name FROM employees WHERE id = ?", (int(choice),)
        ).fetchone()
        if row is None:
            return None, "الموظف مش معروف"
        employee_id, returned_by = row["id"], row["full_name"]
    if not returned_by:
        return None, "اكتب مين رجّع الجهاز"

    return (
        {
            "returned_at": returned_at,
            "returned_by": returned_by,
            "returned_by_employee_id": employee_id,
            "location": location,
            "condition": condition,
            "note": clean_text(form.get("note"))[:300] or None,
        },
        None,
    )


def returns_for(conn, asset_id):
    """Every return recorded for a device, newest first."""
    return conn.execute(
        """
        SELECT r.*, u.full_name AS author_name, ru.full_name AS undone_by_full_name
        FROM asset_returns r
        LEFT JOIN users u  ON u.id = r.created_by
        LEFT JOIN users ru ON ru.id = r.undone_by
        WHERE r.asset_id = ?
        ORDER BY r.returned_at DESC, r.id DESC
        """,
        (asset_id,),
    ).fetchall()


def open_return(rows):
    """The newest return that has not been undone, or None."""
    for row in rows:
        if not row["undone_at"]:
            return row
    return None


def active_admin_count(conn):
    """How many admins can still sign in. The app must never lock itself out."""
    return conn.execute(
        "SELECT COUNT(*) AS n FROM users WHERE role = 'admin' AND is_active = 1"
    ).fetchone()["n"]


def latest_movement_id(conn, asset_id):
    """The newest entry in the movement log, or None. Editing that one moves the
    device; editing an older line only rewrites the log."""
    row = conn.execute(
        """SELECT id FROM asset_movements WHERE asset_id = ?
           ORDER BY moved_at DESC, id DESC LIMIT 1""",
        (asset_id,),
    ).fetchone()
    return row["id"] if row else None


def parse_volumes(raw):
    """The volumes a report carries, or None when it carries no list at all."""
    if not isinstance(raw, list):
        return None

    def text(item, key, limit):
        value = item.get(key)
        if value is None:
            return None
        cleaned = clean_text(str(value))[:limit]
        return cleaned or None

    def number(item, key, digits=1):
        value = item.get(key)
        if value in (None, ""):
            return None
        try:
            return round(float(value), digits)
        except (TypeError, ValueError):
            return None

    volumes = []
    for item in raw[:MAX_VOLUMES]:
        if not isinstance(item, dict):
            continue
        letter = (clean_text(str(item.get("letter") or ""))[:12]).upper()
        if not letter:
            continue
        index = number(item, "disk_index", 0)
        volumes.append(
            {
                "letter": letter,
                "label": text(item, "label", 80),
                "filesystem": text(item, "filesystem", 20),
                "size_gb": number(item, "size_gb"),
                "free_gb": number(item, "free_gb"),
                "disk_index": int(index) if index is not None else None,
                "disk_model": text(item, "disk_model", 120),
            }
        )
    return volumes


def parse_disks(raw):
    """The physical disks a report carries, or None when it carries none."""
    if not isinstance(raw, list):
        return None

    def number(item, key, digits=1):
        value = item.get(key)
        if value in (None, ""):
            return None
        try:
            return round(float(value), digits)
        except (TypeError, ValueError):
            return None

    disks = []
    for item in raw[:MAX_DISKS]:
        if not isinstance(item, dict):
            continue
        index = number(item, "index", 0)
        model = clean_text(str(item.get("model") or ""))[:120] or None
        interface = clean_text(str(item.get("interface") or ""))[:20] or None
        size = number(item, "size_gb")
        if index is None and not model:
            continue
        # SSD or HDD as the storage provider reports it. Anything else stays
        # unknown: a guess from the model name would be wrong often enough to
        # be worse than saying we do not know.
        media = clean_text(str(item.get("media_type") or "")).upper()
        disks.append(
            {
                "disk_index": int(index) if index is not None else None,
                "model": model,
                "interface": interface,
                "media_type": media if media in ("SSD", "HDD") else None,
                "size_gb": size,
            }
        )
    return disks


def group_disks(disks, volumes):
    """The volumes of a machine arranged under the physical disk they sit on.

    A 500 GB disk showing a 476 GB partition is confusing on its own, so each
    disk keeps its own capacity line and its partitions sit under it. A machine
    whose agent has not sent its disks yet still groups: the disk is rebuilt
    from what its volumes say, with the capacity left open until it reports.
    """
    groups = []
    by_index = {}

    def new_group(index, model, interface, size_gb, known, media_type=None):
        group = {
            "index": index,
            "model": model,
            "interface": interface,
            "media_type": media_type,
            "size_gb": size_gb,
            "known": known,
            "volumes": [],
            "partition_total": None,
            "free_total": None,
        }
        groups.append(group)
        if index is not None and index not in by_index:
            by_index[index] = group
        return group

    for disk in disks:
        new_group(
            disk.get("disk_index", disk.get("index")),
            disk["model"],
            disk["interface"],
            disk["size_gb"],
            True,
            disk.get("media_type"),
        )

    for volume in volumes:
        index = volume["disk_index"]
        group = by_index.get(index) if index is not None else None
        if group is None:
            group = new_group(index, volume["disk_model"], None, None, False)
        group["volumes"].append(volume)

    for group in groups:
        group["volumes"].sort(key=lambda volume: volume["letter"] or "")
        sizes = [volume["size_gb"] for volume in group["volumes"] if volume["size_gb"]]
        frees = [volume["free_gb"] for volume in group["volumes"] if volume["free_gb"] is not None]
        group["partition_total"] = round(sum(sizes), 1) if sizes else None
        group["free_total"] = round(sum(frees), 1) if frees else None

    # A disk with an index sorts by it; one we only know by name goes last.
    groups.sort(key=lambda group: (group["index"] is None, group["index"] or 0))

    known = [group for group in groups if group["known"]]
    totals = {
        "disks": len(groups),
        "known_disks": len(known),
        # The machine's real capacity: the sum of the physical disks it reports.
        "capacity": round(sum(group["size_gb"] or 0 for group in known), 1) if known else None,
        "partitions": round(sum(volume["size_gb"] or 0 for volume in volumes), 1)
        if volumes
        else None,
        "free": round(sum(volume["free_gb"] or 0 for volume in volumes), 1)
        if volumes
        else None,
    }
    return groups, totals


def asset_type_from_chassis(value):
    """Turn the SMBIOS chassis number into one of the asset types."""
    try:
        chassis = int(value)
    except (TypeError, ValueError):
        return "other"
    if chassis in LAPTOP_CHASSIS:
        return "laptop"
    if chassis in DESKTOP_CHASSIS:
        return "desktop"
    return "other"


def serial_key(value):
    """Serial numbers compare without case, spaces or punctuation."""
    return "".join(ch for ch in clean_text(value).lower() if ch.isalnum())


def usable_serial(value):
    """The serial number, or '' when the machine reports a placeholder."""
    serial = clean_text(value)
    if not serial or len(serial) < 3:
        return ""
    if serial.lower() in PLACEHOLDER_SERIALS:
        return ""
    return serial


def free_asset_tag(conn, preferred):
    """The machine name as the asset tag when it is free, else AST-####."""
    candidate = clean_text(preferred)[:40]
    if candidate:
        taken = conn.execute(
            "SELECT 1 FROM assets WHERE lower(asset_tag) = lower(?)", (candidate,)
        ).fetchone()
        if taken is None:
            return candidate
    numbers = []
    for row in conn.execute(
        "SELECT substr(asset_tag, 5) AS n FROM assets WHERE asset_tag LIKE 'AST-%'"
    ):
        if (row["n"] or "").isdigit():
            numbers.append(int(row["n"]))
    number = max(numbers) + 1 if numbers else 1
    while True:
        tag = f"AST-{number:04d}"
        if conn.execute("SELECT 1 FROM assets WHERE asset_tag = ?", (tag,)).fetchone() is None:
            return tag
        number += 1


def ticket_or_404(ticket_id):
    row = db.get_db().execute(
        """
        SELECT t.*, COALESCE(e.full_name, t.reported_name) AS requester_name,
               e.department, e.email AS requester_email,
               u.full_name AS technician_name, u.photo AS technician_photo
        FROM tickets t
        LEFT JOIN employees e ON e.id = t.requester_id
        LEFT JOIN users u     ON u.id = t.technician_id
        WHERE t.id = ?
        """,
        (ticket_id,),
    ).fetchone()
    if row is None:
        abort(404)
    return row


def asset_filters(args):
    """The device list's filters, as (SQL conditions, parameters, echo).

    The list page, the Excel export and the printable report all read the same
    filters through here, so an export always matches the list it was started
    from - including the case where no filter is set and everything is exported.
    """
    conditions, params = [], []
    q = (args.get("q") or "").strip()
    type_ = args.get("type") or ""
    status = args.get("status") or ""
    assigned = args.get("assigned") or ""

    if q:
        conditions.append(
            "(a.asset_tag LIKE ? OR a.name LIKE ? OR a.serial LIKE ? OR e.full_name LIKE ?"
            " OR a.hostname LIKE ?)"
        )
        like = f"%{q}%"
        params += [like, like, like, like, like]
    if type_ in ASSET_TYPES:
        conditions.append("a.type = ?")
        params.append(type_)
    if status in ASSET_STATUSES:
        conditions.append("a.status = ?")
        params.append(status)
    if assigned == "yes":
        conditions.append("a.employee_id IS NOT NULL")
    elif assigned == "no":
        conditions.append("a.employee_id IS NULL")

    where = ("WHERE " + " AND ".join(conditions)) if conditions else ""
    echo = {"q": q, "type": type_, "status": status, "assigned": assigned}
    return where, params, echo


def filter_summary(echo):
    """The active filters in words, for the header of the printed report."""
    parts = []
    if echo["q"]:
        # The term is usually Latin inside an Arabic sentence, so it is wrapped
        # in a left-to-right isolate: without it the dash and the brackets jump
        # to the wrong end of the word on the printed sheet.
        parts.append(f"بحث: \u2066{echo['q']}\u2069")
    if echo["type"] in ASSET_TYPES:
        parts.append(f"النوع: {ASSET_TYPES[echo['type']]}")
    if echo["status"] in ASSET_STATUSES:
        parts.append(f"الحالة: {ASSET_STATUSES[echo['status']]}")
    if echo["assigned"] == "yes":
        parts.append("مسند لموظف")
    elif echo["assigned"] == "no":
        parts.append("غير مسند")
    return " · ".join(parts) if parts else "كل الأجهزة (بدون فلتر)"


def asset_export_rows(conn, echo):
    """Every device the filters match, with its employee, plus its volumes.

    No LIMIT: the list page shows the first 300 rows to stay quick, but a report
    of the register is only useful if it carries the whole register.
    """
    where, params, _ = asset_filters(echo)
    devices = conn.execute(
        f"""
        SELECT a.*, e.full_name AS employee_name, e.department AS department
        FROM assets a
        LEFT JOIN employees e ON e.id = a.employee_id
        {where}
        ORDER BY a.asset_tag
        """,
        params,
    ).fetchall()

    volumes = conn.execute(
        f"""
        SELECT v.*, a.asset_tag AS asset_tag, a.name AS asset_name
        FROM asset_volumes v
        JOIN assets a ON a.id = v.asset_id
        LEFT JOIN employees e ON e.id = a.employee_id
        {where}
        ORDER BY a.asset_tag, v.letter
        """,
        params,
    ).fetchall()

    disks = conn.execute(
        f"""
        SELECT d.*, a.asset_tag AS asset_tag, a.name AS asset_name
        FROM asset_disks d
        JOIN assets a ON a.id = d.asset_id
        LEFT JOIN employees e ON e.id = a.employee_id
        {where}
        ORDER BY a.asset_tag, d.disk_index
        """,
        params,
    ).fetchall()
    return devices, disks, volumes


def disks_and_volumes_by_asset(disks, volumes):
    """The disk and volume rows of a report, bucketed by the device they belong to."""
    disks_by_asset, volumes_by_asset = {}, {}
    for disk in disks:
        disks_by_asset.setdefault(disk["asset_id"], []).append(dict(disk))
    for volume in volumes:
        volumes_by_asset.setdefault(volume["asset_id"], []).append(dict(volume))
    return disks_by_asset, volumes_by_asset


def device_disk_totals(disks, volumes):
    """{asset_id: totals} - the whole machine's capacity, its partitions and free."""
    disks_by_asset, volumes_by_asset = disks_and_volumes_by_asset(disks, volumes)
    totals = {}
    for asset_id in set(disks_by_asset) | set(volumes_by_asset):
        _, summary = group_disks(
            disks_by_asset.get(asset_id, []), volumes_by_asset.get(asset_id, [])
        )
        totals[asset_id] = summary
    return totals


def device_capacity(summary, asset):
    """A machine's whole capacity in GB, and where the figure came from.

    The report prints this under "إجمالي الهاردات", so it has to be the machine
    and not one partition: the sum of its physical disks when the agent reported
    them, else what its volumes add up to, else the C: figure an older agent
    sent, marked as such so nobody reads it as the full capacity.
    """
    if summary:
        capacity = summary.get("capacity")
        if capacity:
            return capacity, "disks"
        partitions = summary.get("partitions")
        if partitions:
            return partitions, "partitions"
    try:
        value = float(asset["disk_gb"])
    except (KeyError, IndexError, TypeError, ValueError):
        value = None
    if value:
        return value, "system_drive"
    return None, None


def storage_rows(devices, disks, volumes):
    """Every disk and its partitions as one flat list, device by device.

    A disk row carries the disk's own capacity; the partition rows under it
    carry their sizes, so the printed sheet adds up: the partitions of a disk
    are inside its capacity, and the disks add up to the machine.
    """
    disks_by_asset, volumes_by_asset = disks_and_volumes_by_asset(disks, volumes)

    rows = []
    for device in devices:
        groups, _ = group_disks(
            disks_by_asset.get(device["id"], []), volumes_by_asset.get(device["id"], [])
        )
        for group in groups:
            rows.append(
                {
                    "asset_tag": device["asset_tag"],
                    "asset_name": device["name"],
                    "kind": "disk",
                    "index": group["index"],
                    "model": group["model"],
                    "interface": group["interface"],
                    "media_type": group["media_type"],
                    "capacity": group["size_gb"],
                    "known": group["known"],
                    "letter": None,
                    "label": None,
                    "filesystem": None,
                    "size": None,
                    "free": None,
                    "used": None,
                }
            )
            for volume in group["volumes"]:
                size = volume["size_gb"]
                free = volume["free_gb"]
                used = None
                if size and free is not None:
                    used = round(max(0.0, min(1.0, (size - free) / size)) * 100, 1)
                rows.append(
                    {
                        "asset_tag": device["asset_tag"],
                        "asset_name": device["name"],
                        "kind": "partition",
                        "index": group["index"],
                        "model": None,
                        "interface": None,
                        "media_type": None,
                        "capacity": None,
                        "known": group["known"],
                        "letter": volume["letter"],
                        "label": volume["label"],
                        "filesystem": volume["filesystem"],
                        "size": size,
                        "free": free,
                        "used": used,
                    }
                )
    return rows


def export_device(row):
    """One device as a plain dict with its Arabic labels resolved."""
    device = dict(row)
    device["type_label"] = ASSET_TYPES.get(device.get("type"), device.get("type") or "")
    device["status_label"] = ASSET_STATUSES.get(device.get("status"), device.get("status") or "")
    device["handover_label"] = HANDOVER_STATES.get(
        device.get("handover_state"), HANDOVER_STATES["not_received"]
    )
    return device


DISK_MEDIA = {"ssd": "SSD", "hdd": "HDD", "unknown": "غير معروف"}


def fleet_filters(args):
    """The filters of the disks page: device type, employee, and SSD/HDD."""
    conditions, params = [], []
    type_ = args.get("type") or ""
    employee = (args.get("employee") or "").strip()
    media = args.get("media") or ""

    if type_ in ASSET_TYPES:
        conditions.append("a.type = ?")
        params.append(type_)
    if employee.isdigit():
        conditions.append("a.employee_id = ?")
        params.append(int(employee))
    if media == "ssd":
        conditions.append("d.media_type = 'SSD'")
    elif media == "hdd":
        conditions.append("d.media_type = 'HDD'")
    elif media == "unknown":
        conditions.append("(d.media_type IS NULL OR d.media_type NOT IN ('SSD', 'HDD'))")

    where = ("WHERE " + " AND ".join(conditions)) if conditions else ""
    echo = {"type": type_, "employee": employee, "media": media}
    return where, params, echo


def fleet_filter_summary(echo):
    """The active filters of the disks page in words."""
    parts = []
    if echo["type"] in ASSET_TYPES:
        parts.append(f"النوع: {ASSET_TYPES[echo['type']]}")
    if echo["employee"].isdigit():
        parts.append("موظف محدد")
    if echo["media"] in DISK_MEDIA:
        parts.append(f"الوسيط: {DISK_MEDIA[echo['media']]}")
    return " · ".join(parts) if parts else "كل الهاردات (بدون فلتر)"


def fleet_rows(conn, echo):
    """Every physical disk in the fleet, with its device, its holder and its partitions.

    One row per disk, not per partition: this is the page that answers "how many
    disks do we have, how many are SSD, and how much room is left".
    """
    where, params, _ = fleet_filters(echo)
    rows = conn.execute(
        f"""
        SELECT d.id, d.asset_id, d.disk_index, d.model, d.interface, d.media_type,
               d.size_gb, a.asset_tag, a.name AS asset_name, a.type AS asset_type,
               a.status AS asset_status,
               e.id AS employee_id, e.full_name AS employee_name, e.department,
               (SELECT COUNT(*) FROM asset_volumes v
                 WHERE v.asset_id = d.asset_id AND v.disk_index IS d.disk_index) AS partition_count,
               (SELECT GROUP_CONCAT(v.letter, ', ') FROM asset_volumes v
                 WHERE v.asset_id = d.asset_id AND v.disk_index IS d.disk_index) AS letters,
               (SELECT SUM(v.free_gb) FROM asset_volumes v
                 WHERE v.asset_id = d.asset_id AND v.disk_index IS d.disk_index) AS free_gb,
               (SELECT SUM(v.size_gb) FROM asset_volumes v
                 WHERE v.asset_id = d.asset_id AND v.disk_index IS d.disk_index) AS partition_gb
        FROM asset_disks d
        JOIN assets a ON a.id = d.asset_id
        LEFT JOIN employees e ON e.id = a.employee_id
        {where}
        ORDER BY a.asset_tag, d.disk_index
        """,
        params,
    ).fetchall()

    disks = [dict(row) for row in rows]
    for disk in disks:
        disk["media_label"] = DISK_MEDIA.get(
            (disk["media_type"] or "").lower(), DISK_MEDIA["unknown"]
        )
    totals = {
        "disks": len(disks),
        "ssd": sum(1 for disk in disks if disk["media_type"] == "SSD"),
        "hdd": sum(1 for disk in disks if disk["media_type"] == "HDD"),
        "unknown": sum(1 for disk in disks if disk["media_type"] not in ("SSD", "HDD")),
        "capacity": round(sum(disk["size_gb"] or 0 for disk in disks), 1) or None,
        "free": round(sum(disk["free_gb"] or 0 for disk in disks), 1)
        if any(disk["free_gb"] is not None for disk in disks)
        else None,
        "partitions": sum(disk["partition_count"] or 0 for disk in disks),
        "devices": len({disk["asset_id"] for disk in disks}),
    }
    return disks, totals


def devices_without_disks(conn):
    """How many devices have not sent a disk report yet."""
    row = conn.execute(
        """
        SELECT COUNT(*) AS n FROM assets a
         WHERE NOT EXISTS (SELECT 1 FROM asset_disks d WHERE d.asset_id = a.id)
        """
    ).fetchone()
    return row["n"] if row else 0


# --------------------------------------------------------------------------- #
# Application factory
# --------------------------------------------------------------------------- #
def create_app():
    app = Flask(__name__)
    # Host, port, database and secret key live in config.ini / environment variables.
    cfg = settings.load()
    app.config.from_mapping(SECRET_KEY=cfg.secret_key, DATABASE=cfg.database)
    db.init_app(app)
    # A database created by an earlier version gets the new columns on start-up,
    # so `git pull && docker compose up -d --build` needs no manual migration
    # step. The change is additive: no row is rewritten or dropped.
    added = db.migrate(cfg.database)
    if added:
        # Printed, not logged, so it shows up in `docker compose logs`.
        print(f"Database migrated (added): {', '.join(added)}", flush=True)

    # The asset agent's shared token exists from the first start, so
    # `manage_agent_token.py --show` always has something to print. It is never
    # printed here: the container log is not the place for a secret.
    db.ensure_agent_token(cfg.database)

    # Make the current user and the label dictionaries available to templates.
    @app.before_request
    def load_user():
        user_id = session.get("user_id")
        g.user = None
        if user_id is not None:
            g.user = db.get_db().execute(
                "SELECT * FROM users WHERE id = ?", (user_id,)
            ).fetchone()
            if g.user is None or not g.user["is_active"]:
                # A deactivated account keeps its history but loses its session.
                session.clear()
                g.user = None

    @app.context_processor
    def inject_globals():
        return {
            "TICKET_STATUSES": TICKET_STATUSES,
            "PRIORITIES": PRIORITIES,
            "CATEGORIES": CATEGORIES,
            "ASSET_TYPES": ASSET_TYPES,
            "ASSET_STATUSES": ASSET_STATUSES,
            "HANDOVER_STATES": HANDOVER_STATES,
            "MAINTENANCE_KINDS": MAINTENANCE_KINDS,
            "MOVEMENT_REASONS": MOVEMENT_REASONS,
            "RETURN_CONDITIONS": RETURN_CONDITIONS,
            "DEFAULT_RETURN_LOCATION": DEFAULT_RETURN_LOCATION,
            "ACTIVITY_TYPES": ACTIVITY_TYPES,
            "ACTIVITY_ACTIONS": ACTIVITY_ACTIONS,
            "ROLE_LABELS": ROLE_LABELS,
            "TODAY_ISO": now().date().isoformat(),
            "OPEN_STATUSES": OPEN_STATUSES,
            # Read once per request, so a page always renders in the theme the
            # account last saved.
            "THEME": theme_of(g.user),
            "THEME_SAVED": saved_theme_of(g.user) is not None,
        }

    app.jinja_env.filters["dt"] = fmt_dt
    app.jinja_env.filters["dur"] = human_duration
    app.jinja_env.filters["size"] = fmt_size
    app.jinja_env.filters["money"] = fmt_money

    # ---------------------------------------------------------------- auth
    @app.route("/login", methods=("GET", "POST"))
    def login():
        if g.user is not None:
            return redirect(url_for("dashboard"))
        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")
            row = db.get_db().execute(
                "SELECT * FROM users WHERE username = ?", (username,)
            ).fetchone()
            if row is None or not check_password_hash(row["password_hash"], password):
                flash("اسم المستخدم أو كلمة المرور غير صحيحة", "danger")
            elif not row["is_active"]:
                flash("الحساب ده موقوف. كلم مدير النظام.", "danger")
            else:
                session.clear()
                session["user_id"] = row["id"]
                return redirect(request.args.get("next") or url_for("dashboard"))
        return render_template("login.html")

    @app.route("/logout", methods=("POST",))
    def logout():
        session.clear()
        return redirect(url_for("login"))

    @app.route("/theme", methods=("POST",))
    @login_required
    def set_theme():
        """Save the account's theme choice.

        It is a column on the user row, not the session, so the choice follows
        the account: it survives a logout, a cleared cookie and a different
        browser. The page reloads nothing; the toggle already repainted, and a
        failed save is retried by the browser's localStorage copy on the next
        paint.
        """
        payload = request.get_json(silent=True) or {}
        value = (payload.get("theme") or request.form.get("theme") or "")
        value = value.strip().lower()
        if value not in THEMES:
            return jsonify(ok=False, error="bad_theme"), 400
        conn = db.get_db()
        if saved_theme_of(g.user) != value:
            conn.execute("UPDATE users SET theme = ? WHERE id = ?", (value, g.user["id"]))
            conn.commit()
        return jsonify(ok=True, theme=value)

    # ---------------------------------------------- employee self-service
    # The public request page is open to everyone on the office network, so it
    # keeps a small per-address limit in memory. That is not a security
    # control: it only stops a stuck script or an over-eager user from
    # flooding the queue. Everything here works with the internet down - the
    # browser and the app are both on the LAN.
    request_hits = {}

    def over_request_limit(ip):
        window = app.config.get("PUBLIC_REQUEST_WINDOW_SECONDS", 3600)
        limit = app.config.get("PUBLIC_REQUEST_LIMIT", 5)
        cutoff = time.time() - window
        recent = [seen for seen in request_hits.get(ip, []) if seen > cutoff]
        request_hits[ip] = recent
        return len(recent) >= limit

    def remember_request(ip):
        request_hits.setdefault(ip, []).append(time.time())

    @app.route("/request", methods=("GET", "POST"))
    def public_request():
        """Open a ticket without an account: the desktop-shortcut page."""
        # A signed-in technician has the full form; this one is for employees.
        if g.user is not None:
            return redirect(url_for("ticket_new"))

        if request.method == "GET":
            return render_template("request.html", form={}, errors=[])

        form = request.form
        full_name = clean_text(form.get("full_name"))
        department = clean_text(form.get("department"))
        description = (form.get("description") or "").strip()
        phone = clean_text(form.get("phone"))
        device = clean_text(form.get("device"))
        category = form.get("category", "other")
        if category not in CATEGORIES:
            category = "other"

        # Honeypot: the field is off-screen, so only a script fills it in.
        # Answer exactly like a success and store nothing.
        if (form.get("website") or "").strip():
            app.logger.info("Public request ignored: honeypot field was filled")
            return render_template("request_done.html", ref=None, limited=False)

        ip = request.remote_addr or "unknown"
        if over_request_limit(ip):
            app.logger.warning("Public request refused: too many requests from %s", ip)
            return render_template("request_done.html", ref=None, limited=True), 429

        errors = []
        if not full_name:
            errors.append("الاسم بالكامل مطلوب")
        if not department:
            errors.append("القسم مطلوب")
        if not description:
            errors.append("اكتب وصف المشكلة")
        if errors:
            return render_template("request.html", form=form, errors=errors)

        conn = db.get_db()
        # Match the employee by full name so the ticket links to their record
        # and their assets. Two people with the same name are left unlinked
        # rather than guessed at; the typed name still shows on the ticket.
        matches = conn.execute(
            "SELECT id FROM employees WHERE lower(trim(full_name)) = lower(?)",
            (full_name,),
        ).fetchall()
        requester_id = matches[0]["id"] if len(matches) == 1 else None

        stamp = now()
        priority = "medium"
        sla_due = stamp + timedelta(hours=SLA_HOURS[priority])
        cur = conn.execute(
            """
            INSERT INTO tickets (ref, subject, description, category, priority, status,
                                 requester_id, technician_id, created_at, updated_at,
                                 sla_due_at, reported_name, reported_department,
                                 contact_phone, device_label, source)
            VALUES (?, ?, ?, ?, ?, 'new', ?, NULL, ?, ?, ?, ?, ?, ?, ?, 'portal')
            """,
            (
                "pending",
                subject_from(description),
                description,
                category,
                priority,
                requester_id,
                stamp.isoformat(sep=" "),
                stamp.isoformat(sep=" "),
                sla_due.isoformat(sep=" "),
                full_name,
                department,
                phone,
                device,
            ),
        )
        # The reference is derived from the row id, e.g. HD-1041.
        ref = f"HD-{1000 + cur.lastrowid}"
        conn.execute("UPDATE tickets SET ref = ? WHERE id = ?", (ref, cur.lastrowid))
        log_activity(
            conn, "created", "ticket", cur.lastrowid,
            f"{ref} · {subject_from(description)}", user_name="الطلب العام",
        )
        conn.commit()
        remember_request(ip)
        app.logger.info("Public request %s created from %s", ref, ip)
        # Tell whoever is on duty. Best effort: an unconfigured or broken
        # channel must never cost the employee their ticket.
        notify.notify_new_request(
            conn,
            {
                "ref": ref,
                "subject": subject_from(description),
                "name": full_name,
                "department": department,
                "device": device,
                "due": sla_due.strftime("%Y-%m-%d %H:%M"),
            },
            logger=app.logger,
        )
        return render_template("request_done.html", ref=ref, limited=False)

    # --------------------------------------------------- asset agent (no login)
    # Every Windows PC runs one .bat (deploy/agent) that posts its hardware
    # details here. It carries a shared token instead of a session, so the same
    # endpoint works from a GPO start-up script with nobody logged in. The token
    # is created on first start and printed by manage_agent_token.py --show.
    @app.route("/api/asset/report", methods=("POST",))
    def api_asset_report():
        conn = db.get_db()
        expected = db.agent_token(conn)
        supplied = (request.headers.get("X-Asset-Token") or "").strip()
        if not supplied:
            authorization = (request.headers.get("Authorization") or "").strip()
            if authorization.lower().startswith("bearer "):
                supplied = authorization[7:].strip()
        if not expected or not supplied or not hmac.compare_digest(supplied, expected):
            app.logger.warning(
                "Asset report refused: bad or missing token from %s", request.remote_addr
            )
            return (
                jsonify(
                    ok=False,
                    error="bad_token",
                    message="التوكن غير صحيح أو غير موجود. راجع سطر ASSET_TOKEN في الملف.",
                ),
                401,
            )

        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return (
                jsonify(ok=False, error="bad_json", message="الطلب لازم يكون JSON صحيح"),
                400,
            )

        def text_field(name, limit=160):
            value = payload.get(name)
            if value is None:
                return None
            text = clean_text(str(value))
            return text[:limit] if text else None

        def number_field(name, digits=1):
            value = payload.get(name)
            if value is None or value == "":
                return None
            try:
                return round(float(value), digits)
            except (TypeError, ValueError):
                return None

        hostname = text_field("hostname", 80)
        if not hostname:
            return (
                jsonify(
                    ok=False,
                    error="hostname_required",
                    message="اسم الجهاز (hostname) مطلوب",
                ),
                400,
            )

        chassis = number_field("chassis_type", 0)
        hardware = {
            "hostname": hostname,
            "manufacturer": text_field("manufacturer", 120),
            "model": text_field("model", 120),
            "chassis_type": int(chassis) if chassis is not None else None,
            "cpu": text_field("cpu", 160),
            "ram_gb": number_field("ram_gb"),
            "disk_gb": number_field("disk_gb"),
            "os_name": text_field("os_name", 160),
            "ip_address": text_field("ip_address", 60),
            "mac_address": text_field("mac_address", 40),
            "current_user": text_field("current_user", 120),
        }
        serial = usable_serial(payload.get("serial"))
        asset_type = asset_type_from_chassis(hardware["chassis_type"])
        stamp = now().isoformat(sep=" ")

        # Find the row this PC already has: by serial first (case-insensitive),
        # then by the hostname, then by a hand-entered tag or name that is the
        # machine name. The last one is what stops a PC someone typed in by hand
        # from being created a second time.
        existing = None
        if serial:
            existing = conn.execute(
                "SELECT * FROM assets WHERE lower(trim(serial)) = lower(?) ORDER BY id LIMIT 1",
                (serial,),
            ).fetchone()
        if existing is None:
            existing = conn.execute(
                "SELECT * FROM assets WHERE lower(trim(hostname)) = lower(?) ORDER BY id LIMIT 1",
                (hostname,),
            ).fetchone()
        if existing is None and serial:
            # A serial someone typed as "SN 4821 XZ" is the same machine as
            # "sn-4821-xz"; compare without spaces and punctuation.
            wanted = serial_key(serial)
            if wanted:
                for row in conn.execute(
                    "SELECT * FROM assets WHERE serial IS NOT NULL AND trim(serial) <> ''"
                ):
                    if serial_key(row["serial"]) == wanted:
                        existing = row
                        break
        if existing is None:
            existing = conn.execute(
                """
                SELECT * FROM assets
                 WHERE lower(trim(asset_tag)) = lower(?)
                    OR lower(trim(name)) = lower(?)
                 ORDER BY id LIMIT 1
                """,
                (hostname, hostname),
            ).fetchone()

        if existing is None:
            asset_tag = free_asset_tag(conn, hostname)
            cur = conn.execute(
                """
                INSERT INTO assets (asset_tag, name, type, serial, employee_id, location,
                                    status, purchase_date, notes, created_at, updated_at,
                                    hostname, manufacturer, model, chassis_type, cpu, ram_gb,
                                    disk_gb, os_name, ip_address, mac_address, current_user,
                                    last_report_at)
                VALUES (?, ?, ?, ?, NULL, NULL, 'in_use', NULL, NULL, ?, ?,
                        ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    asset_tag,
                    hostname,
                    asset_type,
                    serial or None,
                    stamp,
                    stamp,
                    hardware["hostname"],
                    hardware["manufacturer"],
                    hardware["model"],
                    hardware["chassis_type"],
                    hardware["cpu"],
                    hardware["ram_gb"],
                    hardware["disk_gb"],
                    hardware["os_name"],
                    hardware["ip_address"],
                    hardware["mac_address"],
                    hardware["current_user"],
                    stamp,
                ),
            )
            asset_id = cur.lastrowid
            action = "created"
            app.logger.info(
                "Asset %s created by a report from %s (%s)", asset_tag, hostname, request.remote_addr
            )
        else:
            asset_id = existing["id"]
            asset_tag = existing["asset_tag"]
            # What a person set stays: the employee, the location, the status,
            # the notes, the tag, the name, and a serial or type typed by hand.
            kept_serial = clean_text(existing["serial"]) or serial or None
            kept_type = asset_type if existing["type"] in HARDWARE_TYPES else existing["type"]
            conn.execute(
                """
                UPDATE assets
                   SET serial = ?, type = ?, hostname = ?, manufacturer = ?, model = ?,
                       chassis_type = ?, cpu = ?, ram_gb = ?, disk_gb = ?, os_name = ?,
                       ip_address = ?, mac_address = ?, current_user = ?,
                       last_report_at = ?, updated_at = ?
                 WHERE id = ?
                """,
                (
                    kept_serial,
                    kept_type,
                    hardware["hostname"],
                    hardware["manufacturer"],
                    hardware["model"],
                    hardware["chassis_type"],
                    hardware["cpu"],
                    hardware["ram_gb"],
                    hardware["disk_gb"],
                    hardware["os_name"],
                    hardware["ip_address"],
                    hardware["mac_address"],
                    hardware["current_user"],
                    stamp,
                    stamp,
                    asset_id,
                ),
            )
            action = "updated"
            app.logger.info(
                "Asset %s refreshed by a report from %s (%s)",
                asset_tag,
                hostname,
                request.remote_addr,
            )

        # The disks and their volumes replace the previous rows as a set: a disk
        # that was removed from the machine must not linger on the page. A client
        # that does not send the key (an older .bat) leaves what is stored alone.
        disks = parse_disks(payload.get("disks"))
        if disks is not None:
            conn.execute("DELETE FROM asset_disks WHERE asset_id = ?", (asset_id,))
            for disk in disks:
                conn.execute(
                    """
                    INSERT INTO asset_disks (asset_id, disk_index, model, interface,
                                             media_type, size_gb, reported_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        asset_id,
                        disk["disk_index"],
                        disk["model"],
                        disk["interface"],
                        disk["media_type"],
                        disk["size_gb"],
                        stamp,
                    ),
                )

        volumes = parse_volumes(payload.get("volumes"))
        if volumes is not None:
            conn.execute("DELETE FROM asset_volumes WHERE asset_id = ?", (asset_id,))
            for volume in volumes:
                conn.execute(
                    """
                    INSERT INTO asset_volumes (asset_id, letter, label, filesystem, size_gb,
                                               free_gb, disk_index, disk_model, reported_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        asset_id,
                        volume["letter"],
                        volume["label"],
                        volume["filesystem"],
                        volume["size_gb"],
                        volume["free_gb"],
                        volume["disk_index"],
                        volume["disk_model"],
                        stamp,
                    ),
                )
        conn.commit()

        return jsonify(
            ok=True,
            action=action,
            asset_id=asset_id,
            asset_tag=asset_tag,
            hostname=hostname,
        )

    # ----------------------------------------------------------- dashboard
    @app.route("/")
    @login_required
    def dashboard():
        conn = db.get_db()
        placeholders = ",".join("?" for _ in OPEN_STATUSES)

        by_status = {
            row["status"]: row["n"]
            for row in conn.execute(
                f"SELECT status, COUNT(*) AS n FROM tickets WHERE status IN ({placeholders}) GROUP BY status",
                OPEN_STATUSES,
            )
        }
        by_priority = {
            row["priority"]: row["n"]
            for row in conn.execute(
                f"SELECT priority, COUNT(*) AS n FROM tickets WHERE status IN ({placeholders}) GROUP BY priority",
                OPEN_STATUSES,
            )
        }
        assets_by_status = {
            row["status"]: row["n"]
            for row in conn.execute("SELECT status, COUNT(*) AS n FROM assets GROUP BY status")
        }
        per_technician = conn.execute(
            f"""
            SELECT u.id, u.full_name,
                   SUM(CASE WHEN t.status IN ({placeholders}) THEN 1 ELSE 0 END) AS open_count,
                   COUNT(t.id) AS total_count
            FROM users u
            LEFT JOIN tickets t ON t.technician_id = u.id
            WHERE u.role = 'technician'
            GROUP BY u.id
            ORDER BY open_count DESC, u.full_name
            """,
            OPEN_STATUSES,
        ).fetchall()

        stamp = now().isoformat(sep=" ")
        breaching = conn.execute(
            f"""
            SELECT t.*, COALESCE(e.full_name, t.reported_name) AS requester_name, u.full_name AS technician_name
            FROM tickets t
            LEFT JOIN employees e ON e.id = t.requester_id
            LEFT JOIN users u     ON u.id = t.technician_id
            WHERE t.status IN ({placeholders}) AND t.sla_due_at < ?
            ORDER BY t.sla_due_at ASC
            """,
            (*OPEN_STATUSES, stamp),
        ).fetchall()

        recent = conn.execute(
            """
            SELECT t.*, COALESCE(e.full_name, t.reported_name) AS requester_name, u.full_name AS technician_name
            FROM tickets t
            LEFT JOIN employees e ON e.id = t.requester_id
            LEFT JOIN users u     ON u.id = t.technician_id
            ORDER BY t.updated_at DESC
            LIMIT 6
            """
        ).fetchall()

        totals = conn.execute(
            """
            SELECT (SELECT COUNT(*) FROM tickets)            AS tickets_total,
                   (SELECT COUNT(*) FROM tickets WHERE status IN ('resolved', 'closed')) AS tickets_closed,
                   (SELECT COUNT(*) FROM assets)             AS assets_total,
                   (SELECT COUNT(*) FROM employees)          AS employees_total,
                   (SELECT COUNT(*) FROM assets WHERE status = 'repair') AS assets_in_repair,
                   (SELECT COUNT(*) FROM assets
                     WHERE employee_id IS NOT NULL
                       AND COALESCE(handover_state, 'not_received') <> 'received') AS assets_not_handed
            """
        ).fetchone()

        open_total = sum(by_status.values())
        return render_template(
            "dashboard.html",
            by_status=by_status,
            by_priority=by_priority,
            assets_by_status=assets_by_status,
            per_technician=per_technician,
            breaching=breaching,
            recent=recent,
            totals=totals,
            open_total=open_total,
            max_priority=max(by_priority.values()) if by_priority else 1,
        )

    # ------------------------------------------------------------- tickets
    # ------------------------------------------------------------- profile
    @app.route("/profile")
    @login_required
    def profile():
        """The signed-in person's own page: who they are, and their password."""
        return render_template("profile.html", user=g.user)

    @app.route("/profile/details", methods=("POST",))
    @login_required
    def profile_details():
        conn = db.get_db()
        name = clean_text(request.form.get("full_name"))[:120]
        job_title = clean_text(request.form.get("job_title"))[:120] or None
        phone = clean_text(request.form.get("phone"))[:40] or None
        if not name:
            flash("الاسم مطلوب", "danger")
            return redirect(url_for("profile"))
        values = {"full_name": name, "job_title": job_title, "phone": phone}
        changed = changed_fields(dict(g.user), values)
        conn.execute(
            "UPDATE users SET full_name = ?, job_title = ?, phone = ? WHERE id = ?",
            (name, job_title, phone, g.user["id"]),
        )
        if changed:
            log_activity(conn, "edited", "user", g.user["id"], name, changed)
        conn.commit()
        flash("اتحفظت بياناتك", "success")
        return redirect(url_for("profile"))

    @app.route("/profile/photo", methods=("POST",))
    @login_required
    def profile_photo():
        conn = db.get_db()
        upload = request.files.get("photo")
        if upload is None or not upload.filename:
            flash("اختار صورة الأول", "danger")
            return redirect(url_for("profile"))
        name, error = avatars.save(
            app.config["DATABASE"], g.user["id"], upload.read(avatars.MAX_BYTES + 1)
        )
        if error:
            flash(error, "danger")
            return redirect(url_for("profile"))
        previous = g.user["photo"]
        conn.execute("UPDATE users SET photo = ? WHERE id = ?", (name, g.user["id"]))
        log_activity(conn, "edited", "user", g.user["id"], g.user["full_name"], ["الصورة"])
        conn.commit()
        avatars.delete(app.config["DATABASE"], previous)
        flash("اتحدثت صورتك", "success")
        return redirect(url_for("profile"))

    @app.route("/profile/photo/delete", methods=("POST",))
    @login_required
    def profile_photo_delete():
        conn = db.get_db()
        previous = g.user["photo"]
        if previous:
            conn.execute("UPDATE users SET photo = NULL WHERE id = ?", (g.user["id"],))
            log_activity(conn, "edited", "user", g.user["id"], g.user["full_name"], ["الصورة"])
            conn.commit()
            avatars.delete(app.config["DATABASE"], previous)
            flash("اتشالت صورتك", "success")
        return redirect(url_for("profile"))

    @app.route("/profile/password", methods=("POST",))
    @login_required
    def profile_password():
        """Change your own password. The values never reach the log or a flash."""
        current = request.form.get("current_password", "")
        new = request.form.get("new_password", "")
        confirm = request.form.get("confirm_password", "")
        if not check_password_hash(g.user["password_hash"], current):
            flash("كلمة المرور الحالية غلط", "danger")
        elif len(new) < MIN_PASSWORD_LENGTH:
            flash(f"كلمة المرور الجديدة لازم تكون {MIN_PASSWORD_LENGTH} حروف على الأقل", "danger")
        elif new != confirm:
            flash("كلمة المرور الجديدة وتأكيدها مش زي بعض", "danger")
        elif new == current:
            flash("اختار كلمة مرور مختلفة عن الحالية", "danger")
        else:
            conn = db.get_db()
            conn.execute(
                "UPDATE users SET password_hash = ? WHERE id = ?",
                (generate_password_hash(new), g.user["id"]),
            )
            log_activity(
                conn, "edited", "user", g.user["id"], g.user["full_name"], ["كلمة المرور"]
            )
            conn.commit()
            flash("اتغيرت كلمة المرور", "success")
        return redirect(url_for("profile"))

    @app.route("/avatars/<path:filename>")
    @login_required
    def avatar_file(filename):
        """Serve a stored profile photo. Nothing here is public."""
        path = avatars.path_for(app.config["DATABASE"], filename)
        if path is None:
            abort(404)
        response = send_file(path, mimetype=avatars.mime_for(path), max_age=300)
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    # --------------------------------------------------------- user admin
    @app.route("/users")
    @admin_required
    def users():
        conn = db.get_db()
        rows = conn.execute(
            """
            SELECT u.*,
                   (SELECT COUNT(*) FROM tickets t WHERE t.technician_id = u.id) AS ticket_count
            FROM users u ORDER BY u.is_active DESC, u.full_name
            """
        ).fetchall()
        return render_template("users.html", users=rows)

    @app.route("/users/new", methods=("POST",))
    @admin_required
    def user_new():
        conn = db.get_db()
        username = (request.form.get("username") or "").strip()
        name = clean_text(request.form.get("full_name"))[:120]
        role = (request.form.get("role") or "technician").strip()
        password = request.form.get("password", "")
        job_title = clean_text(request.form.get("job_title"))[:120] or None
        phone = clean_text(request.form.get("phone"))[:40] or None

        if not username or not name:
            flash("اسم المستخدم والاسم مطلوبين", "danger")
        elif role not in ROLE_LABELS:
            flash("الدور مش معروف", "danger")
        elif len(password) < MIN_PASSWORD_LENGTH:
            flash(f"كلمة المرور لازم تكون {MIN_PASSWORD_LENGTH} حروف على الأقل", "danger")
        elif conn.execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone():
            flash("اسم المستخدم ده مستخدم بالفعل", "danger")
        else:
            cur = conn.execute(
                """
                INSERT INTO users (username, full_name, password_hash, role, created_at,
                                   job_title, phone, is_active)
                VALUES (?, ?, ?, ?, ?, ?, ?, 1)
                """,
                (
                    username,
                    name,
                    generate_password_hash(password),
                    role,
                    now().isoformat(sep=" "),
                    job_title,
                    phone,
                ),
            )
            log_activity(conn, "created", "user", cur.lastrowid, f"{name} · {ROLE_LABELS[role]}")
            conn.commit()
            flash(f"تم إضافة المستخدم {name}", "success")
        return redirect(url_for("users"))

    @app.route("/users/<int:user_id>/edit", methods=("POST",))
    @admin_required
    def user_edit(user_id):
        conn = db.get_db()
        user = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        if user is None:
            abort(404)
        name = clean_text(request.form.get("full_name"))[:120]
        role = (request.form.get("role") or user["role"]).strip()
        job_title = clean_text(request.form.get("job_title"))[:120] or None
        phone = clean_text(request.form.get("phone"))[:40] or None
        if not name:
            flash("الاسم مطلوب", "danger")
            return redirect(url_for("users"))
        if role not in ROLE_LABELS:
            flash("الدور مش معروف", "danger")
            return redirect(url_for("users"))
        if user["role"] == "admin" and role != "admin" and active_admin_count(conn) <= 1:
            flash("لازم يفضل مدير نظام واحد على الأقل", "danger")
            return redirect(url_for("users"))
        values = {"full_name": name, "role": role, "job_title": job_title, "phone": phone}
        changed = changed_fields(dict(user), values)
        conn.execute(
            "UPDATE users SET full_name = ?, role = ?, job_title = ?, phone = ? WHERE id = ?",
            (name, role, job_title, phone, user_id),
        )
        if changed:
            log_activity(conn, "edited", "user", user_id, f"{user['full_name']} · {ROLE_LABELS.get(user['role'], '')}", changed)
        conn.commit()
        flash("اتحدثت بيانات المستخدم", "success")
        return redirect(url_for("users"))

    @app.route("/users/<int:user_id>/password", methods=("POST",))
    @admin_required
    def user_password(user_id):
        """An admin sets a new password for someone who is locked out."""
        conn = db.get_db()
        user = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        if user is None:
            abort(404)
        password = request.form.get("password", "")
        if len(password) < MIN_PASSWORD_LENGTH:
            flash(f"كلمة المرور لازم تكون {MIN_PASSWORD_LENGTH} حروف على الأقل", "danger")
        else:
            conn.execute(
                "UPDATE users SET password_hash = ? WHERE id = ?",
                (generate_password_hash(password), user_id),
            )
            log_activity(
                conn, "edited", "user", user_id, user["full_name"], ["كلمة المرور"]
            )
            conn.commit()
            flash(f"اتغيرت كلمة مرور {user['full_name']}", "success")
        return redirect(url_for("users"))

    @app.route("/users/<int:user_id>/status", methods=("POST",))
    @admin_required
    def user_status(user_id):
        """Stop someone signing in, without touching a single ticket they own."""
        conn = db.get_db()
        user = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        if user is None:
            abort(404)
        activate = (request.form.get("action") or "deactivate") == "activate"
        if not activate:
            if user_id == g.user["id"]:
                flash("مش ممكن توقف حسابك انت", "danger")
                return redirect(url_for("users"))
            if user["role"] == "admin" and active_admin_count(conn) <= 1:
                flash("لازم يفضل مدير نظام شغال واحد على الأقل", "danger")
                return redirect(url_for("users"))
        conn.execute(
            "UPDATE users SET is_active = ? WHERE id = ?", (1 if activate else 0, user_id)
        )
        log_activity(
            conn, "edited", "user", user_id, user["full_name"],
            ["الحساب شغال"],
        )
        conn.commit()
        flash(
            f"{'اتفتح' if activate else 'اتوقف'} حساب {user['full_name']}",
            "success",
        )
        return redirect(url_for("users"))

    # -------------------------------------------------------- activity log
    @app.route("/activity")
    @admin_required
    def activity():
        """Who changed what, newest first. Read-only, admin only."""
        conn = db.get_db()
        date_from, error_from = parse_delivery_date(request.args.get("from"))
        date_to, error_to = parse_delivery_date(request.args.get("to"))
        person = (request.args.get("user") or "").strip()
        type_ = (request.args.get("type") or "").strip()
        if type_ not in ACTIVITY_TYPES:
            type_ = ""

        where, args = [], []
        if date_from:
            where.append("a.at >= ?")
            args.append(date_from)
        if date_to:
            where.append("a.at <= ?")
            args.append(date_to + " 23:59:59")
        if person:
            where.append("a.user_name = ?")
            args.append(person)
        if type_:
            where.append("a.record_type = ?")
            args.append(type_)
        clause = ("WHERE " + " AND ".join(where)) if where else ""
        rows = conn.execute(
            f"""
            SELECT a.*, u.photo AS user_photo
            FROM activity_log a LEFT JOIN users u ON u.id = a.user_id
            {clause}
            ORDER BY a.at DESC, a.id DESC LIMIT 300
            """,
            args,
        ).fetchall()
        total = conn.execute(
            f"SELECT COUNT(*) AS n FROM activity_log a {clause}", args
        ).fetchone()["n"]
        people = [
            row["user_name"]
            for row in conn.execute(
                "SELECT DISTINCT user_name FROM activity_log ORDER BY user_name"
            ).fetchall()
        ]
        echo = {
            "from": request.args.get("from") or "",
            "to": request.args.get("to") or "",
            "user": person,
            "type": type_,
        }
        return render_template(
            "activity.html",
            rows=rows,
            total=total,
            people=people,
            echo=echo,
            filtered=bool(where),
        )

    @app.route("/api/search")
    @login_required
    def api_search():
        """The header quick search. Returns grouped matches as JSON."""
        query = request.args.get("q", "")
        return jsonify(groups=search_everything(db.get_db(), query), query=clean_text(query))

    @app.route("/tickets")
    @login_required
    def tickets():
        conn = db.get_db()
        filters = []
        args = []

        q = request.args.get("q", "").strip()
        status = request.args.get("status", "")
        priority = request.args.get("priority", "")
        technician = request.args.get("technician", "")
        sla = request.args.get("sla", "")

        if q:
            filters.append(
                "(t.subject LIKE ? OR t.description LIKE ? OR t.ref LIKE ? OR e.full_name LIKE ?)"
            )
            like = f"%{q}%"
            args += [like, like, like, like]
        if status in TICKET_STATUSES:
            filters.append("t.status = ?")
            args.append(status)
        if priority in PRIORITIES:
            filters.append("t.priority = ?")
            args.append(priority)
        if technician:
            if technician == "unassigned":
                filters.append("t.technician_id IS NULL")
            elif technician.isdigit():
                filters.append("t.technician_id = ?")
                args.append(int(technician))
        if sla == "breach":
            filters.append(
                f"t.status IN ({','.join('?' for _ in OPEN_STATUSES)}) AND t.sla_due_at < ?"
            )
            args += list(OPEN_STATUSES) + [now().isoformat(sep=" ")]

        where = ("WHERE " + " AND ".join(filters)) if filters else ""
        rows = conn.execute(
            f"""
            SELECT t.*, COALESCE(e.full_name, t.reported_name) AS requester_name, u.full_name AS technician_name
            FROM tickets t
            LEFT JOIN employees e ON e.id = t.requester_id
            LEFT JOIN users u     ON u.id = t.technician_id
            {where}
            ORDER BY
                CASE t.status WHEN 'new' THEN 0 WHEN 'in_progress' THEN 1
                              WHEN 'waiting' THEN 2 WHEN 'resolved' THEN 3 ELSE 4 END,
                CASE t.priority WHEN 'urgent' THEN 0 WHEN 'high' THEN 1
                                WHEN 'medium' THEN 2 ELSE 3 END,
                t.updated_at DESC
            LIMIT 200
            """,
            args,
        ).fetchall()

        technicians = conn.execute(
            "SELECT id, full_name FROM users WHERE role = 'technician' ORDER BY full_name"
        ).fetchall()

        return render_template(
            "tickets.html",
            tickets=rows,
            technicians=technicians,
            q=q,
            status=status,
            priority=priority,
            technician=technician,
            sla=sla,
            stamp=now().isoformat(sep=" "),
        )

    @app.route("/tickets/new", methods=("GET", "POST"))
    @login_required
    def ticket_new():
        conn = db.get_db()
        employees = conn.execute(
            "SELECT id, full_name, department FROM employees ORDER BY full_name"
        ).fetchall()
        technicians = conn.execute(
            "SELECT id, full_name FROM users WHERE role = 'technician' ORDER BY full_name"
        ).fetchall()

        if request.method == "POST":
            subject = request.form.get("subject", "").strip()
            description = request.form.get("description", "").strip()
            category = request.form.get("category", "other")
            priority = request.form.get("priority", "medium")
            requester_id = request.form.get("requester_id") or None
            technician_id = request.form.get("technician_id") or None

            errors = []
            if not subject:
                errors.append("عنوان التذكرة مطلوب")
            if not description:
                errors.append("وصف المشكلة مطلوب")
            if category not in CATEGORIES:
                errors.append("التصنيف غير صحيح")
            if priority not in PRIORITIES:
                errors.append("الأولوية غير صحيحة")
            if not requester_id:
                errors.append("اختر الموظف صاحب المشكلة")

            if errors:
                for message in errors:
                    flash(message, "danger")
                return render_template(
                    "ticket_new.html",
                    employees=employees,
                    technicians=technicians,
                    form=request.form,
                )

            stamp = now()
            sla_due = stamp + timedelta(hours=SLA_HOURS[priority])
            cur = conn.execute(
                """
                INSERT INTO tickets (ref, subject, description, category, priority, status,
                                     requester_id, technician_id, created_at, updated_at, sla_due_at)
                VALUES (?, ?, ?, ?, ?, 'new', ?, ?, ?, ?, ?)
                """,
                (
                    "pending",
                    subject,
                    description,
                    category,
                    priority,
                    requester_id,
                    technician_id,
                    stamp.isoformat(sep=" "),
                    stamp.isoformat(sep=" "),
                    sla_due.isoformat(sep=" "),
                ),
            )
            # The reference is derived from the row id, e.g. HD-1041.
            ref = f"HD-{1000 + cur.lastrowid}"
            conn.execute("UPDATE tickets SET ref = ? WHERE id = ?", (ref, cur.lastrowid))
            log_activity(conn, "created", "ticket", cur.lastrowid, f"{ref} · {subject}")
            conn.commit()
            flash(f"تم إنشاء التذكرة {ref}", "success")
            return redirect(url_for("ticket_detail", ticket_id=cur.lastrowid))

        return render_template(
            "ticket_new.html", employees=employees, technicians=technicians, form={}
        )

    @app.route("/tickets/<int:ticket_id>")
    @login_required
    def ticket_detail(ticket_id):
        ticket = ticket_or_404(ticket_id)
        conn = db.get_db()
        comments = conn.execute(
            "SELECT * FROM comments WHERE ticket_id = ? ORDER BY created_at ASC",
            (ticket_id,),
        ).fetchall()
        technicians = conn.execute(
            "SELECT id, full_name FROM users WHERE role = 'technician' ORDER BY full_name"
        ).fetchall()
        return render_template(
            "ticket_detail.html",
            ticket=ticket,
            comments=comments,
            technicians=technicians,
            stamp=now().isoformat(sep=" "),
        )

    @app.route("/tickets/<int:ticket_id>/update", methods=("POST",))
    @login_required
    def ticket_update(ticket_id):
        """Change status, priority and assignee in one go (the action panel)."""
        ticket = ticket_or_404(ticket_id)
        status = request.form.get("status", ticket["status"])
        priority = request.form.get("priority", ticket["priority"])
        technician_id = request.form.get("technician_id") or None

        if status not in TICKET_STATUSES or priority not in PRIORITIES:
            flash("قيمة غير صحيحة", "danger")
            return redirect(url_for("ticket_detail", ticket_id=ticket_id))

        stamp = now()
        resolved_at = ticket["resolved_at"]
        if status in CLOSED_STATUSES and not resolved_at:
            resolved_at = stamp.isoformat(sep=" ")
        if status not in CLOSED_STATUSES:
            resolved_at = None

        # A priority change recalculates the SLA deadline from the creation time.
        sla_due = ticket["sla_due_at"]
        if priority != ticket["priority"]:
            created = datetime.fromisoformat(ticket["created_at"])
            sla_due = (created + timedelta(hours=SLA_HOURS[priority])).isoformat(sep=" ")

        db.get_db().execute(
            """
            UPDATE tickets
               SET status = ?, priority = ?, technician_id = ?,
                   updated_at = ?, resolved_at = ?, sla_due_at = ?
             WHERE id = ?
            """,
            (
                status,
                priority,
                technician_id,
                stamp.isoformat(sep=" "),
                resolved_at,
                sla_due,
                ticket_id,
            ),
        )
        changed = changed_fields(
            dict(ticket),
            {"status": status, "priority": priority, "technician_id": technician_id},
        )
        if changed:
            log_activity(
                db.get_db(), "edited", "ticket", ticket_id,
                f"{ticket['ref']} · {ticket['subject']}", changed,
            )
        db.get_db().commit()
        flash("تم تحديث التذكرة", "success")
        return redirect(url_for("ticket_detail", ticket_id=ticket_id))

    @app.route("/tickets/<int:ticket_id>/comment", methods=("POST",))
    @login_required
    def ticket_comment(ticket_id):
        ticket = ticket_or_404(ticket_id)
        body = request.form.get("body", "").strip()
        if not body:
            flash("اكتب نص التعليق أولاً", "danger")
            return redirect(url_for("ticket_detail", ticket_id=ticket_id))

        stamp = now()
        conn = db.get_db()
        conn.execute(
            """
            INSERT INTO comments (ticket_id, author_id, author_name, body, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (ticket_id, g.user["id"], g.user["full_name"], body, stamp.isoformat(sep=" ")),
        )
        # A reply from a technician moves a new ticket into "in progress".
        if ticket["status"] == "new" and g.user["role"] in ("technician", "admin"):
            conn.execute(
                "UPDATE tickets SET status = 'in_progress', updated_at = ? WHERE id = ?",
                (stamp.isoformat(sep=" "), ticket_id),
            )
        conn.execute(
            "UPDATE tickets SET updated_at = ? WHERE id = ?",
            (stamp.isoformat(sep=" "), ticket_id),
        )
        conn.commit()
        flash("تم إضافة التعليق", "success")
        return redirect(url_for("ticket_detail", ticket_id=ticket_id))

    # -------------------------------------------------------------- assets
    @app.route("/assets")
    @login_required
    def assets():
        conn = db.get_db()
        where, params, echo = asset_filters(request.args)
        rows = conn.execute(
            f"""
            SELECT a.*, e.full_name AS employee_name, e.department
            FROM assets a
            LEFT JOIN employees e ON e.id = a.employee_id
            {where}
            ORDER BY a.asset_tag
            LIMIT 300
            """,
            params,
        ).fetchall()
        return render_template("assets.html", assets=rows, **echo)

    @app.route("/assets/export.xlsx")
    @login_required
    def assets_export():
        """The device register as an Excel file, carrying every column we hold."""
        conn = db.get_db()
        _, _, echo = asset_filters(request.args)
        devices, disks, volumes = asset_export_rows(conn, echo)
        totals = device_disk_totals(disks, volumes)
        rows = []
        for row in devices:
            device = export_device(row)
            summary = totals.get(device["id"], {})
            # The whole machine, not one partition: the sum of its physical
            # disks when the agent reported them, else what the partitions add up to.
            device["total_disk_gb"] = summary.get("capacity") or summary.get("partitions")
            rows.append(device)
        data = export.assets_workbook(
            rows,
            storage_rows(devices, disks, volumes),
            export.fleet_rows(fleet_rows(conn, {})[0]),
        )
        return send_file(
            BytesIO(data),
            mimetype=export.XLSX_MIME,
            as_attachment=True,
            download_name=f"{export.export_name('assets')}.xlsx",
        )

    @app.route("/assets/export/print")
    @login_required
    def assets_print():
        """The same register as a printable A4 landscape sheet, for a PDF copy."""
        conn = db.get_db()
        _, _, echo = asset_filters(request.args)
        devices, disks, volumes = asset_export_rows(conn, echo)
        disk_totals = device_disk_totals(disks, volumes)
        printable = [export_device(row) for row in devices]
        for device in printable:
            device["disk_capacity_gb"], device["disk_capacity_source"] = device_capacity(
                disk_totals.get(device["id"]), device
            )
        c_only = sum(1 for d in printable if d["disk_capacity_source"] == "system_drive")
        return render_template(
            "assets_report.html",
            devices=printable,
            c_only=c_only,
            storage=storage_rows(devices, disks, volumes),
            disk_count=len(disks),
            partition_count=len(volumes),
            generated=now(),
            filters=filter_summary(echo),
            echo=echo,
        )

    def _asset_form_context():
        employees = db.get_db().execute(
            "SELECT id, full_name, department FROM employees ORDER BY full_name"
        ).fetchall()
        return {"employees": employees}

    @app.route("/disks")
    @login_required
    def disks():
        conn = db.get_db()
        _, _, echo = fleet_filters(request.args)
        rows, totals = fleet_rows(conn, echo)
        employees = conn.execute(
            """
            SELECT DISTINCT e.id, e.full_name, e.department
            FROM employees e
            JOIN assets a ON a.employee_id = e.id
            JOIN asset_disks d ON d.asset_id = a.id
            ORDER BY e.full_name
            """
        ).fetchall()
        return render_template(
            "disks.html",
            disks=rows,
            totals=totals,
            employees=employees,
            missing=devices_without_disks(conn),
            **echo,
        )

    @app.route("/disks/print")
    @login_required
    def disks_print():
        conn = db.get_db()
        _, _, echo = fleet_filters(request.args)
        rows, totals = fleet_rows(conn, echo)
        return render_template(
            "assets_report.html",
            mode="disks",
            fleet=rows,
            fleet_totals=totals,
            devices=[],
            storage=[],
            disk_count=totals["disks"],
            partition_count=totals["partitions"],
            generated=now(),
            filters=fleet_filter_summary(echo),
            echo=echo,
            back_url=url_for("disks", **echo),
        )

    @app.route("/assets/<int:asset_id>")
    @login_required
    def asset_detail(asset_id):
        conn = db.get_db()
        asset = conn.execute(
            """
            SELECT a.*, e.full_name AS employee_name, e.department AS employee_department,
                   e.email AS employee_email, e.phone AS employee_phone
            FROM assets a
            LEFT JOIN employees e ON e.id = a.employee_id
            WHERE a.id = ?
            """,
            (asset_id,),
        ).fetchone()
        if asset is None:
            abort(404)
        # The movement form names the person a device went to, so every signed-in
        # user needs the list; only an admin sees the handover panel that uses it.
        employees = conn.execute(
            "SELECT id, full_name, department, branch FROM employees ORDER BY full_name"
        ).fetchall()
        volumes = conn.execute(
            "SELECT * FROM asset_volumes WHERE asset_id = ? ORDER BY letter", (asset_id,)
        ).fetchall()
        disks = conn.execute(
            "SELECT * FROM asset_disks WHERE asset_id = ? ORDER BY disk_index", (asset_id,)
        ).fetchall()
        disk_groups, disk_totals = group_disks(
            [dict(disk) for disk in disks], [dict(volume) for volume in volumes]
        )
        disk_capacity, disk_capacity_source = device_capacity(disk_totals, asset)
        maintenance = conn.execute(
            """
            SELECT m.*, t.ref AS ticket_ref, t.subject AS ticket_subject, u.full_name AS author_name
            FROM asset_maintenance m
            LEFT JOIN tickets t ON t.id = m.ticket_id
            LEFT JOIN users u   ON u.id = m.created_by
            WHERE m.asset_id = ?
            ORDER BY m.performed_at DESC, m.id DESC
            """,
            (asset_id,),
        ).fetchall()
        movements = conn.execute(
            """
            SELECT m.*, u.full_name AS author_name, e.full_name AS to_employee_name
            FROM asset_movements m
            LEFT JOIN users u     ON u.id = m.created_by
            LEFT JOIN employees e ON e.id = m.to_employee_id
            WHERE m.asset_id = ?
            ORDER BY m.moved_at DESC, m.id DESC
            """,
            (asset_id,),
        ).fetchall()
        locations = [
            row["location"]
            for row in conn.execute(
                "SELECT DISTINCT location FROM assets WHERE location IS NOT NULL AND location <> '' ORDER BY location"
            ).fetchall()
        ]
        returns = returns_for(conn, asset_id)
        latest_return = open_return(returns)
        # The device is back in the store when the last thing that happened to
        # it was a return: nobody holds it, and that return was not undone.
        back_in_custody = latest_return is not None and not asset["employee_id"]
        edit_id = request.args.get("edit", type=int)
        editing = None
        if edit_id and g.user["role"] == "admin":
            editing = conn.execute(
                "SELECT * FROM asset_maintenance WHERE id = ? AND asset_id = ?",
                (edit_id, asset_id),
            ).fetchone()
        move_id = request.args.get("move", type=int)
        editing_move = None
        if move_id and g.user["role"] == "admin":
            editing_move = conn.execute(
                "SELECT * FROM asset_movements WHERE id = ? AND asset_id = ?",
                (move_id, asset_id),
            ).fetchone()
        return render_template(
            "asset_detail.html",
            asset=asset,
            employees=employees,
            volumes=volumes,
            disk_groups=disk_groups,
            disk_totals=disk_totals,
            disk_capacity=disk_capacity,
            disk_capacity_source=disk_capacity_source,
            maintenance=maintenance,
            maintenance_summary=maintenance_summary(conn, asset_id),
            open_tickets=open_tickets_for(conn, asset),
            editing=editing,
            movements=movements,
            returns=returns,
            latest_return=latest_return,
            back_in_custody=back_in_custody,
            editing_move=editing_move,
            locations=locations,
            state_label=asset_state_label(asset),
        )

    # ---------------------------------------------------- maintenance log
    @app.route("/assets/<int:asset_id>/maintenance", methods=("POST",))
    @login_required
    def maintenance_add(asset_id):
        """Record a repair on this device. Anyone signed in can add one."""
        conn = db.get_db()
        asset = conn.execute("SELECT * FROM assets WHERE id = ?", (asset_id,)).fetchone()
        if asset is None:
            abort(404)
        values, error = maintenance_values(conn, asset, request.form)
        if error:
            flash(error, "danger")
            return redirect(url_for("asset_detail", asset_id=asset_id) + "#maintenance")

        stamp = now().isoformat(sep=" ")
        conn.execute(
            """
            INSERT INTO asset_maintenance
                (asset_id, performed_at, kind, description, part, cost, performed_by,
                 ticket_id, created_by, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                asset_id,
                values["performed_at"],
                values["kind"],
                values["description"],
                values["part"],
                values["cost"],
                values["performed_by"],
                values["ticket_id"],
                g.user["id"],
                stamp,
                stamp,
            ),
        )
        log_activity(
            conn, "created", "maintenance", asset_id,
            f"{asset['asset_tag']} · {MAINTENANCE_KINDS[values['kind']]}",
        )
        conn.commit()
        flash("اتسجلت في سجل الصيانة", "success")
        return redirect(url_for("asset_detail", asset_id=asset_id) + "#maintenance")

    @app.route("/maintenance/<int:entry_id>/edit", methods=("POST",))
    @admin_required
    def maintenance_edit(entry_id):
        conn = db.get_db()
        entry = conn.execute(
            "SELECT * FROM asset_maintenance WHERE id = ?", (entry_id,)
        ).fetchone()
        if entry is None:
            abort(404)
        asset = conn.execute(
            "SELECT * FROM assets WHERE id = ?", (entry["asset_id"],)
        ).fetchone()
        values, error = maintenance_values(conn, asset, request.form)
        if error:
            flash(error, "danger")
            return redirect(url_for("asset_detail", asset_id=asset["id"]) + "#maintenance")
        conn.execute(
            """
            UPDATE asset_maintenance
               SET performed_at = ?, kind = ?, description = ?, part = ?, cost = ?,
                   performed_by = ?, ticket_id = ?, updated_at = ?
             WHERE id = ?
            """,
            (
                values["performed_at"],
                values["kind"],
                values["description"],
                values["part"],
                values["cost"],
                values["performed_by"],
                values["ticket_id"],
                now().isoformat(sep=" "),
                entry_id,
            ),
        )
        changed = changed_fields(
            dict(entry),
            {
                "performed_at": values["performed_at"],
                "kind": values["kind"],
                "description": values["description"],
                "part": values["part"],
                "cost": values["cost"],
                "performed_by": values["performed_by"],
                "ticket_id": values["ticket_id"],
            },
        )
        if changed:
            log_activity(
                conn, "edited", "maintenance", entry["asset_id"],
                f"{asset['asset_tag']} · {MAINTENANCE_KINDS[values['kind']]}", changed,
            )
        conn.commit()
        flash("اتعدلت في سجل الصيانة", "success")
        return redirect(url_for("asset_detail", asset_id=asset["id"]) + "#maintenance")

    @app.route("/maintenance/<int:entry_id>/delete", methods=("POST",))
    @admin_required
    def maintenance_delete(entry_id):
        conn = db.get_db()
        entry = conn.execute(
            "SELECT * FROM asset_maintenance WHERE id = ?", (entry_id,)
        ).fetchone()
        if entry is None:
            abort(404)
        asset = conn.execute(
            "SELECT asset_tag FROM assets WHERE id = ?", (entry["asset_id"],)
        ).fetchone()
        log_activity(
            conn, "deleted", "maintenance", entry["asset_id"],
            f"{asset['asset_tag'] if asset else entry['asset_id']} · {MAINTENANCE_KINDS.get(entry['kind'], entry['kind'])}",
        )
        conn.execute("DELETE FROM asset_maintenance WHERE id = ?", (entry_id,))
        conn.commit()
        flash("اتمسحت من سجل الصيانة", "success")
        return redirect(url_for("asset_detail", asset_id=entry["asset_id"]) + "#maintenance")

    # ------------------------------------------------------ movement log
    @app.route("/assets/<int:asset_id>/movements", methods=("POST",))
    @login_required
    def movement_add(asset_id):
        """Record where the device went, and move it there."""
        conn = db.get_db()
        asset = conn.execute(
            """
            SELECT a.*, e.full_name AS employee_name
            FROM assets a LEFT JOIN employees e ON e.id = a.employee_id
            WHERE a.id = ?
            """,
            (asset_id,),
        ).fetchone()
        if asset is None:
            abort(404)
        values, error = movement_values(conn, asset, request.form)
        if error:
            flash(error, "danger")
            return redirect(url_for("asset_detail", asset_id=asset_id) + "#movements")

        stamp = now().isoformat(sep=" ")
        conn.execute(
            """
            INSERT INTO asset_movements
                (asset_id, moved_at, from_label, to_label, to_branch, to_employee_id,
                 reason, note, created_by, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                asset_id,
                values["moved_at"],
                values["from_label"],
                values["to_label"],
                values["to_branch"],
                values["to_employee_id"],
                values["reason"],
                values["note"],
                g.user["id"],
                stamp,
                stamp,
            ),
        )
        apply_movement(conn, asset_id, values)
        log_activity(
            conn, "created", "movement", asset_id,
            f"{asset['asset_tag']}: {values['from_label']} ← {values['to_label']}",
        )
        conn.commit()
        flash("اتسجلت حركة الجهاز", "success")
        return redirect(url_for("asset_detail", asset_id=asset_id) + "#movements")

    @app.route("/movements/<int:entry_id>/edit", methods=("POST",))
    @admin_required
    def movement_edit(entry_id):
        conn = db.get_db()
        entry = conn.execute(
            "SELECT * FROM asset_movements WHERE id = ?", (entry_id,)
        ).fetchone()
        if entry is None:
            abort(404)
        asset = conn.execute(
            """
            SELECT a.*, e.full_name AS employee_name
            FROM assets a LEFT JOIN employees e ON e.id = a.employee_id
            WHERE a.id = ?
            """,
            (entry["asset_id"],),
        ).fetchone()
        values, error = movement_values(conn, asset, request.form)
        if error:
            flash(error, "danger")
            return redirect(url_for("asset_detail", asset_id=asset["id"]) + "#movements")
        conn.execute(
            """
            UPDATE asset_movements
               SET moved_at = ?, from_label = ?, to_label = ?, to_branch = ?,
                   to_employee_id = ?, reason = ?, note = ?, updated_at = ?
             WHERE id = ?
            """,
            (
                values["moved_at"],
                values["from_label"],
                values["to_label"],
                values["to_branch"],
                values["to_employee_id"],
                values["reason"],
                values["note"],
                now().isoformat(sep=" "),
                entry_id,
            ),
        )
        # The newest entry describes where the device is now, so correcting it
        # corrects the device too. Older lines are history and change nothing.
        if latest_movement_id(conn, asset["id"]) == entry_id:
            apply_movement(conn, asset["id"], values)
        changed = changed_fields(
            dict(entry),
            {
                "moved_at": values["moved_at"],
                "reason": values["reason"],
                "from_label": values["from_label"],
                "to_label": values["to_label"],
                "note": values["note"],
            },
        )
        if changed:
            log_activity(
                conn, "edited", "movement", asset["id"],
                f"{asset['asset_tag']}: {values['from_label']} ← {values['to_label']}", changed,
            )
        conn.commit()
        flash("اتعدلت حركة الجهاز", "success")
        return redirect(url_for("asset_detail", asset_id=asset["id"]) + "#movements")

    @app.route("/movements/<int:entry_id>/delete", methods=("POST",))
    @admin_required
    def movement_delete(entry_id):
        conn = db.get_db()
        entry = conn.execute(
            "SELECT * FROM asset_movements WHERE id = ?", (entry_id,)
        ).fetchone()
        if entry is None:
            abort(404)
        asset = conn.execute(
            "SELECT asset_tag FROM assets WHERE id = ?", (entry["asset_id"],)
        ).fetchone()
        log_activity(
            conn, "deleted", "movement", entry["asset_id"],
            f"{asset['asset_tag'] if asset else entry['asset_id']}: {entry['from_label']} ← {entry['to_label']}",
        )
        conn.execute("DELETE FROM asset_movements WHERE id = ?", (entry_id,))
        conn.commit()
        flash("اتمسحت حركة الجهاز", "success")
        return redirect(url_for("asset_detail", asset_id=entry["asset_id"]) + "#movements")

    @app.route("/assets/<int:asset_id>/assign", methods=("POST",))
    @admin_required
    def asset_assign(asset_id):
        """Give the device to an employee (or take it back) and record the handover."""
        conn = db.get_db()
        asset = conn.execute("SELECT * FROM assets WHERE id = ?", (asset_id,)).fetchone()
        if asset is None:
            abort(404)

        form = request.form
        employee_id = (form.get("employee_id") or "").strip() or None
        state = (form.get("handover_state") or "not_received").strip()
        delivered, error = parse_delivery_date(form.get("delivered_at"))

        if state not in HANDOVER_STATES:
            flash("حالة التسليم غير صحيحة", "danger")
            return redirect(url_for("asset_detail", asset_id=asset_id))
        if error:
            # A date that cannot be read must not throw away the employee and
            # the state: keep the date the device already has, and say so.
            flash(error, "danger")
            delivered = clean_text(asset["delivered_at"]) or None

        employee = None
        if employee_id:
            employee = conn.execute(
                "SELECT id, full_name FROM employees WHERE id = ?", (employee_id,)
            ).fetchone()
            if employee is None:
                flash("الموظف المختار غير موجود", "danger")
                return redirect(url_for("asset_detail", asset_id=asset_id))
        else:
            # Taking the device back clears the handover as well.
            state = "not_received"
            delivered = None

        # Marking it as received dates the handover today unless a date was given.
        if state == "received" and not delivered:
            delivered = now().date().isoformat()

        conn.execute(
            """
            UPDATE assets
               SET employee_id = ?, delivered_at = ?, handover_state = ?, updated_at = ?
             WHERE id = ?
            """,
            (employee_id, delivered, state, now().isoformat(sep=" "), asset_id),
        )
        changed = changed_fields(
            dict(asset),
            {
                "employee_id": employee_id,
                "delivered_at": delivered,
                "handover_state": state if employee_id else "not_received",
            },
        )
        if changed:
            log_activity(
                conn, "edited", "handover", asset_id,
                f"{asset['asset_tag']} · {asset['name']}", changed,
            )
        conn.commit()
        if employee is not None:
            flash(f"تم ربط الجهاز بـ {employee['full_name']}", "success")
        else:
            flash("تم إلغاء ربط الجهاز بالموظف", "success")
        return redirect(url_for("asset_detail", asset_id=asset_id))

    # ------------------------------------------------- استلام العهدة (return)
    @app.route("/assets/<int:asset_id>/return", methods=("POST",))
    @login_required
    def asset_return(asset_id):
        """The employee brought the device back: take it into the store.

        One action records the whole thing, because the four halves of it are
        only true together: the device leaves the person holding it, its own
        location becomes the place it came back to, its status becomes «في
        المخزن», and a line lands in the movement log. The activity log gets a
        line too, so an admin can see who received it and when.
        """
        conn = db.get_db()
        asset = conn.execute(
            """
            SELECT a.*, e.full_name AS employee_name
            FROM assets a LEFT JOIN employees e ON e.id = a.employee_id
            WHERE a.id = ?
            """,
            (asset_id,),
        ).fetchone()
        if asset is None:
            abort(404)
        back = url_for("asset_detail", asset_id=asset_id) + "#returns"
        if not asset["employee_id"]:
            flash("الجهاز مش في عهدة حد دلوقتي، فمفيش حاجة تتستلم", "danger")
            return redirect(back)

        values, error = return_values(conn, asset, request.form)
        if error:
            flash(error, "danger")
            return redirect(back)

        stamp = now().isoformat(sep=" ")
        from_label = asset_state_label(asset)
        note = f"استلام العهدة · {RETURN_CONDITIONS[values['condition']]}"
        if values["note"]:
            note = f"{note} — {values['note']}"

        cur = conn.execute(
            """
            INSERT INTO asset_movements
                (asset_id, moved_at, from_label, to_label, to_branch, to_employee_id,
                 reason, note, created_by, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                asset_id,
                values["returned_at"],
                from_label,
                values["location"],
                values["location"],
                None,
                "returned",
                note,
                g.user["id"],
                stamp,
                stamp,
            ),
        )
        movement_id = cur.lastrowid

        # The snapshot is what the undo puts back. It is taken here, inside the
        # same transaction, so it can never disagree with what was overwritten.
        conn.execute(
            """
            INSERT INTO asset_returns
                (asset_id, returned_at, returned_by, returned_by_employee_id, location,
                 condition, note, prev_status, prev_location, prev_employee_id,
                 prev_delivered_at, prev_handover_state, movement_id, created_by, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                asset_id,
                values["returned_at"],
                values["returned_by"],
                values["returned_by_employee_id"],
                values["location"],
                values["condition"],
                values["note"],
                asset["status"],
                asset["location"],
                asset["employee_id"],
                asset["delivered_at"],
                asset["handover_state"],
                movement_id,
                g.user["id"],
                stamp,
            ),
        )
        conn.execute(
            """
            UPDATE assets
               SET employee_id = NULL, location = ?, status = 'in_stock',
                   delivered_at = NULL, handover_state = 'not_received', updated_at = ?
             WHERE id = ?
            """,
            (values["location"], stamp, asset_id),
        )
        log_activity(
            conn, "created", "return", asset_id,
            f"{asset['asset_tag']} · رجّعها {values['returned_by']} · {values['location']}",
        )
        conn.commit()
        flash(
            f"تم استلام العهدة من {values['returned_by']}، والجهاز بقى في المخزن في {values['location']}",
            "success",
        )
        return redirect(back)

    @app.route("/returns/<int:return_id>/undo", methods=("POST",))
    @admin_required
    def asset_return_undo(return_id):
        """An admin takes back a return recorded by mistake.

        The device goes back to exactly the status, place and holder it had
        before the return, the return is marked undone, and the movement line
        it wrote is marked cancelled (the line itself stays: history is never
        rewritten). The activity log says who undid it.
        """
        conn = db.get_db()
        entry = conn.execute(
            "SELECT * FROM asset_returns WHERE id = ?", (return_id,)
        ).fetchone()
        if entry is None:
            abort(404)
        asset = conn.execute(
            "SELECT * FROM assets WHERE id = ?", (entry["asset_id"],)
        ).fetchone()
        if asset is None:
            abort(404)
        back = url_for("asset_detail", asset_id=entry["asset_id"]) + "#returns"

        if entry["undone_at"]:
            flash("الاستلام ده اتلغى قبل كده", "danger")
            return redirect(back)
        # Only the newest open return can be undone: the ones before it were
        # already replaced by it, so restoring them would put back a state the
        # device has since left.
        newest = open_return(returns_for(conn, entry["asset_id"]))
        if newest is None or newest["id"] != entry["id"]:
            flash("ينفع تتراجع عن آخر استلام بس", "danger")
            return redirect(back)

        stamp = now().isoformat(sep=" ")
        conn.execute(
            """
            UPDATE assets
               SET employee_id = ?, location = ?, status = ?, delivered_at = ?,
                   handover_state = ?, updated_at = ?
             WHERE id = ?
            """,
            (
                entry["prev_employee_id"],
                entry["prev_location"],
                entry["prev_status"] or "in_use",
                entry["prev_delivered_at"],
                entry["prev_handover_state"] or "not_received",
                stamp,
                entry["asset_id"],
            ),
        )
        conn.execute(
            """
            UPDATE asset_returns
               SET undone_at = ?, undone_by = ?, undone_by_name = ?
             WHERE id = ?
            """,
            (stamp, g.user["id"], g.user["full_name"], return_id),
        )
        if entry["movement_id"]:
            conn.execute(
                "UPDATE asset_movements SET reversed_at = ?, updated_at = ? WHERE id = ?",
                (stamp, stamp, entry["movement_id"]),
            )
        log_activity(
            conn, "restored", "return", entry["asset_id"],
            f"{asset['asset_tag']} · تراجع عن استلام العهدة ({entry['returned_at']})",
            [ACTIVITY_FIELD_LABELS[key] for key in ("status", "location", "employee_id")],
        )
        conn.commit()
        flash("اتلغى الاستلام ورجع الجهاز زي ما كان", "success")
        return redirect(back)

    @app.route("/assets/<int:asset_id>/receipt")
    @login_required
    def asset_receipt(asset_id):
        """The printable handover receipt (إقرار عهدة) for one device."""
        asset = db.get_db().execute(
            """
            SELECT a.*, e.full_name AS employee_name, e.department AS employee_department,
                   e.email AS employee_email, e.phone AS employee_phone
            FROM assets a
            LEFT JOIN employees e ON e.id = a.employee_id
            WHERE a.id = ?
            """,
            (asset_id,),
        ).fetchone()
        if asset is None:
            abort(404)
        if asset["employee_id"] is None:
            flash("اربط الجهاز بموظف الأول، وبعدها اطبع إقرار العهدة", "danger")
            return redirect(url_for("asset_detail", asset_id=asset_id))
        volumes = db.get_db().execute(
            "SELECT * FROM asset_volumes WHERE asset_id = ? ORDER BY letter", (asset_id,)
        ).fetchall()
        disks = db.get_db().execute(
            "SELECT * FROM asset_disks WHERE asset_id = ? ORDER BY disk_index", (asset_id,)
        ).fetchall()
        _, disk_summary = group_disks(
            [dict(disk) for disk in disks], [dict(volume) for volume in volumes]
        )
        # The whole machine's capacity when the agent reported the disks, else
        # what the partitions add up to - the receipt should not understate it.
        disk_total = disk_summary["capacity"] or disk_summary["partitions"]
        return render_template(
            "asset_receipt.html", asset=asset, printed_at=now(), disk_total=disk_total
        )

    @app.route("/assets/new", methods=("GET", "POST"))
    @admin_required
    def asset_new():
        conn = db.get_db()
        if request.method == "POST":
            form = request.form
            name = form.get("name", "").strip()
            type_ = form.get("type", "laptop")
            status = form.get("status", "in_stock")
            asset_tag = form.get("asset_tag", "").strip()

            if not name:
                flash("اسم الجهاز مطلوب", "danger")
                return render_template("asset_form.html", asset=None, form=form, **_asset_form_context())
            if type_ not in ASSET_TYPES or status not in ASSET_STATUSES:
                flash("نوع أو حالة الجهاز غير صحيحة", "danger")
                return render_template("asset_form.html", asset=None, form=form, **_asset_form_context())

            if not asset_tag:
                # Next free tag, e.g. AST-0061.
                last = conn.execute("SELECT COUNT(*) AS n FROM assets").fetchone()["n"]
                asset_tag = f"AST-{last + 1:04d}"

            stamp = now().isoformat(sep=" ")
            try:
                cur = conn.execute(
                    """
                    INSERT INTO assets (asset_tag, name, type, serial, employee_id, location,
                                        status, purchase_date, notes, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        asset_tag,
                        name,
                        type_,
                        form.get("serial", "").strip(),
                        form.get("employee_id") or None,
                        form.get("location", "").strip(),
                        status,
                        form.get("purchase_date", "").strip(),
                        form.get("notes", "").strip(),
                        stamp,
                        stamp,
                    ),
                )
                log_activity(
                    conn, "created", "asset", cur.lastrowid, f"{asset_tag} · {name}"
                )
                conn.commit()
            except Exception:
                flash("كود الجهاز (Asset Tag) مستخدم بالفعل", "danger")
                return render_template("asset_form.html", asset=None, form=form, **_asset_form_context())

            flash(f"تم إضافة الجهاز {asset_tag}", "success")
            return redirect(url_for("assets"))

        return render_template("asset_form.html", asset=None, form={}, **_asset_form_context())

    @app.route("/assets/<int:asset_id>/edit", methods=("GET", "POST"))
    @admin_required
    def asset_edit(asset_id):
        conn = db.get_db()
        asset = conn.execute("SELECT * FROM assets WHERE id = ?", (asset_id,)).fetchone()
        if asset is None:
            abort(404)

        if request.method == "POST":
            form = request.form
            name = form.get("name", "").strip()
            type_ = form.get("type", asset["type"])
            status = form.get("status", asset["status"])
            if not name or type_ not in ASSET_TYPES or status not in ASSET_STATUSES:
                flash("راجع البيانات المدخلة", "danger")
                return render_template("asset_form.html", asset=asset, form=form, **_asset_form_context())

            # The handover is part of the form too, so one screen can set it.
            employee_id = form.get("employee_id") or None
            handover = form.get("handover_state", asset["handover_state"])
            delivered, date_error = parse_delivery_date(form.get("delivered_at"))
            if handover not in HANDOVER_STATES:
                flash("حالة التسليم غير صحيحة", "danger")
                return render_template("asset_form.html", asset=asset, form=form, **_asset_form_context())
            if date_error:
                # Keep the rest of the form and the date the device already has.
                flash(date_error, "danger")
                delivered = clean_text(asset["delivered_at"]) or None
            if not employee_id:
                handover, delivered = "not_received", None
            elif handover == "received" and not delivered:
                delivered = now().date().isoformat()

            conn.execute(
                """
                UPDATE assets
                   SET asset_tag = ?, name = ?, type = ?, serial = ?, employee_id = ?,
                       location = ?, status = ?, purchase_date = ?, notes = ?,
                       delivered_at = ?, handover_state = ?, updated_at = ?
                 WHERE id = ?
                """,
                (
                    form.get("asset_tag", asset["asset_tag"]).strip(),
                    name,
                    type_,
                    form.get("serial", "").strip(),
                    employee_id,
                    form.get("location", "").strip(),
                    status,
                    form.get("purchase_date", "").strip(),
                    form.get("notes", "").strip(),
                    delivered,
                    handover,
                    now().isoformat(sep=" "),
                    asset_id,
                ),
            )
            changed = changed_fields(
                dict(asset),
                {
                    "asset_tag": form.get("asset_tag", asset["asset_tag"]).strip(),
                    "name": name,
                    "type": type_,
                    "serial": form.get("serial", "").strip(),
                    "employee_id": employee_id,
                    "location": form.get("location", "").strip(),
                    "status": status,
                    "purchase_date": form.get("purchase_date", "").strip(),
                    "notes": form.get("notes", "").strip(),
                    "delivered_at": delivered,
                    "handover_state": handover,
                },
            )
            if changed:
                log_activity(
                    conn, "edited", "asset", asset_id,
                    f"{asset['asset_tag']} · {asset['name']}", changed,
                )
            conn.commit()
            flash("تم تحديث الجهاز", "success")
            return redirect(url_for("assets"))

        return render_template("asset_form.html", asset=asset, form=dict(asset), **_asset_form_context())

    @app.route("/assets/<int:asset_id>/delete", methods=("POST",))
    @admin_required
    def asset_delete(asset_id):
        conn = db.get_db()
        asset = conn.execute(
            "SELECT asset_tag, name FROM assets WHERE id = ?", (asset_id,)
        ).fetchone()
        if asset is None:
            abort(404)
        log_activity(
            conn, "deleted", "asset", asset_id, f"{asset['asset_tag']} · {asset['name']}"
        )
        conn.execute("DELETE FROM assets WHERE id = ?", (asset_id,))
        conn.commit()
        flash("تم حذف الجهاز", "success")
        return redirect(url_for("assets"))

    # ----------------------------------------------------------- employees
    @app.route("/employees")
    @login_required
    def employees():
        q = request.args.get("q", "").strip()
        args, where = [], ""
        if q:
            where = "WHERE e.full_name LIKE ? OR e.department LIKE ? OR e.email LIKE ?"
            like = f"%{q}%"
            args = [like, like, like]
        rows = db.get_db().execute(
            f"""
            SELECT e.*, COUNT(a.id) AS asset_count
            FROM employees e
            LEFT JOIN assets a ON a.employee_id = e.id
            {where}
            GROUP BY e.id
            ORDER BY e.full_name
            LIMIT 300
            """,
            args,
        ).fetchall()
        return render_template("employees.html", employees=rows, q=q)

    # ------------------------------------------------------- employee import
    def import_dir():
        path = app.config.get("IMPORT_DIR") or os.path.join(
            tempfile.gettempdir(), "helpdesk-imports"
        )
        os.makedirs(path, exist_ok=True)
        # An upload nobody confirmed is not worth keeping around.
        cutoff = time.time() - 3600
        for name in os.listdir(path):
            full = os.path.join(path, name)
            try:
                if os.path.getmtime(full) < cutoff:
                    os.remove(full)
            except OSError:
                pass
        return path

    def stored_upload(token):
        """(filename, path) of an upload waiting to be confirmed, or None."""
        if not token or not re.fullmatch(r"[A-Za-z0-9_-]{16,64}", token):
            return None
        path = import_dir()
        if not os.path.exists(os.path.join(path, token + ".bin")):
            return None
        try:
            with open(os.path.join(path, token + ".json"), encoding="utf-8") as handle:
                filename = json.load(handle).get("filename") or "upload.xlsx"
        except (OSError, ValueError):
            return None
        return filename, os.path.join(path, token + ".bin")

    def drop_upload(token):
        if not token or not re.fullmatch(r"[A-Za-z0-9_-]{16,64}", token):
            return
        path = import_dir()
        for suffix in (".json", ".bin"):
            try:
                os.remove(os.path.join(path, token + suffix))
            except OSError:
                pass

    @app.route("/employees/import")
    @admin_required
    def employees_import():
        return render_template("employees_import.html")

    @app.route("/employees/import/template.xlsx")
    @admin_required
    def employees_template_xlsx():
        return send_file(
            BytesIO(employee_import.template_workbook()),
            mimetype=export.XLSX_MIME,
            as_attachment=True,
            download_name="employees-template.xlsx",
        )

    @app.route("/employees/import/template.csv")
    @admin_required
    def employees_template_csv():
        return send_file(
            BytesIO(employee_import.template_csv()),
            mimetype="text/csv",
            as_attachment=True,
            download_name="employees-template.csv",
        )

    @app.route("/employees/import/preview", methods=("POST", "GET"))
    @admin_required
    def employees_import_preview():
        if request.method == "POST":
            upload = request.files.get("file")
            if upload is None or not upload.filename:
                flash("اختار الملف الأول", "danger")
                return redirect(url_for("employees_import"))
            data = upload.read()
            try:
                employee_import.read_rows(upload.filename, data)
            except employee_import.ImportFileError as error:
                flash(str(error), "danger")
                return redirect(url_for("employees_import"))
            token = secrets.token_urlsafe(18)
            path = import_dir()
            with open(os.path.join(path, token + ".bin"), "wb") as handle:
                handle.write(data)
            with open(os.path.join(path, token + ".json"), "w", encoding="utf-8") as handle:
                json.dump({"filename": upload.filename}, handle)
            return redirect(url_for("employees_import_preview", token=token))

        token = request.args.get("token", "")
        stored = stored_upload(token)
        if stored is None:
            flash("الملف اللي كنت بترفعه خلص أو اتشال، ارفعه تاني", "danger")
            return redirect(url_for("employees_import"))
        filename, path = stored
        mode = request.args.get("mode", "skip")
        if mode not in ("skip", "update"):
            mode = "skip"
        with open(path, "rb") as handle:
            data = handle.read()
        try:
            rows = employee_import.read_rows(filename, data)
            records, errors = employee_import.parse_rows(rows)
        except employee_import.ImportFileError as error:
            drop_upload(token)
            flash(str(error), "danger")
            return redirect(url_for("employees_import"))

        conn = db.get_db()
        creates, updates, skips = employee_import.plan_import(conn, records, mode)
        return render_template(
            "employees_import_preview.html",
            filename=filename,
            token=token,
            mode=mode,
            creates=creates,
            updates=updates,
            skips=skips,
            errors=errors,
            total=len(records) + len(errors),
        )

    @app.route("/employees/import/confirm", methods=("POST",))
    @admin_required
    def employees_import_confirm():
        token = request.form.get("token", "")
        mode = request.form.get("mode", "skip")
        if mode not in ("skip", "update"):
            mode = "skip"
        stored = stored_upload(token)
        if stored is None:
            flash("الملف اللي كنت بترفعه خلص أو اتشال، ارفعه تاني", "danger")
            return redirect(url_for("employees_import"))
        filename, path = stored
        with open(path, "rb") as handle:
            data = handle.read()
        rows = employee_import.read_rows(filename, data)
        records, errors = employee_import.parse_rows(rows)

        conn = db.get_db()
        creates, updates, skips = employee_import.plan_import(conn, records, mode)
        added, updated = employee_import.apply_import(
            conn, creates, updates, now().isoformat(sep=" ")
        )
        log_activity(
            conn, "created", "employee", None,
            f"استيراد من ملف: {added} جديد و{updated} محدّث",
        )
        conn.commit()
        drop_upload(token)

        app.logger.info(
            "Employee import by %s: %s added, %s updated, %s skipped, %s rejected",
            g.user["full_name"],
            added,
            updated,
            len(skips),
            len(errors),
        )
        return render_template(
            "employees_import_done.html",
            added=added,
            updated=updated,
            skipped=len(skips),
            rejected=errors,
            filename=filename,
        )

    @app.route("/employees/import/cancel", methods=("POST",))
    @admin_required
    def employees_import_cancel():
        drop_upload(request.form.get("token", ""))
        flash("اتلغى الاستيراد، مفيش حاجة اتضافت", "success")
        return redirect(url_for("employees"))

    @app.route("/employees/<int:employee_id>")
    @login_required
    def employee_detail(employee_id):
        conn = db.get_db()
        employee = conn.execute("SELECT * FROM employees WHERE id = ?", (employee_id,)).fetchone()
        if employee is None:
            abort(404)
        assets = conn.execute(
            "SELECT * FROM assets WHERE employee_id = ? ORDER BY asset_tag", (employee_id,)
        ).fetchall()
        tickets = conn.execute(
            """
            SELECT t.*, u.full_name AS technician_name
            FROM tickets t LEFT JOIN users u ON u.id = t.technician_id
            WHERE t.requester_id = ?
            ORDER BY t.created_at DESC LIMIT 10
            """,
            (employee_id,),
        ).fetchall()
        return render_template(
            "employee_detail.html", employee=employee, assets=assets, tickets=tickets
        )

    @app.route("/employees/new", methods=("GET", "POST"))
    @admin_required
    def employee_new():
        if request.method == "POST":
            form = request.form
            name = form.get("full_name", "").strip()
            department = form.get("department", "").strip()
            if not name or not department:
                flash("الاسم والقسم مطلوبان", "danger")
                return render_template("employee_form.html", employee=None, form=form)
            conn = db.get_db()
            cur = conn.execute(
                """
                INSERT INTO employees (full_name, department, email, phone, created_at,
                                       employee_number, job_title, branch)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    name,
                    department,
                    form.get("email", "").strip(),
                    form.get("phone", "").strip(),
                    now().isoformat(sep=" "),
                    form.get("employee_number", "").strip() or None,
                    form.get("job_title", "").strip() or None,
                    form.get("branch", "").strip() or None,
                ),
            )
            log_activity(
                conn, "created", "employee", cur.lastrowid, f"{name} · {form.get('department', '').strip()}"
            )
            conn.commit()
            flash(f"تم إضافة الموظف {name}", "success")
            return redirect(url_for("employee_detail", employee_id=cur.lastrowid))
        return render_template("employee_form.html", employee=None, form={})

    @app.route("/employees/<int:employee_id>/edit", methods=("GET", "POST"))
    @admin_required
    def employee_edit(employee_id):
        conn = db.get_db()
        employee = conn.execute("SELECT * FROM employees WHERE id = ?", (employee_id,)).fetchone()
        if employee is None:
            abort(404)
        if request.method == "POST":
            form = request.form
            conn.execute(
                """
                UPDATE employees
                   SET full_name = ?, department = ?, email = ?, phone = ?,
                       employee_number = ?, job_title = ?, branch = ?
                 WHERE id = ?
                """,
                (
                    form.get("full_name", employee["full_name"]).strip(),
                    form.get("department", employee["department"]).strip(),
                    form.get("email", "").strip(),
                    form.get("phone", "").strip(),
                    form.get("employee_number", "").strip() or None,
                    form.get("job_title", "").strip() or None,
                    form.get("branch", "").strip() or None,
                    employee_id,
                ),
            )
            changed = changed_fields(
                dict(employee),
                {
                    "full_name": form.get("full_name", employee["full_name"]).strip(),
                    "department": form.get("department", employee["department"]).strip(),
                    "email": form.get("email", "").strip(),
                    "phone": form.get("phone", "").strip(),
                    "employee_number": form.get("employee_number", "").strip() or None,
                    "job_title": form.get("job_title", "").strip() or None,
                    "branch": form.get("branch", "").strip() or None,
                },
            )
            if changed:
                log_activity(
                    conn, "edited", "employee", employee_id,
                    f"{form.get('full_name', employee['full_name']).strip()} · {employee['department']}",
                    changed,
                )
            conn.commit()
            flash("تم تحديث بيانات الموظف", "success")
            return redirect(url_for("employee_detail", employee_id=employee_id))
        return render_template("employee_form.html", employee=employee, form=dict(employee))

    @app.errorhandler(403)
    def forbidden(error):
        return render_template("error.html", code=403, message="الصفحة دي للإدمن فقط"), 403

    @app.errorhandler(404)
    def not_found(error):
        return render_template("error.html", code=404, message="الصفحة غير موجودة"), 404

    # ------------------------------------------------------- report branding
    @app.context_processor
    def inject_brand():
        """The report branding, and the count behind the tickets badge."""
        context = {"brand": branding.empty(), "new_tickets_count": 0}
        try:
            conn = db.get_db()
            context["brand"] = branding.get(conn, app.config["DATABASE"])
            if g.user is not None:
                context["new_tickets_count"] = conn.execute(
                    "SELECT COUNT(*) AS n FROM tickets WHERE status = 'new'"
                ).fetchone()["n"]
        except Exception:
            pass
        return context

    @app.route("/settings/reports", methods=("GET", "POST"))
    @admin_required
    def report_settings():
        """Where the logo and the report signature are set, on this server only."""
        conn = db.get_db()
        database = app.config["DATABASE"]
        if request.method == "POST":
            action = (request.form.get("action") or "save").strip()
            if action == "remove-logo":
                branding.remove_logo(conn, database)
                flash("اتشال اللوجو، والتقارير رجعت للشكل الافتراضي", "success")
                return redirect(url_for("report_settings"))

            branding.save_text(
                conn, request.form.get("report_name"), request.form.get("report_title")
            )
            upload = request.files.get("logo")
            error = None
            if upload is not None and upload.filename:
                error = branding.save_logo(
                    conn, database, upload.read(branding.MAX_BYTES + 1)
                )
            if error:
                flash(error, "danger")
            else:
                flash("تم الحفظ. التقارير هتطلع بالبيانات دي من المرة الجاية", "success")
            return redirect(url_for("report_settings"))

        return render_template(
            "report_settings.html",
            brand=branding.get(conn, database),
            max_kb=branding.MAX_BYTES // 1024,
            now_date=now().strftime("%Y-%m-%d"),
        )

    @app.route("/settings/notifications", methods=("GET", "POST"))
    @admin_required
    def notification_settings():
        """Where the new-request alert is switched on, on this server only."""
        conn = db.get_db()
        if request.method == "POST":
            action = (request.form.get("action") or "save").strip()
            if action == "clear":
                notify.clear(conn)
                flash("اتشالت بيانات التنبيهات. الطلبات هتتسجل عادي من غير رسالة", "success")
                return redirect(url_for("notification_settings"))
            if action == "test":
                info = notify.get(conn)
                if not notify.configured(info):
                    flash("اكتب توكن البوت ومعرّف المحادثة الأول", "danger")
                else:
                    ok, detail = notify.send(
                        info["token"], info["chat"], "تجربة من نظام الدعم الفني ✅"
                    )
                    flash(detail if ok else f"الإرسال فشل: {detail}", "success" if ok else "danger")
                return redirect(url_for("notification_settings"))

            notify.save(
                conn,
                request.form.get("token"),
                request.form.get("chat"),
                bool(request.form.get("enabled")),
            )
            flash("تم الحفظ", "success")
            return redirect(url_for("notification_settings"))

        return render_template(
            "notification_settings.html",
            alerts=notify.get(conn),
            ready=notify.configured(notify.get(conn)),
        )

    @app.route("/branding/logo")
    def branding_logo():
        """The configured logo. 404 when there is none, so nothing is cached wrongly."""
        info = branding.get(db.get_db(), app.config["DATABASE"])
        if not info["logo"]:
            abort(404)
        response = send_file(info["path"], mimetype=info["mime"], max_age=60)
        response.headers["X-Content-Type-Options"] = "nosniff"
        if info["mime"] == "image/svg+xml":
            response.headers["Content-Security-Policy"] = "default-src 'none'; style-src 'unsafe-inline'"
        return response

    @app.route("/health")
    def health():
        return {"status": "ok"}

    return app


app = create_app()

if __name__ == "__main__":
    if not os.path.exists(app.config["DATABASE"]):
        print(f"No database at {app.config['DATABASE']}")
        print("Run 'python seed.py' for demo data, or 'python init_db.py' for an empty database.")
        raise SystemExit(1)
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)), debug=True)
