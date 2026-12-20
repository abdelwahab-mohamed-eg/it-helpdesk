"""Importing the staff list from a file.

He has 45 people to enter, so the file is read the way a person's file actually
looks: an Excel sheet saved by Excel, a CSV exported from anywhere, Arabic or
English headers, extra columns, empty rows at the bottom, and phone numbers
typed with Arabic-Indic digits or as numbers Excel turned into 1.01E+09.

Nothing is written while reading. The rows come back as a plan - what would be
created, what matches someone already in the app, and what cannot be read and
why - and the caller shows that to the user before anything is committed.
"""

import csv
import io
import re
import zipfile
from xml.etree import ElementTree

# The columns the app stores, and the headers a person might use for them.
# Matching is on the cleaned header text: lower case, no spaces, punctuation or
# the Arabic definite article, so "الاسم بالكامل" and "الاسم الكامل" both land.
COLUMNS = (
    (
        "full_name",
        "الاسم",
        True,
        (
            "الاسم", "الاسمبالكامل", "الاسمالكامل", "اسمالموظف", "اسم", "الموظف",
            "name", "fullname", "employeename", "staffname",
        ),
        "اسم الموظف كامل زي ما هو في الملف",
    ),
    (
        "department",
        "القسم",
        True,
        (
            "القسم", "الادارة", "الاداره", "قسم", "ادارة", "الوحدة", "الوظيفةالادارية",
            "department", "dept", "division", "unit",
        ),
        "القسم أو الإدارة، زي: تقنية المعلومات",
    ),
    (
        "job_title",
        "المسمى الوظيفي",
        False,
        (
            "المسمىالوظيفي", "الوظيفة", "المسميوظيفي", "الدرجةالوظيفية",
            "jobtitle", "title", "position", "role",
        ),
        "المسمى الوظيفي (اختياري)، زي: فني دعم",
    ),
    (
        "email",
        "الإيميل",
        False,
        ("الايميل", "البريدالالكتروني", "البريد", "ايميل", "email", "mail", "emailaddress"),
        "الإيميل (اختياري)، ولو موجود بيتم استخدامه في كشف التكرار",
    ),
    (
        "phone",
        "الهاتف",
        False,
        ("الهاتف", "الموبايل", "رقمالموبايل", "التليفون", "الجوال", "phone", "mobile", "telephone"),
        "رقم الموبايل (اختياري)، والأرقام العربية مقبولة",
    ),
    (
        "employee_number",
        "رقم الموظف",
        False,
        (
            "رقمالموظف", "كودالموظف", "الكود", "الرقمالوظيفي", "رقمالهويةالوظيفي",
            "employeenumber", "employeeno", "employeeid", "staffnumber", "staffid", "code", "id",
        ),
        "رقم الموظف في الشركة (اختياري بس مستحسن)، وبيتم استخدامه في كشف التكرار",
    ),
    (
        "branch",
        "الفرع",
        False,
        ("الفرع", "الموقع", "المكان", "المدينة", "branch", "location", "site", "office"),
        "الفرع أو الموقع (اختياري)، زي: الفرع الرئيسي",
    ),
)

FIELD_BY_KEY = {column[0]: column for column in COLUMNS}

# Arabic-Indic and Persian digits, so "٠١٠١٢٣٤٥٦٧٨" is the same as "01012345678".
DIGIT_TRANSLATION = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")

MAX_ROWS = 5000
MAX_BYTES = 5 * 1024 * 1024


class ImportFileError(Exception):
    """The file itself cannot be read: wrong type, too big, not a table."""


def _clean_header(value):
    text = (value or "").translate(DIGIT_TRANSLATION)
    text = text.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ة", "ه")
    return re.sub(r"[\s_\-.:/\\()\[\]]+", "", text).lower()


def _clean_text(value):
    if value is None:
        return ""
    text = str(value).replace("\u200f", "").replace("\u200e", "").replace("\xa0", " ")
    return " ".join(text.split())


def _digits(value):
    return (value or "").translate(DIGIT_TRANSLATION)


def header_map(header_row):
    """{field key: column index} for the headers this file actually has."""
    wanted = {}
    for index, raw in enumerate(header_row):
        cleaned = _clean_header(raw)
        if not cleaned:
            continue
        for key, _, _, aliases, _ in COLUMNS:
            if key in wanted:
                continue
            if cleaned in aliases or cleaned in {_clean_header(alias) for alias in aliases}:
                wanted[key] = index
                break
    return wanted


# --------------------------------------------------------------------------- #
# Reading the file
# --------------------------------------------------------------------------- #
def _xlsx_rows(data):
    """The first sheet of an .xlsx as rows of text."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as error:
        raise ImportFileError("الملف مش ملف Excel صحيح") from error

    namespace = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    shared = []
    if "xl/sharedStrings.xml" in archive.namelist():
        root = ElementTree.fromstring(archive.read("xl/sharedStrings.xml"))
        for item in root.iter(f"{namespace}si"):
            shared.append("".join(node.text or "" for node in item.iter(f"{namespace}t")))

    sheets = sorted(
        name
        for name in archive.namelist()
        if re.match(r"xl/worksheets/sheet\d+\.xml$", name)
    )
    if not sheets:
        raise ImportFileError("الملف مفيهوش شيت بيانات")

    root = ElementTree.fromstring(archive.read(sheets[0]))
    rows = []
    for row in root.iter(f"{namespace}row"):
        cells = {}
        for cell in row.iter(f"{namespace}c"):
            ref = cell.get("r") or ""
            letters = re.match(r"([A-Z]+)", ref)
            if not letters:
                continue
            index = 0
            for char in letters.group(1):
                index = index * 26 + (ord(char) - 64)
            kind = cell.get("t")
            if kind == "inlineStr":
                value = "".join(node.text or "" for node in cell.iter(f"{namespace}t"))
            elif kind == "s":
                number = cell.find(f"{namespace}v")
                try:
                    value = shared[int(number.text)]
                except (AttributeError, TypeError, ValueError, IndexError):
                    value = ""
            else:
                number = cell.find(f"{namespace}v")
                value = number.text if number is not None else ""
                # A phone number stored as a number arrives as 1.0123456789E+10.
                if value and re.fullmatch(r"-?\d+(\.\d+)?[eE]\+?\d+", value):
                    try:
                        value = f"{float(value):.0f}"
                    except ValueError:
                        pass
            cells[index] = value
        width = max(cells) if cells else 0
        rows.append([cells.get(position, "") for position in range(1, width + 1)])
    return rows


def _csv_rows(data):
    """A CSV as rows of text, trying the encodings Excel actually writes."""
    text = None
    for encoding in ("utf-8-sig", "utf-8", "cp1256", "cp1252"):
        try:
            text = data.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise ImportFileError("مش عارف أقرا ترميز الملف، جرّب تحفظه UTF-8")
    sample = text[:4096]
    delimiter = ","
    counts = {candidate: sample.count(candidate) for candidate in (",", ";", "\t")}
    if counts and max(counts.values()) > 0:
        delimiter = max(counts, key=counts.get)
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    return [row for row in reader]


def read_rows(filename, data):
    """The rows of an uploaded .xlsx or .csv file."""
    if len(data) > MAX_BYTES:
        raise ImportFileError("الملف كبير أوي (الحد 5 ميجا)")
    name = (filename or "").lower()
    if name.endswith((".xlsx", ".xlsm")):
        rows = _xlsx_rows(data)
    elif name.endswith((".csv", ".txt")):
        rows = _csv_rows(data)
    else:
        raise ImportFileError("الملف لازم يكون Excel (.xlsx) أو CSV (.csv)")
    if len(rows) > MAX_ROWS:
        raise ImportFileError(f"الملف فيه أكتر من {MAX_ROWS} صف")
    return rows


# --------------------------------------------------------------------------- #
# Reading the people out of the rows
# --------------------------------------------------------------------------- #
def parse_rows(rows):
    """(records, errors) for the rows of a staff file.

    A record is {field: value} for a person who can be created. An error is
    {row, name, reason} for a row that cannot, with the row number as it appears
    in the file so he can go and fix it.
    """
    records, errors = [], []
    if not rows:
        return records, errors

    header_index = None
    mapping = {}
    for index, row in enumerate(rows[:10]):
        mapping = header_map(row)
        if "full_name" in mapping and "department" in mapping:
            header_index = index
            break
    if header_index is None:
        raise ImportFileError(
            "مش لاقي عمودين «الاسم» و«القسم» في أول 10 صفوف. نزّل القالب واستخدم أسماء الأعمدة بتاعته."
        )

    seen_numbers, seen_emails, seen_names = {}, {}, {}
    for offset, row in enumerate(rows[header_index + 1 :], start=header_index + 2):
        if not any(_clean_text(cell) for cell in row):
            continue
        values = {}
        for key, position in mapping.items():
            values[key] = _clean_text(row[position]) if position < len(row) else ""

        name = values.get("full_name", "")
        department = values.get("department", "")
        email = _digits(values.get("email", "")).strip().lower()
        phone = _digits(values.get("phone", ""))
        number = _digits(values.get("employee_number", ""))
        if number.endswith(".0") and number[:-2].isdigit():
            number = number[:-2]

        if not name:
            errors.append({"row": offset, "name": "", "reason": "مفيش اسم في الصف"})
            continue
        if len(name) < 3:
            errors.append({"row": offset, "name": name, "reason": "الاسم قصير أوي"})
            continue
        if not department:
            errors.append({"row": offset, "name": name, "reason": "القسم فاضي"})
            continue
        if email and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
            errors.append({"row": offset, "name": name, "reason": f"الإيميل مش صحيح: {email}"})
            continue
        # A short number can be an internal extension, so only the shape is
        # checked here: digits, and at least three of them.
        if phone and (
            not re.fullmatch(r"[\d+()\s-]{3,25}", phone)
            or len(re.sub(r"\D", "", phone)) < 3
        ):
            errors.append({"row": offset, "name": name, "reason": f"رقم الهاتف مش صحيح: {phone}"})
            continue

        key_number = number.lower()
        key_email = email.lower()
        key_name = _clean_header(name)
        if key_number and key_number in seen_numbers:
            errors.append(
                {"row": offset, "name": name, "reason": f"نفس رقم الموظف {number} في الصف {seen_numbers[key_number]}"}
            )
            continue
        if key_email and key_email in seen_emails:
            errors.append(
                {"row": offset, "name": name, "reason": f"نفس الإيميل في الصف {seen_emails[key_email]}"}
            )
            continue
        if key_name in seen_names:
            errors.append(
                {"row": offset, "name": name, "reason": f"نفس الاسم في الصف {seen_names[key_name]}"}
            )
            continue
        if key_number:
            seen_numbers[key_number] = offset
        if key_email:
            seen_emails[key_email] = offset
        seen_names[key_name] = offset

        records.append(
            {
                "row": offset,
                "full_name": name,
                "department": department,
                "job_title": values.get("job_title") or None,
                "email": email or None,
                "phone": phone or None,
                "employee_number": number or None,
                "branch": values.get("branch") or None,
            }
        )
    return records, errors


# --------------------------------------------------------------------------- #
# What would happen to each person
# --------------------------------------------------------------------------- #
def find_existing(conn, record):
    """The employee this record is about, matched by number first then email."""
    number = (record.get("employee_number") or "").strip()
    if number:
        row = conn.execute(
            "SELECT * FROM employees WHERE lower(trim(employee_number)) = lower(?) LIMIT 1",
            (number,),
        ).fetchone()
        if row is not None:
            return row, "رقم الموظف"
    email = (record.get("email") or "").strip().lower()
    if email:
        row = conn.execute(
            "SELECT * FROM employees WHERE lower(trim(email)) = ? LIMIT 1", (email,)
        ).fetchone()
        if row is not None:
            return row, "الإيميل"
    # A person with neither a number nor an email can only be recognised by the
    # name. It is the weakest match, and the preview says so, but it is better
    # than adding the same person a second time on a re-import.
    name = _clean_header(record.get("full_name") or "")
    if name:
        for row in conn.execute("SELECT * FROM employees"):
            if _clean_header(row["full_name"]) == name:
                return row, "الاسم"
    return None, None


def plan_import(conn, records, mode="skip"):
    """Split the records into create / update / skip for the chosen duplicate mode.

    mode 'skip' keeps whoever is already there exactly as they are; mode 'update'
    fills their fields from the file. Neither touches the devices assigned to
    them: an import never reassigns hardware.
    """
    creates, updates, skips = [], [], []
    for record in records:
        existing, matched_on = find_existing(conn, record)
        if existing is None:
            creates.append(record)
        elif mode == "update":
            updates.append({**record, "id": existing["id"], "matched_on": matched_on})
        else:
            skips.append(
                {
                    "row": record["row"],
                    "full_name": record["full_name"],
                    "reason": f"موجود بالفعل ({matched_on}: {existing['full_name']})",
                }
            )
    return creates, updates, skips


def apply_import(conn, creates, updates, stamp):
    """Write the plan. Returns (added, updated)."""
    added = 0
    for record in creates:
        conn.execute(
            """
            INSERT INTO employees (full_name, department, email, phone, created_at,
                                   employee_number, job_title, branch)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                record["full_name"],
                record["department"],
                record["email"],
                record["phone"],
                stamp,
                record["employee_number"],
                record["job_title"],
                record["branch"],
            ),
        )
        added += 1
    updated = 0
    for record in updates:
        conn.execute(
            """
            UPDATE employees
               SET full_name = ?, department = ?, email = ?, phone = ?,
                   employee_number = ?, job_title = ?, branch = ?
             WHERE id = ?
            """,
            (
                record["full_name"],
                record["department"],
                record["email"],
                record["phone"],
                record["employee_number"],
                record["job_title"],
                record["branch"],
                record["id"],
            ),
        )
        updated += 1
    return added, updated


# --------------------------------------------------------------------------- #
# The template he downloads and fills
# --------------------------------------------------------------------------- #
TEMPLATE_HEADERS = tuple(column[1] for column in COLUMNS)


def template_workbook():
    """The .xlsx template: the headers, and a sheet explaining each one."""
    import export

    people = export.Sheet(
        "الموظفين",
        tuple((header, 24) for header in TEMPLATE_HEADERS),
        [],
    )
    guide_rows = []
    for key, header, required, _, hint in COLUMNS:
        guide_rows.append([header, f"{hint} — {'مطلوب' if required else 'اختياري'}"])
    guide_rows += [
        ["", ""],
        ["ملاحظة", "أقل حاجة عمودين: الاسم والقسم. الباقي اختياري وتقدر تكمله بعدين من صفحة الموظف."],
        ["ملاحظة", "البيانات تبدأ من الصف اللي تحت العناوين على طول، والأعمدة الزيادة بتتجاهل."],
        ["ملاحظة", "الترتيب مش مهم: النظام بيعرف اسم العمود بالعربي أو الإنجليزي."],
        ["ملاحظة", "التكرار بيتكشف برقم الموظف، وبعده الإيميل، وبعده الاسم."],
        ["ملاحظة", "التحديث بيمس بيانات الموظف بس، وعهد الأجهزة اللي معاه مش بتتغير."],
    ]
    guide = export.Sheet("تعليمات", (("العمود", 22), ("الشرح", 76)), guide_rows)
    return export.build_workbook([people, guide])


def template_csv():
    """The same headers as a CSV, for whoever would rather use Excel's CSV."""
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(TEMPLATE_HEADERS)
    return buffer.getvalue().encode("utf-8-sig")
