#!/usr/bin/env python3
"""Create the database and fill it with believable demo data.

    python seed.py               # creates helpdesk.db (skips if it already has data)
    python seed.py --force       # wipes the demo data and re-seeds
    python seed.py --db /tmp/x.db

The generator is deterministic (fixed random seed), so everyone who runs it gets
the same dataset: 70 employees, 60 assets and 40 tickets spread over the last
couple of months.
"""

import argparse
import os
import random
import sqlite3
from datetime import datetime, timedelta

from werkzeug.security import generate_password_hash

import db

random.seed(2026)

DEPARTMENTS = [
    "تقنية المعلومات",
    "الموارد البشرية",
    "المالية",
    "المبيعات",
    "المشتريات",
    "العمليات",
    "خدمة العملاء",
    "التسويق",
    "المخازن",
    "الجودة",
    "الشؤون القانونية",
    "الإدارة",
]

LOCATIONS = [
    "المقر الرئيسي - الدور الأول",
    "المقر الرئيسي - الدور الثاني",
    "المقر الرئيسي - الدور الثالث",
    "الفرع الأول - الدور الأول",
    "الفرع الثاني - الدور الأرضي",
    "المخزن الرئيسي",
    "الفرع الثالث - الدور الثاني",
]

MALE_NAMES = [
    ("أحمد", "ahmed"), ("محمود", "mahmoud"), ("مصطفى", "mostafa"), ("كريم", "karim"),
    ("عمرو", "amr"), ("حسام", "hossam"), ("شريف", "sherif"), ("طارق", "tarek"),
    ("يوسف", "youssef"), ("إسلام", "islam"), ("مينا", "mina"), ("باسم", "bassem"),
    ("رضا", "reda"), ("أيمن", "ayman"), ("سامح", "sameh"), ("محمد", "mohamed"),
    ("عبد الرحمن", "abdelrahman"), ("خالد", "khaled"), ("وليد", "walid"), ("نادر", "nader"),
    ("فادي", "fady"), ("هشام", "hisham"), ("جمال", "gamal"), ("سيد", "sayed"),
    ("علاء", "alaa"), ("حازم", "hazem"), ("أنس", "anas"), ("زياد", "ziad"),
    ("مروان", "marwan"), ("عادل", "adel"),
]

FEMALE_NAMES = [
    ("منى", "mona"), ("سارة", "sara"), ("نهى", "noha"), ("دينا", "dina"),
    ("ياسمين", "yasmin"), ("هبة", "heba"), ("مي", "mai"), ("رانيا", "rania"),
    ("شيماء", "shaimaa"), ("أمنية", "omnia"), ("نورهان", "nourhan"), ("إيمان", "iman"),
    ("مريم", "mariam"), ("سلمى", "salma"), ("بسنت", "bassant"), ("جيهان", "gehan"),
    ("هند", "hend"), ("ولاء", "walaa"), ("غادة", "ghada"), ("نادية", "nadia"),
]

LAST_NAMES = [
    ("عبد الله", "abdullah"), ("السيد", "elsayed"), ("حسن", "hassan"), ("إبراهيم", "ibrahim"),
    ("فؤاد", "fouad"), ("الشاذلي", "elshazly"), ("منصور", "mansour"), ("العشري", "elashtry"),
    ("سالم", "salem"), ("قنديل", "kandil"), ("الشرقاوي", "elsharkawy"), ("بدوي", "badawy"),
    ("نصار", "nassar"), ("الجندي", "elgendy"), ("زكي", "zaki"), ("شعبان", "shaban"),
    ("النجار", "elnaggar"), ("الحديدي", "elhadidy"), ("مهران", "mahran"), ("سليمان", "soliman"),
    ("الديب", "eldeeb"), ("عوض", "awad"), ("القاضي", "elkady"), ("راشد", "rashed"),
    ("الطحاوي", "eltahawy"),
]

USERS = [
    ("admin", "مدير النظام", "admin123", "admin"),
    ("technician", "محمود سامي", "tech123", "technician"),
    ("technician2", "ياسمين عبد الله", "tech123", "technician"),
]

ASSET_CATALOG = {
    "laptop": [
        ("Dell Latitude 5540", 32000), ("Dell Latitude 7440", 42000),
        ("HP EliteBook 840 G9", 39500), ("Lenovo ThinkPad T14 Gen 4", 38000),
        ("Lenovo ThinkPad E15 Gen 4", 26500), ("HP ProBook 450 G10", 29000),
        ("Dell Vostro 3520", 21500), ("Asus ExpertBook B1", 24000),
    ],
    "desktop": [
        ("Dell OptiPlex 7010", 18500), ("HP ProDesk 400 G9", 17200),
        ("Lenovo ThinkCentre M70q", 19800), ("Dell OptiPlex 3090", 15000),
        ("HP EliteDesk 800 G6", 22000),
    ],
    "printer": [
        ("HP LaserJet Pro M404dn", 8900), ("Canon i-SENSYS MF445dw", 9800),
        ("Epson WorkForce WF-C5790", 14500), ("HP LaserJet M428fdw", 11200),
        ("Xerox VersaLink B400", 13500),
    ],
    "network": [
        ("Cisco Catalyst 2960X-24TS", 28000), ("Cisco RV345 Router", 9500),
        ("Ubiquiti UniFi UAP-AC-Pro", 6200), ("TP-Link TL-SG1024D", 3100),
        ("Fortigate 60F Firewall", 41000), ("Cisco ISR 4331 Router", 56000),
    ],
    "monitor": [
        ('Dell P2422H 24"', 5200), ('LG 24MK430H 24"', 4300),
        ('Samsung S24R350 24"', 4500), ('HP E243i 24"', 6100),
    ],
    "phone": [
        ("Cisco IP Phone 7821", 3400), ("Yealink T31P", 1900), ("Grandstream GXP1625", 2100),
    ],
    "ups": [
        ("APC Smart-UPS 1500VA", 8700), ("Eaton 5E 650i", 2600),
    ],
}

# Weighted mix so the asset list looks like a real office, not a uniform sample.
ASSET_PLAN = (
    ["laptop"] * 22 + ["desktop"] * 14 + ["monitor"] * 8
    + ["printer"] * 6 + ["network"] * 6 + ["phone"] * 3 + ["ups"] * 1
)

ASSET_NOTES = [
    "تحت الضمان حتى 2027.",
    "الجهاز مستعمل من فرع سابق، تم فرمتته قبل التسليم.",
    "البطارية ضعيفة، محتاجة استبدال.",
    "مخصص لورشة الصيانة الداخلية.",
    "بيتعمل عليه نسخ احتياطي أسبوعي.",
    "",
]

# (subject, description, category, priority)
ISSUES = [
    ("الطابعة في الدور الثاني لا تطبع",
     "الطابعة بتظهر في قائمة الطباعة لكن المهمة بتفضل في الطابور ومفيش أي ورق بيطلع. جربت أفصلها وأشغلها تاني ونفس المشكلة.",
     "printer", "high"),
    ("لا أستطيع الدخول على البريد الإلكتروني",
     "من الصبح بيطلب مني كلمة المرور وبعد ما بكتبها بيقول إن البيانات غلط، مع إنها نفس كلمة المرور اللي بستخدمها كل يوم.",
     "account", "high"),
    ("الإنترنت بطيء جدًا في الفرع",
     "السرعة بتبقى ضعيفة جدًا من بعد الظهر، وأي ملف على الشبكة بياخد وقت طويل في الفتح. كل الأجهزة في القسم فيها نفس المشكلة.",
     "network", "medium"),
    ("الكمبيوتر بيعمل Restart لوحده",
     "الجهاز بيفصل ويعيد التشغيل من غير سبب واضح، أحيانًا مرتين في اليوم. حصل تاني وضاعت شغل مش محفوظ.",
     "hardware", "urgent"),
    ("الشاشة فيها خطوط أفقية",
     "في خطوط بتظهر وتختفي على الشاشة، وبتبقى أوضح لما أفتح برنامج فيه تفاصيل كتير. جربت كابل تاني وبرضه موجودة.",
     "hardware", "medium"),
    ("طلب تثبيت برنامج AutoCAD",
     "محتاج AutoCAD على الجهاز لمراجعة الرسومات الهندسية. الترخيص موجود عند إدارة المشاريع وممكن أبعته.",
     "software", "low"),
    ("اللابتوب مش بيشحن",
     "الشاحن بيشتغل لما أحرك الكابل، وبعدين بيفصل. البطارية وصلت 5% ومش قادر أكمل شغل.",
     "hardware", "high"),
    ("مشكلة في صلاحيات الوصول لمجلد المشروع",
     "لما بفتح مجلد المشروع على السيرفر بيقولي Access Denied، مع إن زمايلي في نفس الفريق بيفتحوه عادي.",
     "account", "medium"),
    ("VPN مش شغال من البيت",
     "من أول امبارح لما بجرب أعمل اتصال بالـ VPN بيدي رسالة إن السيرفر مش متاح، وأنا محتاج أدخل على النظام من البيت.",
     "network", "high"),
    ("السكانر بيطلع ورق فاضي",
     "الاسكانر بيسحب الورقة عادي لكن الصورة بتطلع بيضاء تمامًا. عملت Clean للزجاج ونفس النتيجة.",
     "printer", "medium"),
    ("طلب إضافة مستخدم جديد على Active Directory",
     "موظف جديد هيبدأ الأسبوع الجاي في قسم المشتريات، محتاج أكونت على الدومين وإيميل وصلاحيات على مجلد القسم.",
     "account", "medium"),
    ("برنامج المحاسبة بيقفل فجأة",
     "البرنامج بيقفل لوحده من غير رسالة خطأ، غالبًا بعد ما أفتح تقرير كبير. حصل تلات مرات النهاردة.",
     "software", "urgent"),
    ("الواي فاي مش بيوصل في قاعة الاجتماعات",
     "في الاجتماعات الواي فاي بيبقى ضعيف جدًا أو مش موجود خالص، والزوار مش قادرين يدخلوا على الشبكة.",
     "network", "medium"),
    ("الماوس والكيبورد بيفصلوا",
     "كل شوية الماوس يهنج والكيبورد يقطع، ويرجعوا بعد ثواني. جربت أغير الـ USB port ونفس الحكاية.",
     "hardware", "low"),
    ("محتاج زيادة مساحة على الـ Drive",
     "مساحة الـ Drive خلصت ومش قادر أحفظ ملفات المشروع الجديد. محتاج مساحة إضافية أو مراجعة الملفات القديمة.",
     "software", "low"),
    ("الشبكة قاطعة في المخزن",
     "كل الأجهزة في المخزن مش واصلة على الشبكة من الصبح، والسويتش شغال لكن لمبة البورت مش بتنور.",
     "network", "urgent"),
    ("نسيت كلمة مرور الدومين",
     "مش قادر أدخل على الجهاز بعد الإجازة، نسيت كلمة المرور ومحتاج إعادة تعيين.",
     "account", "high"),
    ("الجهاز بيسخن وصوته عالي",
     "المراوح شغالة على طول بصوت عالي والجهاز بيسخن من تحت، وبيبطأ لما أفتح أكتر من برنامج.",
     "hardware", "medium"),
]

# Comments are written per category so the thread matches the issue it is on.
TECH_COMMENTS = {
    "hardware": [
        "تم فحص الجهاز وتحديد العطل.",
        "الجهاز في الورشة، في انتظار قطعة الغيار من المورد.",
        "تم تغيير الباور سبلاي واختبار الجهاز، شغال تمام.",
        "نظفت المراوح وغيّرت المعجون الحراري، درجات الحرارة رجعت طبيعية.",
    ],
    "printer": [
        "تم فحص الطابعة، المشكلة في درج الورق.",
        "غيّرت خرطوشة الحبر واختبرت الطباعة.",
        "حدّثت الدرايفر على الأجهزة اللي بتطبع عليها.",
        "فني الطباعة جاي بكرة لمراجعة وحدة الـ Fuser.",
    ],
    "network": [
        "فحصت السويتش، فيه بورت تالف وتم تحويل الكابل لبورت بديل.",
        "اختبرت السرعة بعد إعادة تشغيل الراوتر، النتيجة اتحسنت.",
        "كابل الشبكة كان مقطوع، تم استبداله واختبار الاتصال.",
        "جاري المتابعة مع مزود الخدمة بخصوص الاستجابة.",
    ],
    "account": [
        "تم إعادة تعيين كلمة المرور وإبلاغ الموظف.",
        "راجعت الصلاحيات وأضفت الموظف لمجموعة القسم.",
        "تم إنشاء الأكونت وبعت بيانات الدخول على الإيميل الرسمي.",
        "محتاج تأكيد من مدير القسم قبل تفعيل الصلاحيات.",
    ],
    "software": [
        "تم تثبيت البرنامج وتفعيل الترخيص.",
        "عملت نسخة احتياطية للبيانات قبل أي إجراء.",
        "المشكلة في نسخة البرنامج، جاري التحديث لآخر إصدار.",
        "تمت زيادة المساحة المخصصة على السيرفر.",
    ],
    "other": [
        "تم التواصل مع الموظف وجاري الفحص.",
        "متابعة مع الموظف للتأكد من حل المشكلة.",
        "الفحص المبدئي خلص، محتاج تفاصيل أكتر من الموظف.",
    ],
}

USER_COMMENTS = [
    "شكرًا، مستني رد حضرتك.",
    "لسه المشكلة موجودة بعد التجربة.",
    "تمام، اشتغل معايا. شكرًا جزيلًا.",
    "ممكن أعرف لو فيه حاجة محتاجة مني؟",
    "الجهاز في مكتبي، تقدر تيجي في أي وقت.",
]

RESOLUTION_COMMENT = "تم حل المشكلة وإغلاق التذكرة بعد تأكيد الموظف."


def iso(moment):
    return moment.replace(microsecond=0).isoformat(sep=" ")


def make_employees(conn, count=70):
    names, used = [], set()
    pool = MALE_NAMES * 2 + FEMALE_NAMES * 3
    while len(names) < count:
        first = random.choice(pool)
        last = random.choice(LAST_NAMES)
        key = (first[0], last[0])
        if key in used:
            continue
        used.add(key)
        names.append((first[0] + " " + last[0], first[1] + "." + last[1]))

    rows = []
    start = datetime.now() - timedelta(days=900)
    for i, (arabic, latin) in enumerate(names):
        department = DEPARTMENTS[i % len(DEPARTMENTS)]
        rows.append(
            (
                arabic,
                department,
                f"{latin}@example.com",
                "010" + "".join(random.choice("0123456789") for _ in range(8)),
                iso(start + timedelta(days=random.randint(0, 880), hours=random.randint(8, 17))),
            )
        )
    conn.executemany(
        "INSERT INTO employees (full_name, department, email, phone, created_at) VALUES (?, ?, ?, ?, ?)",
        rows,
    )
    return [r[0] for r in conn.execute("SELECT id FROM employees").fetchall()]


def make_assets(conn, employee_ids):
    rows = []
    now = datetime.now()
    for index, asset_type in enumerate(ASSET_PLAN, start=1):
        model, _price = random.choice(ASSET_CATALOG[asset_type])
        assigned = random.random() < 0.72
        employee_id = random.choice(employee_ids) if assigned else None

        if assigned:
            status = "repair" if random.random() < 0.07 else "in_use"
        else:
            status = "in_stock" if random.random() < 0.8 else "retired"

        purchase = now - timedelta(days=random.randint(30, 1500))
        rows.append(
            (
                f"AST-{index:04d}",
                model,
                asset_type,
                f"{asset_type[:2].upper()}-{random.randint(10**6, 10**7 - 1)}",
                employee_id,
                random.choice(LOCATIONS) if assigned else "المخزن الرئيسي",
                status,
                purchase.date().isoformat(),
                random.choice(ASSET_NOTES),
                iso(purchase),
                iso(now),
            )
        )
    conn.executemany(
        """
        INSERT INTO assets (asset_tag, name, type, serial, employee_id, location, status,
                            purchase_date, notes, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        rows,
    )


def make_tickets(conn, employee_ids, technicians, count=40):
    """Build a realistic backlog: mostly closed history plus live work."""
    now = datetime.now()
    technician_names = {row["id"]: row["full_name"] for row in technicians}
    technician_ids = list(technician_names)
    employee_names = {row["id"]: row["full_name"] for row in conn.execute("SELECT id, full_name FROM employees")}

    statuses = ["closed"] * 15 + ["resolved"] * 8 + ["in_progress"] * 8 + ["new"] * 4 + ["waiting"] * 5
    random.shuffle(statuses)

    for index in range(count):
        subject, description, category, priority = ISSUES[index % len(ISSUES)]
        status = statuses[index]
        requester_id = random.choice(employee_ids)
        requester_name = employee_names[requester_id]

        sla_hours = {"urgent": 4, "high": 8, "medium": 24, "low": 72}[priority]

        # Closed history sits further back in time. Open tickets were opened
        # inside their SLA window, except for a few deliberately stale ones so
        # the breach report on the dashboard has something real to show.
        if status in ("closed", "resolved"):
            created = now - timedelta(days=random.randint(3, 75), hours=random.randint(0, 9))
        elif index % 9 == 0:
            created = now - timedelta(hours=sla_hours * random.uniform(1.6, 3.2))
        else:
            created = now - timedelta(hours=sla_hours * random.uniform(0.15, 0.85))

        sla_due = created + timedelta(hours=sla_hours)

        technician_id = random.choice(technician_ids) if status != "new" else (
            random.choice(technician_ids) if random.random() < 0.35 else None
        )

        resolved_at = None
        if status in ("resolved", "closed"):
            resolve_after = timedelta(hours=random.uniform(1, sla_hours * 1.6))
            resolved = created + resolve_after
            if resolved > now:
                resolved = now - timedelta(hours=random.randint(1, 20))
            resolved_at = iso(resolved)
            updated = resolved
        else:
            updated = created + timedelta(hours=random.uniform(1, max(2, (now - created).total_seconds() / 3600)))

        cur = conn.execute(
            """
            INSERT INTO tickets (ref, subject, description, category, priority, status,
                                 requester_id, technician_id, created_at, updated_at,
                                 sla_due_at, resolved_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "pending", subject, description, category, priority, status,
                requester_id, technician_id, iso(created), iso(updated), iso(sla_due), resolved_at,
            ),
        )
        ticket_id = cur.lastrowid
        conn.execute("UPDATE tickets SET ref = ? WHERE id = ?", (f"HD-{1000 + ticket_id}", ticket_id))

        # A short comment thread, written by the assigned technician and sometimes
        # by the employee who reported the issue. The technician opens with the
        # first line of the category list (the initial inspection) so the thread
        # reads in a sensible order, and a closed ticket ends on the resolution.
        comment_count = 0 if status == "new" else random.randint(1, 4)
        plan = []
        if comment_count:
            plan.append(("tech", TECH_COMMENTS[category][0]))
        # Draw the remaining technician lines without repeats.
        tech_pool = TECH_COMMENTS[category][1:]
        random.shuffle(tech_pool)
        for _ in range(max(0, comment_count - 1)):
            if technician_id and random.random() < 0.75:
                plan.append(("tech", tech_pool.pop() if tech_pool else RESOLUTION_COMMENT))
            else:
                plan.append(("user", random.choice(USER_COMMENTS)))
        if status in ("resolved", "closed") and technician_id:
            plan = plan[:-1] + [("tech", RESOLUTION_COMMENT)] if plan else [("tech", RESOLUTION_COMMENT)]

        # Comments are spread evenly between creation and the last update, so no
        # reply is ever older than the ticket or newer than its resolution.
        window_end = datetime.fromisoformat(resolved_at) if resolved_at else datetime.fromisoformat(iso(updated))
        span = window_end - created
        for index, (who, body) in enumerate(plan, start=1):
            moment = created + span * (index / (len(plan) + 1))
            if who == "tech" and technician_id:
                author_id, author_name = technician_id, technician_names[technician_id]
            else:
                author_id, author_name = None, requester_name
            conn.execute(
                """
                INSERT INTO comments (ticket_id, author_id, author_name, body, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (ticket_id, author_id, author_name, body, iso(moment)),
            )

        if plan:
            conn.execute(
                "UPDATE tickets SET updated_at = ? WHERE id = ?",
                (iso(window_end), ticket_id),
            )


def seed(db_path, force=False):
    if os.path.exists(db_path) and not force:
        conn = sqlite3.connect(db_path)
        try:
            count = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        except sqlite3.OperationalError:
            count = 0
        finally:
            conn.close()
        if count:
            print(f"{db_path} already has data — run with --force to re-seed.")
            return

    # Start from the same state every time. Without this the generator carries
    # on from wherever the last call left it, so a second database in the same
    # process would get a different set of names than the first.
    random.seed(2026)

    db.init_db(db_path)
    conn = db.connect(db_path)

    for table in ("comments", "tickets", "assets", "employees", "users"):
        conn.execute(f"DELETE FROM {table}")

    stamp = iso(datetime.now())
    conn.executemany(
        "INSERT INTO users (username, full_name, password_hash, role, created_at) VALUES (?, ?, ?, ?, ?)",
        [(u, name, generate_password_hash(pw), role, stamp) for u, name, pw, role in USERS],
    )

    employee_ids = make_employees(conn)
    make_assets(conn, employee_ids)
    technicians = conn.execute("SELECT id, full_name FROM users WHERE role = 'technician'").fetchall()
    make_tickets(conn, employee_ids, technicians)
    # Marker: this database holds demo data, not real company records.
    conn.execute("INSERT OR REPLACE INTO app_meta (key, value) VALUES ('demo_data', '1')")
    conn.commit()

    summary = conn.execute(
        """
        SELECT (SELECT COUNT(*) FROM employees) AS employees,
               (SELECT COUNT(*) FROM assets)    AS assets,
               (SELECT COUNT(*) FROM tickets)   AS tickets,
               (SELECT COUNT(*) FROM comments)  AS comments
        """
    ).fetchone()
    conn.close()
    print(
        f"Seeded {db_path}: {summary['employees']} employees, {summary['assets']} assets, "
        f"{summary['tickets']} tickets, {summary['comments']} comments."
    )
    print("Demo logins: admin/admin123, technician/tech123, technician2/tech123")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Seed the helpdesk database with demo data.")
    default_db = os.environ.get(
        "IT_HELPDESK_DB", os.path.join(os.path.dirname(os.path.abspath(__file__)), "helpdesk.db")
    )
    parser.add_argument("--db", default=default_db)
    parser.add_argument("--force", action="store_true", help="wipe existing data first")
    args = parser.parse_args()
    seed(args.db, force=args.force)
